"""Test password reset functionality."""

from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.models import EmailSettings, FeatureToggle, PasswordResetToken, User
from app.utils.auth import get_password_hash


@pytest.mark.asyncio
async def test_password_reset_config_default(client: AsyncClient, db_session: AsyncSession):
    """Test password reset config endpoint with default settings."""
    # Create default email settings
    email_settings = EmailSettings(
        id=1,
        admin_email="admin@test.com",
        sendgrid_api_key=None,
    )
    db_session.add(email_settings)
    await db_session.commit()

    response = await client.get("/api/v1/auth/password-reset-config")
    assert response.status_code == 200
    data = response.json()
    assert data["email_enabled"] is False
    assert data["admin_email"] == "admin@test.com"


@pytest.mark.asyncio
async def test_password_reset_config_no_email_settings(client: AsyncClient):
    """Test password reset config endpoint without email settings in DB."""
    response = await client.get("/api/v1/auth/password-reset-config")
    assert response.status_code == 200
    data = response.json()
    assert data["email_enabled"] is False
    # Should fallback to settings.ADMIN_EMAIL
    assert "admin_email" in data


class FakeEmailService:
    """Stands in for SendGrid and records the reset links it was asked to send."""

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    def is_configured(self) -> bool:
        return True

    async def send_password_reset_email(
        self, to_email: str, reset_link: str, user_name: str | None = None
    ) -> bool:
        self.sent.append({"to_email": to_email, "reset_link": reset_link})
        return True


@pytest.fixture
def fake_email(monkeypatch: pytest.MonkeyPatch) -> FakeEmailService:
    fake = FakeEmailService()
    monkeypatch.setattr(auth_endpoints, "get_email_service", lambda **_: fake)
    return fake


async def _enable_sendgrid(db_session: AsyncSession) -> None:
    db_session.add(
        FeatureToggle(feature_key="sendgrid_email", feature_name="SendGrid", is_enabled=True)
    )
    db_session.add(EmailSettings(id=1, admin_email="admin@test.com", sendgrid_api_key="SG.fake"))
    await db_session.commit()


async def _create_user(db_session: AsyncSession) -> User:
    user = User(
        username="testuser",
        email="test@example.com",
        password_hash=get_password_hash("oldpassword"),
    )
    db_session.add(user)
    await db_session.commit()
    return user


@pytest.mark.asyncio
async def test_forgot_password_without_email_returns_no_token(
    client: AsyncClient, db_session: AsyncSession, fake_email: FakeEmailService
):
    """With the default config (SendGrid toggle off) no token is returned or created."""
    user = await _create_user(db_session)

    response = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "test@example.com"},
    )
    assert response.status_code == 200
    assert response.json() == {"message": auth_endpoints.FORGOT_PASSWORD_MESSAGE}

    tokens = await db_session.execute(
        select(PasswordResetToken).where(PasswordResetToken.user_id == user.id)
    )
    assert tokens.scalars().all() == []
    assert fake_email.sent == []


@pytest.mark.asyncio
async def test_forgot_password_response_same_for_unknown_email(
    client: AsyncClient, db_session: AsyncSession, fake_email: FakeEmailService
):
    """Known and unknown emails get the same response, so it can't be used to find accounts."""
    await _enable_sendgrid(db_session)
    await _create_user(db_session)

    known = await client.post("/api/v1/auth/forgot-password", json={"email": "test@example.com"})
    unknown = await client.post("/api/v1/auth/forgot-password", json={"email": "no@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json() == {"message": auth_endpoints.FORGOT_PASSWORD_MESSAGE}
    assert [m["to_email"] for m in fake_email.sent] == ["test@example.com"]


@pytest.mark.asyncio
async def test_forgot_password_flow(
    client: AsyncClient, db_session: AsyncSession, fake_email: FakeEmailService
):
    """Test complete forgot password flow, with the token taken from the emailed link."""
    await _enable_sendgrid(db_session)
    await _create_user(db_session)

    # Request password reset
    response = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "test@example.com"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "token" not in data
    assert data == {"message": auth_endpoints.FORGOT_PASSWORD_MESSAGE}

    # The token only goes out in the email
    assert len(fake_email.sent) == 1
    token = parse_qs(urlparse(fake_email.sent[0]["reset_link"]).query)["token"][0]

    # Reset password with token
    response = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "newpassword123"},
    )
    assert response.status_code == 200
    assert response.json()["message"] == "Password has been reset successfully"

    # Try to login with new password
    response = await client.post(
        "/api/v1/auth/login",
        data={"username": "testuser", "password": "newpassword123"},
    )
    assert response.status_code == 200
    assert "access_token" in response.json()


@pytest.mark.asyncio
async def test_forgot_password_invalid_email(client: AsyncClient):
    """Test forgot password with non-existent email."""
    response = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "nonexistent@example.com"},
    )
    # Should still return success for security
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_reset_password_invalid_token(client: AsyncClient):
    """Test reset password with invalid token."""
    response = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": "invalid-token", "new_password": "newpassword123"},
    )
    assert response.status_code == 400
    assert "Invalid" in response.json()["detail"]


@pytest.mark.asyncio
async def test_reset_password_used_token(client: AsyncClient, db_session: AsyncSession):
    """Test reset password with already used token."""
    from datetime import datetime, timedelta

    # Create a test user
    user = User(
        username="testuser",
        email="test@example.com",
        password_hash=get_password_hash("password"),
    )
    db_session.add(user)
    await db_session.commit()

    # Create a used token
    token = PasswordResetToken(
        user_id=user.id,
        token="used-token",
        expires_at=datetime.utcnow() + timedelta(hours=1),
        used_at=datetime.utcnow(),
    )
    db_session.add(token)
    await db_session.commit()

    # Try to use the token
    response = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": "used-token", "new_password": "newpassword123"},
    )
    assert response.status_code == 400
    assert "Invalid" in response.json()["detail"]


@pytest.mark.asyncio
async def test_force_password_change_login_blocked(client: AsyncClient, db_session: AsyncSession):
    """Test that users with force_password_change=True cannot login."""
    # Create a test user with force_password_change flag
    user = User(
        username="forceduser",
        email="forced@example.com",
        password_hash=get_password_hash("password"),
        force_password_change=True,
    )
    db_session.add(user)
    await db_session.commit()

    # Try to login
    response = await client.post(
        "/api/v1/auth/login",
        data={"username": "forceduser", "password": "password"},
    )
    assert response.status_code == 403
    assert "change your password" in response.json()["detail"].lower()
