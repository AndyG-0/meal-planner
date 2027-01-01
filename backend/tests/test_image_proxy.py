"""Tests for the authenticated recipe image proxy and its SSRF guards."""

import ipaddress

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models import BlockedImageDomain
from app.services import image_proxy

URL = "/api/v1/recipes/image-proxy"
PUBLIC_IP = "93.184.216.34"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

REAL_ASYNC_CLIENT = httpx.AsyncClient


@pytest.fixture
def dns(monkeypatch):
    """Fake DNS: hostname -> list of addresses. IP literals resolve to themselves."""
    table: dict[str, list[str]] = {"images.example.com": [PUBLIC_IP]}

    async def fake_resolve(host: str, port: int) -> list[str]:
        if host in table:
            return table[host]
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise OSError("no such host") from None
        return [host]

    monkeypatch.setattr(image_proxy, "resolve_host", fake_resolve)
    return table


@pytest.fixture
def upstream(monkeypatch):
    """Route the proxy's outgoing requests to a handler; records every request made."""
    state: dict = {"requests": [], "handler": None}

    def transport_handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        return state["handler"](request)

    transport = httpx.MockTransport(transport_handler)

    def factory(*args, **kwargs):
        kwargs["transport"] = transport
        return REAL_ASYNC_CLIENT(*args, **kwargs)

    monkeypatch.setattr(image_proxy.httpx, "AsyncClient", factory)
    return state


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_requires_login(client: AsyncClient, dns, upstream):
    upstream["handler"] = lambda r: httpx.Response(200, content=PNG)
    response = await client.get(URL, params={"image_url": "https://images.example.com/a.png"})
    assert response.status_code == 401
    assert upstream["requests"] == []


