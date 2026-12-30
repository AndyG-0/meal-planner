"""Tests for the preview seed (app/preview/seed.py) and settings from secret files."""

from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import recipes as recipes_endpoints
from app.config import BACKEND_DIR, Settings
from app.models import Calendar, CalendarMeal, OpenAISettings, Recipe, User
from app.preview import seed as preview_seed
from app.utils.auth import SEED_USERNAME, get_password_hash, verify_password

WEDNESDAY = date(2026, 12, 30)


async def count(db: AsyncSession, model: type) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def test_demo_seed_creates_admin_recipes_and_week(db_session: AsyncSession) -> None:
    await preview_seed.seed(db_session, "demo", today=WEDNESDAY)

    user = (
        await db_session.execute(select(User).where(User.username == preview_seed.DEMO_USERNAME))
    ).scalar_one()
    assert user.is_admin
    assert verify_password(preview_seed.DEMO_PASSWORD, user.password_hash)
    assert await count(db_session, Recipe) > 7

    calendar = (
        await db_session.execute(select(Calendar).where(Calendar.owner_id == user.id))
    ).scalar_one()
    assert calendar.name == preview_seed.DEMO_CALENDAR
    meals = (
        (await db_session.execute(select(CalendarMeal).order_by(CalendarMeal.meal_date)))
        .scalars()
        .all()
    )
    # Sunday to Saturday of the week containing Wednesday 30 December
    assert [m.meal_date.date().isoformat() for m in meals] == [
        f"2026-12-{day}" for day in (27, 28, 29, 30, 31)
    ] + ["2027-01-01", "2027-01-02"]
    assert {m.meal_type for m in meals} == {"dinner"}


async def test_demo_week_on_a_sunday_starts_that_day(db_session: AsyncSession) -> None:
    await preview_seed.seed(db_session, "demo", today=date(2027, 1, 3))

    first = (
        await db_session.execute(select(CalendarMeal).order_by(CalendarMeal.meal_date).limit(1))
    ).scalar_one()
    assert first.meal_date.date() == date(2027, 1, 3)


async def test_demo_seed_keeps_reviewer_changes_on_rerun(db_session: AsyncSession) -> None:
    await preview_seed.seed(db_session, "demo", today=WEDNESDAY)
    user = (
        await db_session.execute(select(User).where(User.username == preview_seed.DEMO_USERNAME))
    ).scalar_one()
    user.password_hash = "changed-in-the-app"
    meal = (await db_session.execute(select(CalendarMeal).limit(1))).scalar_one()
    await db_session.delete(meal)
    await db_session.commit()
    recipes = await count(db_session, Recipe)

    await preview_seed.seed(db_session, "demo", today=WEDNESDAY)

    await db_session.refresh(user)
    assert user.password_hash == "changed-in-the-app"
    assert await count(db_session, CalendarMeal) == 6
    assert await count(db_session, Calendar) == 1
    assert await count(db_session, Recipe) == recipes


async def test_demo_seed_and_app_import_add_each_built_in_recipe_once(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # import_seed_recipes looks for app/data/seed_recipes.json (a known path bug); point it at
    # backend/data, as it will once that is fixed, to check the two imports share their owner.
    monkeypatch.setattr(
        recipes_endpoints, "__file__", str(BACKEND_DIR / "app" / "api" / "v1" / "recipes.py")
    )
    await preview_seed.seed(db_session, "demo", today=WEDNESDAY)
    seeded = await count(db_session, Recipe)

    result = await recipes_endpoints.import_seed_recipes(db=db_session)

    assert result["imported"] == 0
    assert await count(db_session, Recipe) == seeded
    owners = (await db_session.execute(select(Recipe.owner_id).distinct())).scalars().all()
    seed_user = await recipes_endpoints.get_or_create_seed_user(db_session)
    assert owners == [seed_user.id]


async def test_seed_recipes_owner_cannot_sign_in(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    await preview_seed.seed(db_session, "demo", today=WEDNESDAY)
    seed_user = (
        await db_session.execute(select(User).where(User.username == SEED_USERNAME))
    ).scalar_one()
    assert not verify_password("seed_password_123", seed_user.password_hash)

    # A copy seeded before this fix has the account with the old fixed password.
    seed_user.password_hash = get_password_hash("seed_password_123")
    await db_session.commit()

    login = await client.post(
        "/api/v1/auth/login",
        data={"username": SEED_USERNAME, "password": "seed_password_123"},
    )
    assert login.status_code == 401
    assert "access_token" not in login.json()


async def test_live_seed_uses_secrets(db_session: AsyncSession, tmp_path: Path) -> None:
    (tmp_path / "PREVIEW_ADMIN_PASSWORD").write_text("live-password-123\n")
    (tmp_path / "OPENAI_API_KEY").write_text("sk-test-not-real")

    await preview_seed.seed(db_session, "live", secrets_dir=tmp_path)

    user = (
        await db_session.execute(select(User).where(User.username == preview_seed.LIVE_USERNAME))
    ).scalar_one()
    assert user.is_admin
    assert verify_password("live-password-123", user.password_hash)
    ai = (await db_session.execute(select(OpenAISettings))).scalar_one()
    assert ai.id == 1
    assert ai.api_key == "sk-test-not-real"
    assert await count(db_session, Calendar) == 0


async def test_live_seed_refuses_without_admin_password(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    with pytest.raises(preview_seed.SeedError, match="PREVIEW_ADMIN_PASSWORD"):
        await preview_seed.seed(db_session, "live", secrets_dir=tmp_path)
    assert await count(db_session, User) == 0


async def test_unknown_profile_is_refused(db_session: AsyncSession) -> None:
    with pytest.raises(preview_seed.SeedError, match="demo or live"):
        await preview_seed.seed(db_session, "production")


def test_settings_read_secret_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://mealplanner@db:5432/mealplanner")
    (tmp_path / "SECRET_KEY").write_text("from-a-file\n")
    (tmp_path / "DATABASE_PASSWORD").write_text("p@ss/w%rd")

    settings = Settings(_env_file=None, _secrets_dir=tmp_path)

    assert settings.SECRET_KEY == "from-a-file"
    assert (
        settings.DATABASE_URL
        == "postgresql+asyncpg://mealplanner:p%40ss%2Fw%25rd@db:5432/mealplanner"
    )


def test_settings_without_database_password_keep_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:pw@db/x")

    assert Settings(_env_file=None).DATABASE_URL == "postgresql+asyncpg://u:pw@db/x"
