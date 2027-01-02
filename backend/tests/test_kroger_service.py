"""Tests for KrogerService OAuth authorization URL generation."""

from urllib.parse import parse_qs, urlparse

import pytest

from app.services import kroger_service
from app.services.kroger_service import KrogerAPIError, KrogerService


def test_get_authorization_url_encodes_redirect_uri_and_state():
    """Query string delimiters and fragments in redirect_uri and state must be URL-encoded."""
    redirect_uri = "https://app.example.com/kroger/callback?from=list&tab=cart#top"
    state = "tok+1=2&injected=yes?q=1#frag"
    service = KrogerService(
        oauth_client_id="client-id",
        oauth_client_secret="client-secret",
        redirect_uri=redirect_uri,
        base_url="https://api.kroger.com",
    )

    url = service.get_authorization_url(state=state)
    parsed = urlparse(url)

    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == (
        "https://api.kroger.com/v1/connect/oauth2/authorize"
    )
    assert parsed.fragment == ""
    assert parse_qs(parsed.query) == {
        "client_id": ["client-id"],
        "redirect_uri": [redirect_uri],
        "response_type": ["code"],
        "scope": ["cart.basic:write"],
        "state": [state],
    }


def test_get_authorization_url_without_state():
    """Omitting state excludes it while still encoding redirect_uri."""
    redirect_uri = "https://app.example.com/callback?next=/grocery&mode=compact"
    service = KrogerService(
        oauth_client_id="client-id",
        oauth_client_secret="client-secret",
        redirect_uri=redirect_uri,
        base_url="https://api.kroger.com",
    )

    url = service.get_authorization_url()
    parsed = urlparse(url)

    assert parse_qs(parsed.query) == {
        "client_id": ["client-id"],
        "redirect_uri": [redirect_uri],
        "response_type": ["code"],
        "scope": ["cart.basic:write"],
    }


def test_get_authorization_url_requires_oauth_credentials(monkeypatch):
    """Missing OAuth credentials raise KrogerAPIError."""
    monkeypatch.setattr(kroger_service.settings, "KROGER_OAUTH_CLIENT_ID", "")
    monkeypatch.setattr(kroger_service.settings, "KROGER_OAUTH_CLIENT_SECRET", "")
    monkeypatch.setattr(kroger_service.settings, "KROGER_REDIRECT_URI", "")
    service = KrogerService(
        oauth_client_id="",
        oauth_client_secret="",
        redirect_uri="",
    )

    with pytest.raises(KrogerAPIError, match="not configured"):
        service.get_authorization_url()
