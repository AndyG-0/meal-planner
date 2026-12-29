"""Seed a preview copy: `python -m app.preview.seed` (the `seed` in .preview/preview.toml).

PREVIEW_PROFILE picks what is loaded:
  demo  a demo admin with a public password, the built-in recipes (backend/data) and a planned
        week of dinners.
        Fake data only; nothing outside the stack is contacted.
  live  an admin whose password is the PREVIEW_ADMIN_PASSWORD secret, the built-in recipes, and the
        OPENAI_API_KEY secret (if given) as the AI key. Secrets are files in /run/secrets.

It only adds what is missing, so running it again keeps what a reviewer changed in the app.
"""

import asyncio
import json
import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.recipes import get_or_create_seed_user
from app.config import BACKEND_DIR
from app.database import AsyncSessionLocal
from app.models import Calendar, CalendarMeal, OpenAISettings, Recipe, User
from app.utils.auth import get_password_hash

# Keep in step with `login` in .preview/preview.toml and the e2e suite (.preview/e2e/).
DEMO_USERNAME = "demo"
DEMO_PASSWORD = "mealplanner-demo"
DEMO_EMAIL = "demo@example.com"
DEMO_CALENDAR = "Demo week"

LIVE_USERNAME = "preview-admin"
LIVE_EMAIL = "preview-admin@example.com"

SECRETS_DIR = Path("/run/secrets")
# The app's built-in recipes (shipped in the image as /app/data)
RECIPES_FILE = BACKEND_DIR / "data" / "seed_recipes.json"


class SeedError(Exception):
    """The seed cannot run with the given profile or secrets."""


def read_secret(name: str, secrets_dir: Path = SECRETS_DIR) -> str:
    """Return the secret file's content, or "" when it is missing."""
    path = secrets_dir / name
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


async def ensure_admin(db: AsyncSession, username: str, email: str, password: str) -> User:
    """Return the admin user, creating it if it doesn't exist (an existing one is left as is)."""
    result = await db.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(
            username=username,
            email=email,
            password_hash=get_password_hash(password),
            is_admin=True,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
    return user


async def ensure_recipes(db: AsyncSession, recipes_file: Path = RECIPES_FILE) -> int:
    """Add the built-in recipes as public recipes of the `_seed_recipes` user.

    That is the owner and the title check the app's own import (`import_seed_recipes`, run by
    seed_docker.py and the admin page) uses, so the two never add the same recipe twice.
    """
    owner = await get_or_create_seed_user(db)
    query: Select[str] = select(Recipe.title).where(Recipe.owner_id == owner.id)
    existing: set[str] = set((await db.scalars(query)).all())
    added = 0
    for data in json.loads(recipes_file.read_text(encoding="utf-8")):
        title = data.get("title")
        if not title or title in existing:
            continue
        db.add(
            Recipe(
                title=title,
                description=data.get("description"),
                owner_id=owner.id,
                ingredients=data.get("ingredients"),
                instructions=data.get("instructions"),
                serving_size=data.get("serving_size", 4),
                prep_time=data.get("prep_time"),
                cook_time=data.get("cook_time"),
                difficulty=data.get("difficulty"),
                category=data.get("category", "staple"),
                nutritional_info=data.get("nutritional_info"),
                visibility="public",
            )
        )
        existing.add(title)
        added += 1
    await db.commit()
    return added


async def ensure_demo_week(db: AsyncSession, owner: User, today: date) -> Calendar:
    """Return the demo calendar, creating it with a built-in dinner for each day of this week."""
    result = await db.execute(
        select(Calendar).where(Calendar.owner_id == owner.id, Calendar.name == DEMO_CALENDAR)
    )
    calendar = result.scalar_one_or_none()
    if calendar is not None:
        return calendar

    seed_user = await get_or_create_seed_user(db)
    calendar = Calendar(name=DEMO_CALENDAR, owner_id=owner.id, visibility="private")
    db.add(calendar)
    await db.flush()

    result = await db.execute(
        select(Recipe)
        .where(
            Recipe.owner_id == seed_user.id,
            Recipe.category == "dinner",
            Recipe.deleted_at.is_(None),
        )
        .order_by(Recipe.id)
        .limit(7)
    )
    dinners = list(result.scalars().all())
    # The calendar page shows Sunday-to-Saturday weeks by default
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    for offset, recipe in enumerate(dinners):
        db.add(
            CalendarMeal(
                calendar_id=calendar.id,
                recipe_id=recipe.id,
                meal_date=datetime.combine(sunday + timedelta(days=offset), time()),
                meal_type="dinner",
            )
        )
    await db.commit()
    await db.refresh(calendar)
    return calendar


async def ensure_openai_key(db: AsyncSession, api_key: str) -> None:
    """Store the AI key unless the AI settings were already set up."""
    result = await db.execute(select(OpenAISettings).limit(1))
    if result.scalar_one_or_none() is None:
        db.add(OpenAISettings(id=1, api_key=api_key))  # the app reads and writes row 1 only
        await db.commit()


async def seed(
    db: AsyncSession,
    profile: str,
    secrets_dir: Path = SECRETS_DIR,
    today: date | None = None,
) -> str:
    """Seed the database for the profile and return a one-line summary."""
    if profile == "demo":
        user = await ensure_admin(db, DEMO_USERNAME, DEMO_EMAIL, DEMO_PASSWORD)
        added = await ensure_recipes(db)
        await ensure_demo_week(db, user, today or date.today())
        return f"demo: admin {DEMO_USERNAME!r}, {added} recipes added, calendar {DEMO_CALENDAR!r}"

    if profile == "live":
        password = read_secret("PREVIEW_ADMIN_PASSWORD", secrets_dir)
        if len(password) < 8:
            raise SeedError("live profile needs a PREVIEW_ADMIN_PASSWORD secret (8+ characters)")
        user = await ensure_admin(db, LIVE_USERNAME, LIVE_EMAIL, password)
        added = await ensure_recipes(db)
        api_key = read_secret("OPENAI_API_KEY", secrets_dir)
        if api_key:
            await ensure_openai_key(db, api_key)
        return f"live: admin {LIVE_USERNAME!r}, {added} recipes added, AI key: {bool(api_key)}"

    raise SeedError(f"PREVIEW_PROFILE must be demo or live, not {profile!r}")


async def main() -> int:
    """Run the seed for PREVIEW_PROFILE (default: demo)."""
    profile = os.environ.get("PREVIEW_PROFILE", "demo")
    try:
        async with AsyncSessionLocal() as db:
            print(await seed(db, profile))
    except SeedError as exc:
        print(f"seed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
