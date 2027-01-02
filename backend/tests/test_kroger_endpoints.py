"""Tests for Kroger API endpoints."""

from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import kroger as kroger_endpoint
from app.models import (
    FeatureToggle,
    KrogerAppCart,
    KrogerBrandUrls,
    KrogerSettings,
    KrogerUserAuth,
    KrogerUserLocation,
    User,
)
from app.services.kroger_service import KrogerAPIError
from app.utils.auth import create_access_token, get_password_hash


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _enable_feature(db: AsyncSession, key: str, enabled: bool = True) -> None:
    toggle = FeatureToggle(feature_key=key, feature_name=key, is_enabled=enabled)
    db.add(toggle)
    await db.commit()


async def _create_admin(db: AsyncSession) -> tuple[User, str]:
    admin = User(
        username="krogeradmin",
        email="krogeradmin@example.com",
        password_hash=get_password_hash("password"),
        is_admin=True,
    )
    db.add(admin)
    await db.commit()
    await db.refresh(admin)
    token = create_access_token({"sub": str(admin.id)})
    return admin, token


class FakeKrogerService:
    """Stub KrogerService for endpoint tests."""

    def __init__(
        self,
        *,
        has_client: bool = True,
        has_oauth: bool = True,
        locations_resp: dict[str, Any] | None = None,
        products_resp: dict[str, Any] | None = None,
        token_resp: dict[str, Any] | None = None,
        cart_resp: dict[str, Any] | None = None,
        add_cart_resp: dict[str, Any] | None = None,
        error: KrogerAPIError | None = None,
        error_on_call: int | None = None,
    ) -> None:
        self.has_client = has_client
        self.has_oauth = has_oauth
        self.locations_resp = locations_resp or {"data": [], "meta": {"total": 0}}
        self.products_resp = products_resp or {"data": []}
        self.token_resp = token_resp or {
            "access_token": "tok-123",
            "refresh_token": "ref-456",
            "expires_in": 1800,
            "scope": "cart.basic:write",
        }
        self.cart_resp = cart_resp or {"items": [], "total_quantity": 0}
        self.add_cart_resp = add_cart_resp or {"success": True, "items_added": 1}
        self.error = error
        self.error_on_call = error_on_call
        self.add_cart_calls: list[list[dict[str, Any]]] = []

    def has_client_credentials(self) -> bool:
        return self.has_client

    def has_oauth_credentials(self) -> bool:
        return self.has_oauth

    def get_authorization_url(self, state: str | None = None) -> str:
        return f"https://api.kroger.com/v1/connect/oauth2/authorize?state={state}"

    async def search_locations(self, **kwargs: Any) -> dict[str, Any]:
        if self.error:
            raise self.error
        return self.locations_resp

    async def search_products(self, **kwargs: Any) -> dict[str, Any]:
        if self.error:
            raise self.error
        return self.products_resp

    async def exchange_code_for_token(self, code: str) -> dict[str, Any]:
        if self.error:
            raise self.error
        return self.token_resp

    async def add_to_cart(
        self, db: AsyncSession, user_id: int, items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        self.add_cart_calls.append(items)
        if self.error and (
            self.error_on_call is None or len(self.add_cart_calls) == self.error_on_call
        ):
            raise self.error
        return self.add_cart_resp

    async def get_cart(self, db: AsyncSession, user_id: int) -> dict[str, Any]:
        if self.error:
            raise self.error
        return self.cart_resp


def _patch_service(monkeypatch: pytest.MonkeyPatch, service: FakeKrogerService) -> None:
    async def fake_get_service(_db: AsyncSession) -> FakeKrogerService:
        return service

    monkeypatch.setattr(kroger_endpoint, "get_kroger_service", fake_get_service)


@pytest.mark.asyncio
async def test_feature_disabled_returns_403(
    client: AsyncClient, test_token: str, db_session: AsyncSession
) -> None:
    resp = await client.post(
        "/api/v1/kroger/locations/search",
        json={"zip_code": "45202"},
        headers=_auth(test_token),
    )
    assert resp.status_code == 403

    await _enable_feature(db_session, "kroger_shopping_cart", enabled=False)
    resp = await client.get("/api/v1/kroger/auth/status", headers=_auth(test_token))
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_search_locations_success_and_missing_creds(
    client: AsyncClient,
    test_token: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _enable_feature(db_session, "kroger_product_search")

    _patch_service(monkeypatch, FakeKrogerService(has_client=False))
    resp = await client.post(
        "/api/v1/kroger/locations/search",
        json={"zip_code": "45202"},
        headers=_auth(test_token),
    )
    assert resp.status_code == 503

    _patch_service(
        monkeypatch,
        FakeKrogerService(
            locations_resp={
                "data": [
                    {
                        "locationId": "01400441",
                        "name": "Kroger Downtown",
                        "address": {
                            "addressLine1": "100 Main St",
                            "city": "Cincinnati",
                            "state": "OH",
                            "zipCode": "45202",
                        },
                        "phone": "513-555-0100",
                        "chain": "KROGER",
                        "distance": 1.2,
                        "departments": [{"name": "Produce"}, {"name": "Bakery"}],
                    }
                ],
                "meta": {"total": 1},
            }
        ),
    )
    resp = await client.post(
        "/api/v1/kroger/locations/search",
        json={"zip_code": "45202", "radius_in_miles": 10, "limit": 5},
        headers=_auth(test_token),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["locations"][0]["location_id"] == "01400441"
    assert body["locations"][0]["departments"] == ["Produce", "Bakery"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("api_status", "expected_http"),
    [(403, 403), (400, 400), (500, 503), (None, 503)],
)
async def test_search_locations_api_errors(
    client: AsyncClient,
    test_token: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    api_status: int | None,
    expected_http: int,
) -> None:
    await _enable_feature(db_session, "kroger_product_search")
    _patch_service(
        monkeypatch,
        FakeKrogerService(error=KrogerAPIError("boom", status_code=api_status)),
    )
    resp = await client.post(
        "/api/v1/kroger/locations/search",
        json={"zip_code": "45202"},
        headers=_auth(test_token),
    )
    assert resp.status_code == expected_http


@pytest.mark.asyncio
async def test_save_update_and_get_current_location(
    client: AsyncClient, test_token: str, db_session: AsyncSession
) -> None:
    await _enable_feature(db_session, "kroger_product_search")

    resp = await client.get("/api/v1/kroger/locations/current", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json() is None

    payload = {
        "location_id": "01400441",
        "location_name": "Kroger #1",
        "location_address": "100 Main St",
        "location_chain": "Kroger",
    }
    resp = await client.post(
        "/api/v1/kroger/locations/save", json=payload, headers=_auth(test_token)
    )
    assert resp.status_code == 200
    assert resp.json()["location_id"] == "01400441"

    payload["location_id"] = "01400999"
    payload["location_name"] = "Kroger #2"
    resp = await client.post(
        "/api/v1/kroger/locations/save", json=payload, headers=_auth(test_token)
    )
    assert resp.status_code == 200
    assert resp.json()["location_id"] == "01400999"

    resp = await client.get("/api/v1/kroger/locations/current", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json()["location_name"] == "Kroger #2"


@pytest.mark.asyncio
async def test_search_products_success_and_missing_creds(
    client: AsyncClient,
    test_token: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _enable_feature(db_session, "kroger_product_search")

    _patch_service(monkeypatch, FakeKrogerService(has_client=False))
    resp = await client.post(
        "/api/v1/kroger/products/search",
        json={"term": "milk", "location_id": "01400441"},
        headers=_auth(test_token),
    )
    assert resp.status_code == 503

    _patch_service(
        monkeypatch,
        FakeKrogerService(
            products_resp={
                "data": [
                    {
                        "productId": "p1",
                        "brand": "Kroger",
                        "description": "Whole Milk",
                        "items": [
                            {
                                "itemId": "0001111041700",
                                "size": "1 gal",
                                "price": {"regular": 3.49, "promo": 2.99},
                            }
                        ],
                        "images": [
                            {
                                "perspective": "back",
                                "sizes": [{"url": "https://img.example.com/back.jpg"}],
                            },
                            {
                                "perspective": "front",
                                "sizes": [{"url": "https://img.example.com/front.jpg"}],
                            },
                        ],
                        "categories": ["Dairy"],
                        "aisleLocations": [{"number": "12"}],
                    },
                    {
                        "productId": "p2",
                        "description": "Bread",
                        "items": [{"itemId": "0002", "price": {"regular": 2.50}}],
                        "images": [
                            {
                                "perspective": "side",
                                "sizes": [{"url": "https://img.example.com/side.jpg"}],
                            }
                        ],
                    },
                ]
            }
        ),
    )
    resp = await client.post(
        "/api/v1/kroger/products/search",
        json={"term": "milk", "location_id": "01400441", "limit": 2},
        headers=_auth(test_token),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert body["has_more"] is True
    assert body["products"][0]["on_sale"] is True
    assert body["products"][0]["price"] == 2.99
    assert body["products"][0]["image_url"] == "https://img.example.com/front.jpg"
    assert body["products"][1]["on_sale"] is False
    assert body["products"][1]["image_url"] == "https://img.example.com/side.jpg"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("api_status", "expected_http"),
    [(403, 403), (404, 404), (400, 400), (502, 503), (None, 503)],
)
async def test_search_products_api_errors(
    client: AsyncClient,
    test_token: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    api_status: int | None,
    expected_http: int,
) -> None:
    await _enable_feature(db_session, "kroger_product_search")
    _patch_service(
        monkeypatch,
        FakeKrogerService(error=KrogerAPIError("product err", status_code=api_status)),
    )
    resp = await client.post(
        "/api/v1/kroger/products/search",
        json={"term": "milk", "location_id": "01400441"},
        headers=_auth(test_token),
    )
    assert resp.status_code == expected_http


@pytest.mark.asyncio
async def test_oauth_authorize_callback_status_and_logout(
    client: AsyncClient,
    test_token: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _enable_feature(db_session, "kroger_shopping_cart")

    # Missing OAuth credentials
    _patch_service(monkeypatch, FakeKrogerService(has_oauth=False))
    resp = await client.get("/api/v1/kroger/auth/authorize", headers=_auth(test_token))
    assert resp.status_code == 503

    # Authorize success
    _patch_service(monkeypatch, FakeKrogerService())
    resp = await client.get("/api/v1/kroger/auth/authorize", headers=_auth(test_token))
    assert resp.status_code == 200
    assert "authorization_url" in resp.json()
    assert resp.json()["state"]

    # Initially unauthenticated
    resp = await client.get("/api/v1/kroger/auth/status", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json()["authenticated"] is False

    # Callback creates auth record
    resp = await client.post(
        "/api/v1/kroger/auth/callback",
        json={"code": "abc"},
        headers=_auth(test_token),
    )
    assert resp.status_code == 200
    assert resp.json()["authenticated"] is True

    # Callback updates existing auth record
    resp = await client.post(
        "/api/v1/kroger/auth/callback",
        json={"code": "xyz"},
        headers=_auth(test_token),
    )
    assert resp.status_code == 200
    assert resp.json()["authenticated"] is True

    # Status reports authenticated
    resp = await client.get("/api/v1/kroger/auth/status", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json()["authenticated"] is True

    # Logout deletes token; second logout is a clean no-op
    resp = await client.post("/api/v1/kroger/logout", headers=_auth(test_token))
    assert resp.status_code == 200
    assert "Successfully logged out" in resp.json()["message"]

    resp = await client.post("/api/v1/kroger/logout", headers=_auth(test_token))
    assert resp.status_code == 200
    assert "No active Kroger session" in resp.json()["message"]

    # Callback API failure -> 400
    _patch_service(monkeypatch, FakeKrogerService(error=KrogerAPIError("bad code")))
    resp = await client.post(
        "/api/v1/kroger/auth/callback",
        json={"code": "bad"},
        headers=_auth(test_token),
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_cart_add_and_get_and_errors(
    client: AsyncClient,
    test_token: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _enable_feature(db_session, "kroger_shopping_cart")

    _patch_service(
        monkeypatch, FakeKrogerService(add_cart_resp={"success": True, "items_added": 2})
    )
    resp = await client.post(
        "/api/v1/kroger/cart/add",
        json={"items": [{"upc": "0001", "quantity": 2, "modality": "PICKUP"}]},
        headers=_auth(test_token),
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True
    assert resp.json()["items_added"] == 2

    _patch_service(monkeypatch, FakeKrogerService(cart_resp={"items": [], "total_quantity": 0}))
    resp = await client.get("/api/v1/kroger/cart", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json()["total_quantity"] == 0

    _patch_service(monkeypatch, FakeKrogerService(error=KrogerAPIError("down")))
    resp = await client.post(
        "/api/v1/kroger/cart/add",
        json={"items": [{"upc": "0001", "quantity": 1}]},
        headers=_auth(test_token),
    )
    assert resp.status_code == 503

    resp = await client.get("/api/v1/kroger/cart", headers=_auth(test_token))
    assert resp.status_code == 503

    _patch_service(monkeypatch, FakeKrogerService(error=KrogerAPIError("401 unauthorized")))
    resp = await client.get("/api/v1/kroger/cart", headers=_auth(test_token))
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_checkout_and_cart_urls_brand_and_fallback(
    client: AsyncClient,
    test_user: User,
    test_token: str,
    db_session: AsyncSession,
) -> None:
    await _enable_feature(db_session, "kroger_shopping_cart")

    # No settings -> 404
    assert (
        await client.get("/api/v1/kroger/checkout-url", headers=_auth(test_token))
    ).status_code == 404
    assert (
        await client.get("/api/v1/kroger/cart-url", headers=_auth(test_token))
    ).status_code == 404

    # Settings with no URLs -> 404
    settings = KrogerSettings(id=1, environment="production")
    db_session.add(settings)
    await db_session.commit()
    assert (
        await client.get("/api/v1/kroger/checkout-url", headers=_auth(test_token))
    ).status_code == 404
    assert (
        await client.get("/api/v1/kroger/cart-url", headers=_auth(test_token))
    ).status_code == 404

    # Default URLs from settings
    settings.checkout_url = "https://www.kroger.com/checkout"
    settings.cart_url = "https://www.kroger.com/cart"
    settings.certification_checkout_url = "https://cert.kroger.com/checkout"
    settings.certification_cart_url = "https://cert.kroger.com/cart"
    await db_session.commit()

    resp = await client.get("/api/v1/kroger/checkout-url", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json() == {
        "checkout_url": "https://www.kroger.com/checkout",
        "environment": "production",
        "brand": None,
    }

    resp = await client.get("/api/v1/kroger/cart-url", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json()["cart_url"] == "https://www.kroger.com/cart"

    # Brand-specific URLs take precedence in production and certification
    db_session.add(
        KrogerUserLocation(
            user_id=test_user.id,
            location_id="01400441",
            location_name="Ralphs",
            location_chain="Ralphs",
        )
    )
    db_session.add(
        KrogerBrandUrls(
            brand="RALPHS",
            display_name="Ralphs",
            checkout_url="https://www.ralphs.com/checkout",
            cart_url="https://www.ralphs.com/cart",
            certification_checkout_url="https://cert.ralphs.com/checkout",
            certification_cart_url="https://cert.ralphs.com/cart",
            is_active=True,
        )
    )
    await db_session.commit()

    resp = await client.get("/api/v1/kroger/checkout-url", headers=_auth(test_token))
    assert resp.json()["checkout_url"] == "https://www.ralphs.com/checkout"
    assert resp.json()["brand"] == "RALPHS"

    resp = await client.get("/api/v1/kroger/cart-url", headers=_auth(test_token))
    assert resp.json()["cart_url"] == "https://www.ralphs.com/cart"
    assert resp.json()["brand"] == "RALPHS"

    settings.environment = "certification"
    await db_session.commit()
    resp = await client.get("/api/v1/kroger/checkout-url", headers=_auth(test_token))
    assert resp.json()["checkout_url"] == "https://cert.ralphs.com/checkout"
    resp = await client.get("/api/v1/kroger/cart-url", headers=_auth(test_token))
    assert resp.json()["cart_url"] == "https://cert.ralphs.com/cart"


@pytest.mark.asyncio
async def test_admin_brand_urls_crud_and_permissions(
    client: AsyncClient, test_token: str, db_session: AsyncSession
) -> None:
    _, admin_token = await _create_admin(db_session)

    # Non-admin denied
    assert (
        await client.get("/api/v1/kroger/admin/brands", headers=_auth(test_token))
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/kroger/admin/brands",
            json={"brand": "Frys", "display_name": "Fry's"},
            headers=_auth(test_token),
        )
    ).status_code == 403
    assert (
        await client.put(
            "/api/v1/kroger/admin/brands/1",
            json={"display_name": "X"},
            headers=_auth(test_token),
        )
    ).status_code == 403
    assert (
        await client.delete("/api/v1/kroger/admin/brands/1", headers=_auth(test_token))
    ).status_code == 403

    # Create
    resp = await client.post(
        "/api/v1/kroger/admin/brands",
        json={"brand": "frys", "display_name": "Fry's Food"},
        headers=_auth(admin_token),
    )
    assert resp.status_code == 201
    brand_id = resp.json()["id"]
    assert resp.json()["brand"] == "FRYS"

    # Duplicate -> 409
    resp = await client.post(
        "/api/v1/kroger/admin/brands",
        json={"brand": "FRYS", "display_name": "Dup"},
        headers=_auth(admin_token),
    )
    assert resp.status_code == 409

    # List
    resp = await client.get("/api/v1/kroger/admin/brands", headers=_auth(admin_token))
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    # Update & 404
    resp = await client.put(
        f"/api/v1/kroger/admin/brands/{brand_id}",
        json={"display_name": "Fry's Marketplace"},
        headers=_auth(admin_token),
    )
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "Fry's Marketplace"

    assert (
        await client.put(
            "/api/v1/kroger/admin/brands/99999",
            json={"display_name": "Missing"},
            headers=_auth(admin_token),
        )
    ).status_code == 404

    # Delete & 404
    assert (
        await client.delete(f"/api/v1/kroger/admin/brands/{brand_id}", headers=_auth(admin_token))
    ).status_code == 204
    assert (
        await client.delete(f"/api/v1/kroger/admin/brands/{brand_id}", headers=_auth(admin_token))
    ).status_code == 404


@pytest.mark.asyncio
async def test_app_cart_crud_and_fulfillment_rules(
    client: AsyncClient, test_token: str, db_session: AsyncSession
) -> None:
    await _enable_feature(db_session, "kroger_product_search")

    # Empty cart
    resp = await client.get("/api/v1/kroger/app-cart", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json()["total_items"] == 0
    assert resp.json()["estimated_total"] is None

    item1 = {
        "product_id": "p1",
        "upc": "0001",
        "product_name": "Milk",
        "price": 3.50,
        "quantity": 2,
        "fulfillment_type": "PICKUP",
    }
    resp = await client.post("/api/v1/kroger/app-cart/items", json=item1, headers=_auth(test_token))
    assert resp.status_code == 201
    item1_id = resp.json()["id"]

    # Adding same product increments quantity
    resp = await client.post("/api/v1/kroger/app-cart/items", json=item1, headers=_auth(test_token))
    assert resp.status_code == 201
    assert resp.json()["quantity"] == 4

    # Switching fulfillment type rejected when cart has items
    bad_item = dict(item1, product_id="p2", upc="0002", fulfillment_type="DELIVERY")
    resp = await client.post(
        "/api/v1/kroger/app-cart/items", json=bad_item, headers=_auth(test_token)
    )
    assert resp.status_code == 400

    # Changing fulfillment type allowed when it is the only item
    resp = await client.patch(
        f"/api/v1/kroger/app-cart/items/{item1_id}",
        json={"quantity": 2, "fulfillment_type": "DELIVERY"},
        headers=_auth(test_token),
    )
    assert resp.status_code == 200
    assert resp.json()["fulfillment_type"] == "DELIVERY"

    # Add second item; switching fulfillment now rejected
    item2 = dict(item1, product_id="p2", upc="0002", fulfillment_type="DELIVERY")
    resp = await client.post("/api/v1/kroger/app-cart/items", json=item2, headers=_auth(test_token))
    assert resp.status_code == 201
    item2_id = resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/kroger/app-cart/items/{item1_id}",
        json={"fulfillment_type": "PICKUP"},
        headers=_auth(test_token),
    )
    assert resp.status_code == 400

    # Cart summary totals
    resp = await client.get("/api/v1/kroger/app-cart", headers=_auth(test_token))
    assert resp.status_code == 200
    assert resp.json()["total_items"] == 2
    assert resp.json()["total_quantity"] == 4
    assert resp.json()["estimated_total"] == pytest.approx(14.0)

    # Not found update / delete
    assert (
        await client.patch(
            "/api/v1/kroger/app-cart/items/99999",
            json={"quantity": 1},
            headers=_auth(test_token),
        )
    ).status_code == 404
    assert (
        await client.delete("/api/v1/kroger/app-cart/items/99999", headers=_auth(test_token))
    ).status_code == 404

    # Remove single item & clear cart
    assert (
        await client.delete(f"/api/v1/kroger/app-cart/items/{item2_id}", headers=_auth(test_token))
    ).status_code == 204
    assert (
        await client.delete("/api/v1/kroger/app-cart", headers=_auth(test_token))
    ).status_code == 204

    resp = await client.get("/api/v1/kroger/app-cart", headers=_auth(test_token))
    assert resp.json()["total_items"] == 0


@pytest.mark.asyncio
async def test_send_cart_to_kroger_flows(
    client: AsyncClient,
    test_user: User,
    test_token: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _enable_feature(db_session, "kroger_shopping_cart")

    # Must confirm
    resp = await client.post(
        "/api/v1/kroger/app-cart/send-to-kroger",
        json={"confirmed": False},
        headers=_auth(test_token),
    )
    assert resp.status_code == 400

    # Empty cart
    resp = await client.post(
        "/api/v1/kroger/app-cart/send-to-kroger",
        json={"confirmed": True},
        headers=_auth(test_token),
    )
    assert resp.status_code == 400

    # Add 51 items to exercise batching (50 + 1)
    for i in range(51):
        db_session.add(
            KrogerAppCart(
                user_id=test_user.id,
                product_id=f"p{i}",
                upc=f"{i:012d}",
                product_name=f"Item {i}",
                quantity=1,
                fulfillment_type="PICKUP",
            )
        )
    await db_session.commit()

    # Unauthenticated -> 401
    _patch_service(monkeypatch, FakeKrogerService())
    resp = await client.post(
        "/api/v1/kroger/app-cart/send-to-kroger",
        json={"confirmed": True},
        headers=_auth(test_token),
    )
    assert resp.status_code == 401

    # Add OAuth token
    db_session.add(
        KrogerUserAuth(
            user_id=test_user.id,
            access_token="tok",
            expires_at=datetime.utcnow() + timedelta(hours=1),
        )
    )
    await db_session.commit()

    # Partial failure: batch 1 succeeds (50), batch 2 fails (1)
    svc = FakeKrogerService(error=KrogerAPIError("rate limited"), error_on_call=2)
    _patch_service(monkeypatch, svc)
    resp = await client.post(
        "/api/v1/kroger/app-cart/send-to-kroger",
        json={"confirmed": True},
        headers=_auth(test_token),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["items_sent"] == 50
    assert len(body["errors"]) == 1
    assert len(svc.add_cart_calls) == 2

    # All batches succeed
    svc_ok = FakeKrogerService()
    _patch_service(monkeypatch, svc_ok)
    resp = await client.post(
        "/api/v1/kroger/app-cart/send-to-kroger",
        json={"confirmed": True},
        headers=_auth(test_token),
    )
    assert resp.status_code == 200
    assert resp.json()["items_sent"] == 51
    assert resp.json()["errors"] == []
