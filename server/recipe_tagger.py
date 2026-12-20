"""Tag a recipe with what it is built on (base, main, mood, cuisine, traits) and its nutrition.

The week's fit score (client/src/lib/fitScore.ts) reads the tags to keep a
week varied: pasta on Monday sinks other pasta until Friday. Chef reads the
nutrition profile to balance a week (chef/balance.py). Both come from one call. Tagging runs on Haiku
after a recipe is saved, never in the save itself, so a slow or failed model
call costs a recipe its tags and nothing else. A recipe without tags still
ranks, on rating and history alone.
"""

import asyncio
import logging

from anthropic import AsyncAnthropic, transform_schema
from beanie import PydanticObjectId
from pydantic import BaseModel, TypeAdapter, ValidationError

from data_models import NutritionProfile, RecipeDocument, RecipeTags
from lib.claude import HAIKU

logger = logging.getLogger(__name__)

MODEL = HAIKU
# Enough of the method to tell a stir-fry from a stew, and keeps a tag under
# about 1,000 input tokens.
_METHOD_CHARS = 1500



class RecipeProfile(BaseModel):
    tags: RecipeTags
    nutrition: NutritionProfile


_schema = transform_schema(TypeAdapter(RecipeProfile).json_schema())

# Background tag runs, kept so they aren't collected before they finish.
_running: set[asyncio.Task] = set()


def _line(i) -> str:
    """'200 g spinach', or just 'salt' when the recipe gave no amount: amounts steer the veg portions."""
    amount = f"{i.amount:g}" if i.amount else ""
    return " ".join(x for x in (amount, i.unit or "", i.name) if x)


def _prompt(recipe: RecipeDocument) -> str:
    ingredients = "\n".join(f"- {_line(i)}" for i in recipe.ingredients)
    method = " ".join(recipe.instructions)[:_METHOD_CHARS]
    return f"""Tag this dinner recipe for a weekly meal planner that keeps the week varied and balanced.

Title: {recipe.title}
Serves: {recipe.servings or "unknown"}
Ingredients:
{ingredients}
Method: {method}

- base: the starch the dinner is built on. "none" when there isn't one (a salad, a curry served alone, a frittata).
- main: the main protein. "veggie" for vegetables, eggs or cheese; "beans" for beans, lentils, chickpeas or tofu.
- mood: "comforting" (warm, hearty), "fresh" (light, bright) or "different" (unusual for a weeknight).
- cuisine: the family it belongs to. Thai and Vietnamese are both "south_east_asian".
- traits: oily_fish (salmon, mackerel, sardines, trout), red_meat (beef, lamb, pork, venison), veg_led (vegetables are most of the plate), legumes (beans, lentils, chickpeas).

nutrition, a rough read per serving:
- protein: the main protein. red_meat (beef, lamb, pork, venison, mince), processed_meat (bacon, ham, sausages, chorizo, salami), poultry, fish (white fish, prawns, tuna), oily_fish (salmon, mackerel, sardines, trout, herring), plant (beans, lentils, tofu, nuts), egg_dairy (eggs, cheese, paneer, yoghurt). When bacon only flavours a chicken dish, it is poultry.
- veg_portions: portions of vegetables and fruit in one serving, about 80 g each. Potatoes don't count. Round to the nearest half.
- wholegrain: true when the starch is wholegrain (brown rice, wholewheat pasta, oats, barley, wholemeal bread).
- kcal_per_serving: a rough estimate, or null when amounts are missing."""


async def tag_recipe(recipe: RecipeDocument, client: AsyncAnthropic) -> RecipeProfile | None:
    """Ask Haiku for the recipe's tags and nutrition. One retry on an answer outside the sets, then None."""
    for attempt in (1, 2):
        response = await client.messages.create(
            model=MODEL,
            max_tokens=400,
            # A lookup, not a puzzle. Haiku 5.5 thinks by default, and its
            # thinking would eat the 400 tokens before any tags.
            thinking={"type": "disabled"},
            messages=[{"role": "user", "content": _prompt(recipe)}],
            output_config={"format": {"type": "json_schema", "schema": _schema}},
        )
        usage = getattr(response, "usage", None)
        if usage is not None:
            logger.info(
                "tagged %s: %s input, %s output tokens",
                recipe.id, usage.input_tokens, usage.output_tokens,
            )
        try:
            # The answer is the text block; skip any thinking block before it.
            text = next(b.text for b in response.content if b.type != "thinking")
            return RecipeProfile.model_validate_json(text)
        except (ValidationError, StopIteration, AttributeError) as exc:
            logger.warning("tags for %s rejected on attempt %d: %s", recipe.id, attempt, exc)
    return None


async def tag_and_store(recipe_id: PydanticObjectId, client: AsyncAnthropic) -> bool:
    """Tag one recipe and write only its `tags` and `nutrition`, so an edit made meanwhile isn't overwritten."""
    recipe = await RecipeDocument.get(recipe_id)
    if recipe is None:
        return False
    profile = await tag_recipe(recipe, client)
    if profile is None:
        return False
    await RecipeDocument.find_one(RecipeDocument.id == recipe_id).update(
        {"$set": {"tags": profile.tags.model_dump(), "nutrition": profile.nutrition.model_dump()}}
    )
    return True


def tag_later(recipe_id: PydanticObjectId) -> None:
    """Tag a recipe in the background. A failure is logged and the recipe keeps no tags."""
    from lib.claude import async_claude

    async def run():
        try:
            await tag_and_store(recipe_id, async_claude)
        except Exception:
            logger.exception("tagging %s failed", recipe_id)

    task = asyncio.create_task(run())
    _running.add(task)
    task.add_done_callback(_running.discard)
