"""Shared recipe domain helpers: serialization, default image, ingredient cleaning, creation."""

import re
from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Recipe, RecipeTag, UserFavorite
from app.schemas import RecipeResponse, RecipeTagResponse


def default_image_url() -> str:
    """Return the configured default recipe image URL, prefixed with BACKEND_URL if relative."""
    image_url = settings.DEFAULT_RECIPE_IMAGE
    if image_url and not image_url.startswith(("http://", "https://")):
        image_url = f"{settings.BACKEND_URL}{image_url}"
    return image_url


def clean_ingredient_data(ingredients: list[Any]) -> list[dict[str, Any]]:
    """Clean malformed ingredient data.

    Fixes ingredients that have measurements in the name field by attempting to
    parse and restructure them into ``name``, ``quantity``, and ``unit``.
    """
    if not ingredients:
        return []

    cleaned: list[dict[str, Any]] = []
    for ing in ingredients:
        if not isinstance(ing, dict):
            continue

        # `or ""` so an explicit null (e.g. from raw JSON import) is treated as empty,
        # not turned into the string "None".
        name = str(ing.get("name") or "").strip()
        quantity: Any = ing.get("quantity")
        unit = str(ing.get("unit") or "").strip()

        if not name:
            continue

        if name[0].isdigit() or name.startswith("("):
            patterns = [
                r"^\(([\d.]+)\s*([a-zA-Z]+)\)\s*(.+)$",  # (100 g) cheese
                r"^([\d./]+)\s+([a-zA-Z]+)\s+(.+)$",  # 1/2 cup flour
            ]

            parsed = False
            for pattern in patterns:
                match = re.match(pattern, name)
                if match:
                    try:
                        raw_qty = match.group(1)
                        if "/" in raw_qty:
                            parts = raw_qty.split("/")
                            parsed_qty = float(parts[0]) / float(parts[1])
                        else:
                            parsed_qty = float(raw_qty)

                        parsed_unit = match.group(2)
                        parsed_name = match.group(3).strip(", ")

                        if unit == "serving" or not unit:
                            unit = parsed_unit
                        if quantity == 1 or not quantity:
                            quantity = parsed_qty
                        name = parsed_name
                        parsed = True
                        break
                    except (ValueError, IndexError, ZeroDivisionError):
                        continue

            if not parsed:
                name = re.sub(r"^[\d./\s()]+[a-zA-Z]+\s+", "", name)
                name = name.strip(", ")

        if not name:
            continue
        if not quantity or not isinstance(quantity, (int, float)):
            quantity = 1.0
        if not unit:
            unit = "serving"

        cleaned.append({"name": name, "quantity": float(quantity), "unit": unit})

    return cleaned


def to_response(
    recipe: Recipe,
    *,
    is_favorite: bool = False,
    tags: Sequence[RecipeTag] = (),
    ingredients: list[dict[str, Any]] | None = None,
) -> RecipeResponse:
    """Build a ``RecipeResponse`` from an ORM ``Recipe`` and preloaded metadata."""
    return RecipeResponse(
        id=recipe.id,
        owner_id=recipe.owner_id,
        title=recipe.title,
        description=recipe.description,
        ingredients=recipe.ingredients if ingredients is None else ingredients,
        instructions=recipe.instructions,
        serving_size=recipe.serving_size,
        prep_time=recipe.prep_time,
        cook_time=recipe.cook_time,
        difficulty=recipe.difficulty,
        category=recipe.category,
        nutritional_info=recipe.nutritional_info,
        visibility=recipe.visibility,
        group_id=recipe.group_id,
        is_shared=recipe.is_shared,
        is_public=recipe.is_public,
        image_url=recipe.image_url,
        created_at=recipe.created_at,
        updated_at=recipe.updated_at,
        is_favorite=is_favorite,
        tags=[RecipeTagResponse.model_validate(tag) for tag in tags],
    )


async def load_favorites_and_tags(
    db: AsyncSession,
    user_id: int,
    recipe_ids: Sequence[int],
    *,
    load_favorites: bool = True,
) -> tuple[set[int], dict[int, list[RecipeTag]]]:
    """Batch-load favorite recipe IDs and tags for the given recipes."""
    if not recipe_ids:
        return set(), {}

    ids = list(recipe_ids)
    favorited_ids: set[int] = set()
    if load_favorites:
        favorites_result: Any = await db.execute(
            select(UserFavorite.recipe_id).where(
                UserFavorite.user_id == user_id,
                UserFavorite.recipe_id.in_(ids),
            )
        )
        favorited_ids = {int(row[0]) for row in favorites_result.all()}

    tags_result: Any = await db.execute(select(RecipeTag).where(RecipeTag.recipe_id.in_(ids)))
    tags_by_recipe: dict[int, list[RecipeTag]] = {}
    for tag in tags_result.scalars().all():
        tags_by_recipe.setdefault(int(tag.recipe_id), []).append(tag)

    return favorited_ids, tags_by_recipe


async def to_response_with_meta(
    db: AsyncSession,
    user_id: int,
    recipe: Recipe,
    *,
    clean_ingredients: bool = False,
) -> RecipeResponse:
    """Serialize a single recipe with its favorite status and tags loaded."""
    recipe_id = cast(int, recipe.id)
    cleaned: list[dict[str, Any]] | None = None
    if clean_ingredients and recipe.ingredients:
        cleaned = clean_ingredient_data(cast(list[Any], recipe.ingredients))
    favorited_ids, tags_by_recipe = await load_favorites_and_tags(db, user_id, [recipe_id])
    return to_response(
        recipe,
        is_favorite=recipe_id in favorited_ids,
        tags=tags_by_recipe.get(recipe_id, []),
        ingredients=cleaned,
    )


async def to_responses(
    db: AsyncSession,
    user_id: int,
    recipes: Sequence[Recipe],
    *,
    force_favorite: bool = False,
    clean_ingredients: bool = False,
) -> list[RecipeResponse]:
    """Serialize multiple recipes with batched favorite and tag lookups."""
    if not recipes:
        return []

    recipe_ids = [cast(int, recipe.id) for recipe in recipes]
    favorited_ids, tags_by_recipe = await load_favorites_and_tags(
        db,
        user_id,
        recipe_ids,
        load_favorites=not force_favorite,
    )
    responses: list[RecipeResponse] = []
    for recipe, recipe_id in zip(recipes, recipe_ids, strict=True):
        cleaned: list[dict[str, Any]] | None = None
        if clean_ingredients and recipe.ingredients:
            cleaned = clean_ingredient_data(cast(list[Any], recipe.ingredients))
        responses.append(
            to_response(
                recipe,
                is_favorite=True if force_favorite else recipe_id in favorited_ids,
                tags=tags_by_recipe.get(recipe_id, []),
                ingredients=cleaned,
            )
        )
    return responses


async def create_recipe(
    db: AsyncSession,
    owner_id: int,
    data: dict[str, Any],
    *,
    use_default_image: bool = False,
    clean_ingredients: bool = True,
    commit: bool = True,
) -> Recipe:
    """Create a recipe record with consistent optional image fallback and ingredient cleaning."""
    recipe_dict = dict(data)
    if clean_ingredients and recipe_dict.get("ingredients"):
        recipe_dict["ingredients"] = clean_ingredient_data(recipe_dict["ingredients"])
    if use_default_image and not recipe_dict.get("image_url"):
        recipe_dict["image_url"] = default_image_url()

    recipe = Recipe(**recipe_dict, owner_id=owner_id)
    db.add(recipe)
    if commit:
        await db.commit()
        await db.refresh(recipe)
    return recipe
