# Image Proxy and Domain Blocklist

## Overview

When a user picks an image from a search result (or the AI assistant suggests one), the browser can't download
it directly because of CORS, so the backend downloads it through an image proxy and the frontend uploads the
result as the recipe image. Admins can block domains whose images should never be used.

## Image proxy

`GET /api/v1/recipes/image-proxy?image_url=<url>[&validate_only=true]`, in
`backend/app/api/v1/endpoints/recipes.py`; the fetching and checks are in `backend/app/services/image_proxy.py`.

- **Signed-in users only** (`get_current_active_user`); without a token it returns 401.
- **Only public `http`/`https` URLs.** No other schemes and no `user:pass@` in the URL. The host is resolved
  and refused if any address is not globally routable: loopback, private (10/8, 172.16/12, 192.168/16, fc00::/7),
  link-local (incl. the cloud metadata address 169.254.169.254), carrier-grade NAT, multicast, reserved, or an
  IPv4-mapped IPv6 form of those. This keeps the proxy away from the compose network (`db`, `redis`), localhost
  and the LAN.
- **Pinned connections.** The request goes to the IP address that was checked, with the original `Host` header
  and TLS SNI/certificate check on the real hostname, so a second DNS answer can't redirect it.
- **Redirects** are followed by hand, at most 5, and every hop is checked the same way.
- **Only images, at most 10 MB.** The upstream `Content-Type` must be `image/*`; the body is streamed and the
  download stops once it passes 10 MB.
- **Generic errors.** Users see a short message (`400`, or `403` for a blocked domain); upstream error text and
  addresses are only logged.
- `validate_only=true` checks status, content type and declared size without reading the body, and returns
  `{"success": true, "domain": "<domain>"}`.

The frontend calls it through `recipeService.validateImageUrl()` and `recipeService.fetchImageViaProxy()` in
`frontend/src/services/index.js`, so the normal axios client adds the login token.

## Domain blocklist

- Table `blocked_image_domains` (`backend/app/models/blocked_domain.py`): domain (lowercase, `www.` removed),
  optional reason, created time and admin.
- Admins manage it in Admin Dashboard → Settings → "Image Download Block List":
  - `GET /api/v1/admin/blocked-domains`
  - `POST /api/v1/admin/blocked-domains`
  - `DELETE /api/v1/admin/blocked-domains/{domain_id}`
- The image proxy refuses blocked domains with 403 before making any request.
- `/api/v1/ai/search-images` leaves blocked domains out of its results.
- Domains are only blocked by an admin. The proxy used to auto-block any domain that returned an error, which let
  anyone fill the list by pointing it at failing URLs; that was removed.

## Testing

Backend: `backend/tests/test_image_proxy.py` (login required, internal/loopback/metadata URLs and redirects to
them refused, content type and size limits, blocklist, no auto-blocking).

By hand:
1. Sign in, create or edit a recipe, pick an image from the image search: the image is saved.
2. As admin, block the image's domain in Admin Dashboard → Settings, then pick an image from it again: you see
   "This image source is blocked." and can choose another image.
