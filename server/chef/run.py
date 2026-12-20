"""The weekly run: Chef learns from the week, then plans the next one on its own.

The API server keeps it scheduled (`keep_planning`, started in main.py): it
sleeps until the household's chosen day and hour in UK time, plans, and
sleeps until the next week. Changing the time in Settings wakes it to work out
the next run again. A week is planned once: a run that finds a plan for it,
made, skipped or waiting, does nothing. After a restart, or a run that failed,
a run up to a few hours late still happens. A run that fails is kept as the
week it missed, which Home shows with a way to plan it (`missed`). The plan only proposes: it waits
on Home as a card until they tap (docs/PRD_CHEF.md).

`python -m chef.run` plans the coming week now, whatever the time.
"""

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from pymongo.errors import DuplicateKeyError

from chef import memory as chef_memory
from chef import week
from data_models import UserSettingsDocument, WeekPlanDocument
from lib import analytics
from services import notify, settings

logger = logging.getLogger("chef.run")

UK = ZoneInfo("Europe/London")
# How late a run may still happen, after a restart or a failure. A time
# changed in Settings to one earlier today plans at once only within it.
CATCH_UP = timedelta(hours=4)
RETRY = timedelta(hours=1)


def uk_now() -> datetime:
    """The time in the UK now, without a zone, as the settings are."""
    return datetime.now(UK).replace(tzinfo=None)


def last_chosen(now: datetime, s: UserSettingsDocument) -> datetime:
    """The latest chosen day and hour at or before `now`."""
    days_since = (now.weekday() - s.weekly_plan_weekday) % 7
    chosen = (now - timedelta(days=days_since)).replace(
        hour=s.weekly_plan_hour, minute=0, second=0, microsecond=0
    )
    return chosen - timedelta(days=7) if chosen > now else chosen


def due(now: datetime, s: UserSettingsDocument) -> date | None:
    """The week to plan if `now` is within the catch-up after the chosen hour; None otherwise."""
    chosen = last_chosen(now, s)
    if not s.weekly_plan or now - chosen >= CATCH_UP:
        return None
    return week.next_week_from(chosen.date(), s.week_start_weekday)


def seconds_until(then: datetime) -> float:
    """From now to a UK time, counting a change of the clocks in between."""
    return (then.replace(tzinfo=UK).astimezone(timezone.utc) - datetime.now(timezone.utc)).total_seconds()


async def weekly(now: datetime, force: bool = False) -> WeekPlanDocument | None:
    """Distil, then plan the coming week, when it's time and no plan for it exists yet."""
    s = await settings.get_or_create()
    week_of = week.next_week_from(now.date(), s.week_start_weekday) if force else due(now, s)
    if week_of is None:
        return None
    # Made, skipped or waiting: they've seen this week already.
    if await WeekPlanDocument.find_one(WeekPlanDocument.week_of == week_of):
        return None
    # Each run that was due is an event in PostHog, so a week that failed to
    # plan, or a run that stopped happening, shows on a chart and can alert.
    run_props = {"week_of": week_of.isoformat(), "forced": force}
    try:
        await chef_memory.distil()
    except Exception:
        # Planning on last week's preferences beats not planning.
        logger.exception("Distil failed; planning with what Chef already knows")
        run_props["distil_failed"] = True
    try:
        plan, _ = await week.plan(week_of=week_of)
    except DuplicateKeyError:
        # Another instance, mid-deploy, planned it first.
        return None
    except Exception:
        analytics.capture("weekly run", outcome="failed", **run_props)
        # Seen on Home until the week is planned, by a later run or by hand.
        await UserSettingsDocument.find_one(UserSettingsDocument.id == s.id).update(
            {"$set": {"weekly_run_missed": week_of}}
        )
        raise
    if s.weekly_run_missed:
        await UserSettingsDocument.find_one(UserSettingsDocument.id == s.id).update(
            {"$set": {"weekly_run_missed": None}}
        )
    logger.info("Planned the week of %s", week_of)
    analytics.capture("weekly run", outcome="planned", **run_props)
    # Only the run tells the phone: a week planned on a tap is already on screen.
    await notify.notify(
        "week_ready", "Your week is ready", plan.note or "Chef has planned your dinners.",
        week_of=week_of.isoformat(),
    )
    return plan


async def missed() -> date | None:
    """The week a weekly run failed to plan, while it still has no plan and isn't over."""
    s = await settings.get_or_create()
    week_of = s.weekly_run_missed
    if week_of is None or week_of + timedelta(days=7) <= date.today():
        return None
    if await WeekPlanDocument.find_one(WeekPlanDocument.week_of == week_of):
        return None
    return week_of


_changed: asyncio.Event | None = None


def reschedule() -> None:
    """The chosen time changed: work out the next run again."""
    if _changed:
        _changed.set()


async def keep_planning() -> None:
    """Run `weekly` at each chosen time, for as long as the server runs."""
    global _changed
    _changed = asyncio.Event()
    while True:
        _changed.clear()
        wake: datetime | None = None
        try:
            s = await settings.get_or_create()
            now = uk_now()
            await weekly(now)
            if s.weekly_plan:
                wake = last_chosen(now, s) + timedelta(days=7)
        except Exception:
            logger.exception("The weekly run failed; trying again in an hour")
            wake = uk_now() + RETRY
        try:
            timeout = None if wake is None else max(seconds_until(wake), 0)
            await asyncio.wait_for(_changed.wait(), timeout)
        except TimeoutError:
            pass


async def _plan_now() -> None:
    from lib.db import get_motor_client, init_documents

    client = get_motor_client()
    try:
        await init_documents(client)
        await weekly(uk_now(), force=True)
    finally:
        client.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    analytics.init()
    try:
        asyncio.run(_plan_now())
    finally:
        analytics.shutdown()