@pytest.mark.asyncio
async def test_old_unauthenticated_proxy_is_gone(client: AsyncClient):
    response = await client.get("/image-proxy", params={"image_url": "http://127.0.0.1/"})
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_fetches_public_image_pinned_to_checked_ip(
    client: AsyncClient, test_token, dns, upstream
):
    upstream["handler"] = lambda r: httpx.Response(
        200, content=PNG, headers={"content-type": "image/png"}
    )
    response = await client.get(
        URL, params={"image_url": "https://images.example.com/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "access-control-allow-origin" not in response.headers

    [sent] = upstream["requests"]
    assert sent.url.host == PUBLIC_IP
    assert sent.headers["host"] == "images.example.com"
    assert sent.extensions["sni_hostname"] == "images.example.com"


@pytest.mark.asyncio
async def test_international_domain_uses_ascii_host(client: AsyncClient, test_token, dns, upstream):
    dns["xn--mnchen-3ya.de"] = [PUBLIC_IP]
    upstream["handler"] = lambda r: httpx.Response(
        200, content=PNG, headers={"content-type": "image/png"}
    )
    response = await client.get(
        URL, params={"image_url": "https://münchen.de/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 200
    [sent] = upstream["requests"]
    assert sent.headers["host"] == "xn--mnchen-3ya.de"
    assert sent.extensions["sni_hostname"] == "xn--mnchen-3ya.de"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "image_url",
    [
        "http://127.0.0.1/a.png",
        "http://localhost/a.png",
        "http://[::1]/a.png",
        "http://[::ffff:127.0.0.1]/a.png",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/a.png",
        "http://192.168.1.1/a.png",
        "http://db:5432/",
        "http://0.0.0.0/a.png",
        "file:///etc/passwd",
        "ftp://images.example.com/a.png",
        "https://user:pass@images.example.com/a.png",
        "not a url",
    ],
)
async def test_rejects_internal_and_non_http_urls(
    client: AsyncClient, test_token, dns, upstream, image_url
):
    dns["localhost"] = ["127.0.0.1"]
    dns["db"] = ["172.18.0.2"]
    upstream["handler"] = lambda r: httpx.Response(
        200, content=PNG, headers={"content-type": "image/png"}
    )
    response = await client.get(URL, params={"image_url": image_url}, headers=auth(test_token))
    assert response.status_code == 400
    assert upstream["requests"] == []


@pytest.mark.asyncio
async def test_rejects_host_with_any_private_address(
    client: AsyncClient, test_token, dns, upstream
):
    dns["mixed.example.com"] = [PUBLIC_IP, "10.0.0.1"]
    upstream["handler"] = lambda r: httpx.Response(200, content=PNG)
    response = await client.get(
        URL, params={"image_url": "https://mixed.example.com/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 400
    assert upstream["requests"] == []


@pytest.mark.asyncio
async def test_redirect_to_internal_host_is_not_followed(
    client: AsyncClient, test_token, dns, upstream
):
    upstream["handler"] = lambda r: httpx.Response(
        302, headers={"location": "http://169.254.169.254/latest/meta-data/"}
    )
    response = await client.get(
        URL, params={"image_url": "https://images.example.com/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 400
    assert len(upstream["requests"]) == 1


@pytest.mark.asyncio
async def test_follows_public_relative_redirect(client: AsyncClient, test_token, dns, upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old.png":
            return httpx.Response(301, headers={"location": "/new.png"})
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})

    upstream["handler"] = handler
    response = await client.get(
        URL, params={"image_url": "https://images.example.com/old.png"}, headers=auth(test_token)
    )
    assert response.status_code == 200
    assert [r.url.path for r in upstream["requests"]] == ["/old.png", "/new.png"]
    assert upstream["requests"][1].headers["host"] == "images.example.com"


@pytest.mark.asyncio
async def test_too_many_redirects(client: AsyncClient, test_token, dns, upstream):
    upstream["handler"] = lambda r: httpx.Response(302, headers={"location": "/again.png"})
    response = await client.get(
        URL, params={"image_url": "https://images.example.com/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 400
    assert len(upstream["requests"]) == image_proxy.MAX_REDIRECTS + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("content_type", ["text/html", "application/json", ""])
async def test_rejects_non_image_content(
    client: AsyncClient, test_token, dns, upstream, content_type
):
    upstream["handler"] = lambda r: httpx.Response(
        200, content=b"secret", headers={"content-type": content_type}
    )
    response = await client.get(
        URL, params={"image_url": "https://images.example.com/a"}, headers=auth(test_token)
    )
    assert response.status_code == 400
    assert response.json()["detail"] == image_proxy.MSG_NOT_IMAGE


@pytest.mark.asyncio
async def test_rejects_images_over_the_size_cap(
    client: AsyncClient, test_token, dns, upstream, monkeypatch
):
    monkeypatch.setattr(image_proxy, "MAX_IMAGE_BYTES", 16)

    async def body():
        for _ in range(10):
            yield b"x" * 8

    # No Content-Length, so the cap has to be enforced while streaming.
    upstream["handler"] = lambda r: httpx.Response(
        200, content=body(), headers={"content-type": "image/png"}
    )
    response = await client.get(
        URL, params={"image_url": "https://images.example.com/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 400
    assert response.json()["detail"] == image_proxy.MSG_TOO_LARGE


@pytest.mark.asyncio
async def test_rejects_declared_size_over_cap(client: AsyncClient, test_token, dns, upstream):
    too_big = str(image_proxy.MAX_IMAGE_BYTES + 1)
    upstream["handler"] = lambda r: httpx.Response(
        200, content=PNG, headers={"content-type": "image/png", "content-length": too_big}
    )
    response = await client.get(
        URL,
        params={"image_url": "https://images.example.com/a.png", "validate_only": "true"},
        headers=auth(test_token),
    )
    assert response.status_code == 400
    assert response.json()["detail"] == image_proxy.MSG_TOO_LARGE


@pytest.mark.asyncio
async def test_upstream_error_is_generic_and_does_not_auto_block(
    client: AsyncClient, test_token, dns, upstream, db_session
):
    upstream["handler"] = lambda r: httpx.Response(403, text="internal secret page")
    response = await client.get(
        URL, params={"image_url": "https://images.example.com/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 400
    assert response.json()["detail"] == image_proxy.MSG_UNREACHABLE

    result = await db_session.execute(select(BlockedImageDomain))
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_connection_error_text_is_not_returned(
    client: AsyncClient, test_token, dns, upstream
):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connect to 10.1.2.3:6379 refused")

    upstream["handler"] = handler
    response = await client.get(
        URL, params={"image_url": "https://images.example.com/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 400
    assert response.json()["detail"] == image_proxy.MSG_UNREACHABLE


@pytest.mark.asyncio
async def test_blocked_domain_is_refused(
    client: AsyncClient, test_token, dns, upstream, db_session
):
    db_session.add(BlockedImageDomain(domain="images.example.com", reason="test"))
    await db_session.commit()
    upstream["handler"] = lambda r: httpx.Response(200, content=PNG)

    response = await client.get(
        URL, params={"image_url": "https://www.images.example.com/a.png"}, headers=auth(test_token)
    )
    assert response.status_code == 403
    assert "blocked" in response.json()["detail"]
    assert upstream["requests"] == []


@pytest.mark.asyncio
async def test_validate_only(client: AsyncClient, test_token, dns, upstream):
    upstream["handler"] = lambda r: httpx.Response(
        200, content=PNG, headers={"content-type": "image/jpeg"}
    )
    response = await client.get(
        URL,
        params={"image_url": "https://images.example.com/a.jpg", "validate_only": "true"},
        headers=auth(test_token),
    )
    assert response.status_code == 200
    assert response.json() == {"success": True, "domain": "images.example.com"}


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("8.8.8.8", True),
        ("2606:4700:4700::1111", True),
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("172.16.0.1", False),
        ("192.168.0.1", False),
        ("100.64.0.1", False),
        ("169.254.169.254", False),
        ("0.0.0.0", False),
        ("224.0.0.1", False),
        ("::1", False),
        ("fe80::1%eth0", False),
        ("fd00::1", False),
        ("::ffff:10.0.0.1", False),
        ("garbage", False),
    ],
)
def test_is_public_address(address: str, public: bool):
    assert image_proxy.is_public_address(address) is public
