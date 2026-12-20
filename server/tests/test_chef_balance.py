"""Chef reads a week's balance from each recipe's rough nutrition profile."""

from datetime import date, timedelta
from uuid import uuid4

from chef import balance
from data_models import NutritionProfile
from services import lists, memory
from tests.test_chef_chat import api, calling, say  # noqa: F401
from tests.test_chef_week import a_recipe


def p(protein: str, veg: float = 2, wholegrain: bool = False) -> NutritionProfile:
    return NutritionProfile(protein=protein, veg_portions=veg, wholegrain=wholegrain)


def test_a_week_short_of_fish_and_heavy_on_red_meat_says_so():
    week = balance.of([p("red_meat"), p("processed_meat"), p("red_meat"), p("poultry"), None])
    assert week.dinners == 5 and week.known == 4
    assert week.gaps() == ["no fish", "red or processed meat 3 times"]


def test_fish_without_oily_fish_and_few_veg():
    week = balance.of([p("fish", 1), p("fish", 1), p("plant", 1)])
    assert week.gaps() == ["no oily fish", "light on vegetables"]


def test_a_balanced_week_has_no_gaps_and_new_ideas_count_by_protein():
    week = balance.of([p("plant", 3, True), p("poultry", 2)], extra=["fish", "oily_fish"])
    assert week.gaps() == []
    assert week.as_dict()["fish"] == 2 and week.as_dict()["wholegrain"] == 1


def test_a_profile_reads_as_a_short_phrase():
    assert balance.describe(p("oily_fish", 2.5, True)) == "oily fish, 2.5 veg, wholegrain"
    assert balance.describe(None) == ""


async def test_lately_counts_week_lists_and_cooks_once_each(api):  # noqa: F811
    steak = await a_recipe("Steak", protein="red_meat")
    salmon = await a_recipe("Salmon", protein="oily_fish")
    future = await a_recipe("Sausages", protein="processed_meat")
    lst = await lists.create(date.today() - timedelta(days=2))
    await lists.place_recipe(lst.id, steak, date.today() - timedelta(days=1))
    await lists.place_recipe(lst.id, future, date.today() + timedelta(days=1))
    await memory.log_meal(str(uuid4()), str(steak.id))
    await memory.log_meal(str(uuid4()), str(salmon.id))
    recent = await balance.recent_recipes()
    assert sorted(r.title for r in recent) == ["Salmon", "Steak"]
    assert "only 1 fish dinner" in await balance.lately_text()


async def test_chef_answers_how_balanced_a_list_is(api):  # noqa: F811
    lst = await lists.create(date.today())
    await lists.place_recipe(lst.id, await a_recipe("Chilli", protein="red_meat"), date.today())
    model, seen = calling(("week_balance", {"list_id": str(lst.id)}))
    await say(api, model, "are we eating enough fish?")
    answer = seen["returns"][0]
    assert answer["fish"] == 0 and answer["short_of_guidance"] == ["no fish"]
    assert "NHS" in answer["guidance"]
