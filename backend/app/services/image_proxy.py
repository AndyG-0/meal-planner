"""Fetch remote images for the recipe image proxy without opening an SSRF hole.

Every hop (the first URL and each redirect) is checked before it is requested:
- only ``http``/``https``, no credentials in the URL;
- the host must resolve only to public (globally routable, non-multicast) addresses;
- the request goes to the address that was checked (the connection is pinned to it,
  with the original ``Host`` header and TLS SNI), so a second DNS answer can't point
  it somewhere else.

The response must be ``image/*`` and at most ``MAX_IMAGE_BYTES``; the body is streamed
and the download stops as soon as it goes over the cap.
"""

import asyncio
import ipaddress
import logging
import socket
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_REDIRECTS = 5
TIMEOUT_SECONDS = 10.0

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    ),
    "Accept": "image/*",
}

# Messages shown to users; they never include upstream error text.
MSG_NOT_ALLOWED = "This image URL is not allowed."
MSG_UNREACHABLE = "Unable to download an image from that URL."
MSG_NOT_IMAGE = "URL does not point to an image."
MSG_TOO_LARGE = "The image is too large (limit 10 MB)."


class ImageProxyError(Exception):
    """A user-safe error from the image proxy."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class FetchedImage:
    content: bytes
    content_type: str


async def resolve_host(host: str, port: int) -> list[str]:
    """Return the IP addresses ``host`` resolves to."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def is_public_address(address: str) -> bool:
    """True if ``address`` is globally routable and not multicast."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def blocklist_domain(url: str) -> str:
    """The domain as the admin blocklist stores it (lowercase, ``www.`` removed)."""
    try:
        host = httpx.URL(url).host
    except httpx.InvalidURL:
        return ""
    return host.lower().replace("www.", "")


async def _pin(url: httpx.URL) -> tuple[httpx.URL, dict[str, str], dict[str, str]]:
    """Check one hop and return the URL pinned to a checked IP, plus headers/extensions."""
    if url.scheme not in ("http", "https") or not url.host or url.userinfo:
        raise ImageProxyError(MSG_NOT_ALLOWED)

    host = url.raw_host.decode("ascii")  # IDNA (punycode) form, for DNS, Host and SNI
    port = url.port or (443 if url.scheme == "https" else 80)
    try:
        addresses = await resolve_host(host, port)
    except (OSError, UnicodeError):
        raise ImageProxyError(MSG_UNREACHABLE) from None

    if not addresses or not all(is_public_address(a) for a in addresses):
        logger.warning("Image proxy refused non-public host %s", host)
        raise ImageProxyError(MSG_NOT_ALLOWED)

    host_header = f"[{host}]" if ":" in host else host
    if url.port is not None:
        host_header = f"{host_header}:{url.port}"
    extensions: dict[str, str] = {}
    if url.scheme == "https":
        extensions["sni_hostname"] = host
    return url.copy_with(host=addresses[0]), {"Host": host_header}, extensions


async def fetch_image(image_url: str, *, read_body: bool = True) -> FetchedImage:
    """Download an image from a public URL, following up to ``MAX_REDIRECTS`` checked redirects.

    With ``read_body=False`` only the status, content type and declared size are checked.
    Raises ``ImageProxyError`` with a user-safe message on any failure.
    """
    try:
        current = httpx.URL(image_url)
    except (httpx.InvalidURL, TypeError):
        raise ImageProxyError(MSG_NOT_ALLOWED) from None

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
            for _ in range(MAX_REDIRECTS + 1):
                target, host_headers, extensions = await _pin(current)
                request = client.build_request(
                    "GET",
                    target,
                    headers={**REQUEST_HEADERS, **host_headers},
                    extensions=extensions,
                )
                response = await client.send(request, stream=True)
                try:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise ImageProxyError(MSG_UNREACHABLE)
                        current = current.join(location)
                        continue
                    return await _read_image(response, read_body)
                finally:
                    await response.aclose()
    except httpx.HTTPError as e:
        logger.warning("Image proxy request failed: %s", type(e).__name__)
        raise ImageProxyError(MSG_UNREACHABLE) from None
    except httpx.InvalidURL:
        raise ImageProxyError(MSG_NOT_ALLOWED) from None
    raise ImageProxyError(MSG_UNREACHABLE)


async def _read_image(response: httpx.Response, read_body: bool) -> FetchedImage:
    if response.status_code >= 400:
        logger.info("Image proxy upstream returned HTTP %s", response.status_code)
        raise ImageProxyError(MSG_UNREACHABLE)

    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if not content_type.startswith("image/"):
        raise ImageProxyError(MSG_NOT_IMAGE)

    declared = response.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
        raise ImageProxyError(MSG_TOO_LARGE)

    if not read_body:
        return FetchedImage(content=b"", content_type=content_type)

    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > MAX_IMAGE_BYTES:
            raise ImageProxyError(MSG_TOO_LARGE)
        chunks.append(chunk)
    return FetchedImage(content=b"".join(chunks), content_type=content_type)
