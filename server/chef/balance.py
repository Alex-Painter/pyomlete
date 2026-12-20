"""How balanced a run of dinners is, from each recipe's rough nutrition profile.

Balance starts from NHS guidance for a week: at least two portions of fish,
one of them oily, and red or processed meat on no more than two evenings
(docs/PRD_CHEF.md). Food groups only, never calories: the profile is a rough
read of the ingredients (recipe_tagger.py), and counting more exactly would be
the kind of tracking Omlete leaves out. Pure functions over profiles, plus one
read of what they have had lately.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from beanie import PydanticObjectId

from data_models import ListDocument, NutritionProfile, Protein, RecipeDocument
from services import memory

FISH_A_WEEK = 2
OILY_FISH_A_WEEK = 1
RED_OR_PROCESSED_AT_MOST = 2
GUIDANCE = (
    f"NHS guidance for a week: at least {FISH_A_WEEK} fish dinners, {OILY_FISH_A_WEEK} of them "
    f"oily fish (salmon, mackerel, sardines, trout), red or processed meat on no more than "
    f"{RED_OR_PROCESSED_AT_MOST} evenings, and plenty of vegetables."
)


@dataclass
class Balance:
    dinners: int
    # Dinners with a profile. Ones without (not yet tagged) count nowhere.
    known: int
    protein: Counter
    veg_portions: float
    wholegrain: int

    @property
    def fish(self) -> int:
        return self.protein["fish"] + self.protein["oily_fish"]

    @property
    def red_or_processed(self) -> int:
        return self.protein["red_meat"] + self.protein["processed_meat"]

    def gaps(self) -> list[str]:
        """Where the dinners fall short of the guidance, in words Chef can use as they are."""
        out = []
        if self.fish < FISH_A_WEEK:
            out.append("no fish" if self.fish == 0 else f"only {self.fish} fish dinner")
        if self.fish and self.protein["oily_fish"] < OILY_FISH_A_WEEK:
            out.append("no oily fish")
        if self.red_or_processed > RED_OR_PROCESSED_AT_MOST:
            out.append(f"red or processed meat {self.red_or_processed} times")
        if self.known and self.veg_portions / self.known < 2:
            out.append("light on vegetables")
        return out

    def as_dict(self) -> dict:
        return {
            "dinners": self.dinners,
            "with_a_profile": self.known,
            "by_protein": dict(self.protein),
            "fish": self.fish,
            "oily_fish": self.protein["oily_fish"],
            "red_or_processed_meat": self.red_or_processed,
            "veg_portions_per_dinner": round(self.veg_portions / self.known, 1) if self.known else None,
            "wholegrain": self.wholegrain,
            "short_of_guidance": self.gaps(),
            "guidance": GUIDANCE,
        }


def of(profiles: Iterable[NutritionProfile | None], extra: Iterable[Protein] = ()) -> Balance:
    """The balance of these dinners. `extra` adds dinners known only by their protein, like a new idea."""
    profiles = list(profiles)
    extra = list(extra)
    known = [p for p in profiles if p]
    protein = Counter(p.protein for p in known)
    protein.update(extra)
    return Balance(
        dinners=len(profiles) + len(extra),
        known=len(known),
        protein=protein,
        veg_portions=sum(p.veg_portions for p in known),
        wholegrain=sum(1 for p in known if p.wholegrain),
    )


def describe(profile: NutritionProfile | None) -> str:
    """'oily fish, 2.5 veg' for a prompt line, or '' when the recipe has no profile yet."""
    if not profile:
        return ""
    veg = f"{profile.veg_portions:g} veg"
    return f"{profile.protein.replace('_', ' ')}, {veg}" + (", wholegrain" if profile.wholegrain else "")


async def recent_recipes(days: int = 7, today: date | None = None) -> list[RecipeDocument]:
    """Dinners on their week lists, and cooked, in the last `days` days up to today, each once."""
    today = today or date.today()
    since = today - timedelta(days=days)
    ids: set[str] = set()
    for lst in await ListDocument.find({"week_start": {"$gte": since - timedelta(days=7)}}).to_list():
        ids |= {d.recipe_id for d in lst.days if d.recipe_id and since < d.date <= today}
    ids |= {m.recipe_id for m in await memory.recent_meals(weeks=1)}
    found = [PydanticObjectId(i) for i in ids if PydanticObjectId.is_valid(i)]
    return await RecipeDocument.find({"_id": {"$in": found}}).to_list() if found else []


async def lately_text() -> str:
    """A line on the last week's balance for Chef's prompts, or '' with nothing to go on."""
    recipes = await recent_recipes()
    balance = of(r.nutrition for r in recipes)
    if not balance.known:
        return ""
    gaps = balance.gaps()
    return (
        f"In the last week they had {balance.dinners} dinner{'s' if balance.dinners != 1 else ''}: {balance.fish} fish, "
        f"{balance.red_or_processed} red or processed meat"
        + (f"; short of the guidance: {', '.join(gaps)}." if gaps else ", nicely balanced.")
    )


async def of_list(lst: ListDocument) -> Balance:
    """The balance of the dinners on a list."""
    found = [PydanticObjectId(i) for i in lst.recipes if PydanticObjectId.is_valid(i)]
    recipes = await RecipeDocument.find({"_id": {"$in": found}}).to_list() if found else []
    return of(r.nutrition for r in recipes)
