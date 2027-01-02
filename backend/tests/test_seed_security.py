"""Tests for seed recipe import authorization and seed user password rotation."""

import importlib.util

from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api.v1.endpoints import recipes as recipes_endpoints
from app.config import BACKEND_DIR
from app.models import Recipe, User
from app.utils.auth import (
    SEED_USERNAME,
    create_access_token,
    get_password_hash,
    verify_password,
)

MIGRATION_PATH = BACKEND_DIR / "alembic" / "versions" / "6c8e4b2a9d10_rotate_seed_user_password.py"


def _load_migration() -> object:
    spec = importlib.util.spec_from_file_location("rotate_seed_user_password", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_seed_import_requires_authentication(client: AsyncClient) -> None:
    response = await client.post("/api/v1/recipes/seed/import")
    assert response.status_code == 401


async def test_seed_import_requires_admin(client: AsyncClient, test_token: str) -> None:
    response = await client.post(
        "/api/v1/recipes/seed/import",
        headers={"Authorization": f"Bearer {test_token}"},
    )
    assert response.status_code == 403


async def test_seed_import_allows_admin(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
) -> None:
    admin = User(
        username="seedadmin",
        email="seedadmin@example.com",
        password_hash=get_password_hash("admin-password"),
        is_admin=True,
    )
    db_session.add(admin)
    await db_session.commit()
    await db_session.refresh(admin)

    monkeypatch.setattr(
        recipes_endpoints, "__file__", str(BACKEND_DIR / "app" / "api" / "v1" / "recipes.py")
    )

    token = create_access_token({"sub": str(admin.id)})
    response = await client.post(
        "/api/v1/recipes/seed/import",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["imported"] > 0

    seed_user = (
        await db_session.execute(select(User).where(User.username == SEED_USERNAME))
    ).scalar_one()
    recipes = (
        (await db_session.execute(select(Recipe).where(Recipe.owner_id == seed_user.id)))
        .scalars()
        .all()
    )
    assert len(recipes) == body["imported"]


async def test_migration_rotates_seed_user_password(
    test_engine: AsyncEngine, db_session: AsyncSession
) -> None:
    assert MIGRATION_PATH.exists(), f"Missing migration: {MIGRATION_PATH}"
    old_seed_hash = get_password_hash("seed_password_123")
    regular_hash = get_password_hash("regular-password")
    db_session.add_all(
        [
            User(
                username=SEED_USERNAME,
                email="seed@recipes.local",
                password_hash=old_seed_hash,
                is_admin=False,
            ),
            User(
                username="alice",
                email="alice@example.com",
                password_hash=regular_hash,
                is_admin=False,
            ),
        ]
    )
    await db_session.commit()

    migration = _load_migration()

    def run_upgrade(sync_conn) -> None:
        with Operations.context(MigrationContext.configure(sync_conn)):
            migration.upgrade()

    def run_downgrade(sync_conn) -> None:
        with Operations.context(MigrationContext.configure(sync_conn)):
            migration.downgrade()

    async with test_engine.begin() as conn:
        await conn.run_sync(run_upgrade)

    seed_user = (
        await db_session.execute(select(User).where(User.username == SEED_USERNAME))
    ).scalar_one()
    await db_session.refresh(seed_user)
    alice = (await db_session.execute(select(User).where(User.username == "alice"))).scalar_one()
    await db_session.refresh(alice)

    assert seed_user.password_hash != old_seed_hash
    assert not verify_password("seed_password_123", seed_user.password_hash)
    assert alice.password_hash == regular_hash
    assert verify_password("regular-password", alice.password_hash)

    # Downgrade must not restore the old known password.
    async with test_engine.begin() as conn:
        await conn.run_sync(run_downgrade)
    await db_session.refresh(seed_user)
    assert not verify_password("seed_password_123", seed_user.password_hash)


async def test_migration_succeeds_without_seed_user(test_engine: AsyncEngine) -> None:
    assert MIGRATION_PATH.exists(), f"Missing migration: {MIGRATION_PATH}"
    migration = _load_migration()

    def run_upgrade(sync_conn) -> None:
        with Operations.context(MigrationContext.configure(sync_conn)):
            migration.upgrade()

    async with test_engine.begin() as conn:
        await conn.run_sync(run_upgrade)
