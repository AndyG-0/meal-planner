"""Regression tests for path traversal protection on /uploads/{folder}/{filename}."""

from pathlib import Path

import pytest
from fastapi import HTTPException
from httpx import AsyncClient

from app.config import settings
from app.main import serve_uploaded_file

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"recipe-image"
SECRET_BYTES = b"SECRET_KEY=do-not-leak"
OTHER_BYTES = b"other-folder-private"


@pytest.fixture
def upload_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create an isolated working directory and UPLOAD_DIR layout."""
    monkeypatch.chdir(tmp_path)
    uploads_dir = tmp_path / "uploads"
    recipes_dir = uploads_dir / "recipes"
    other_dir = uploads_dir / "other"
    recipes_dir.mkdir(parents=True)
    other_dir.mkdir(parents=True)
    (recipes_dir / "subdir").mkdir()

    secret_file = tmp_path / "secret.txt"
    secret_file.write_bytes(SECRET_BYTES)

    other_file = other_dir / "private.txt"
    other_file.write_bytes(OTHER_BYTES)

    (recipes_dir / "photo.png").write_bytes(PNG_BYTES)
    (recipes_dir / "unknown_ext").write_bytes(b"raw-bytes")
    (recipes_dir / "double..dot.png").write_bytes(PNG_BYTES)
    (recipes_dir / "escape.png").symlink_to(secret_file)
    (recipes_dir / "cross_folder.png").symlink_to(other_file)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(uploads_dir))
    return tmp_path


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "/uploads/%2e%2e/secret.txt",
        "/uploads/%2E%2E/secret.txt",
        "/uploads/other/private.txt",
        "/uploads/recipes/..%2f..%2fsecret.txt",
        "/uploads/recipes/%2e%2e%2fsecret.txt",
        "/uploads/recipes/..%5csecret.txt",
        "/uploads/recipes/sub%2fphoto.png",
        "/uploads/recipes/double..dot.png",
        "/uploads/recipes/%2e",
        "/uploads/recipes/escape.png",
        "/uploads/recipes/cross_folder.png",
        "/uploads/recipes/subdir",
        "/uploads/recipes/missing.png",
    ],
)
async def test_uploads_rejects_traversal_and_disallowed_paths(
    client: AsyncClient, upload_env: Path, path: str
) -> None:
    response = await client.get(path)
    assert response.status_code == 404
    assert SECRET_BYTES not in response.content
    assert OTHER_BYTES not in response.content


@pytest.mark.asyncio
async def test_uploads_rejects_symlinked_recipes_folder(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (outside_dir / "secret.txt").write_bytes(SECRET_BYTES)

    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir()
    (uploads_dir / "recipes").symlink_to(outside_dir)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(uploads_dir))

    response = await client.get("/uploads/recipes/secret.txt")
    assert response.status_code == 404
    assert SECRET_BYTES not in response.content


@pytest.mark.asyncio
async def test_uploads_serves_valid_recipe_image(client: AsyncClient, upload_env: Path) -> None:
    response = await client.get("/uploads/recipes/photo.png")
    assert response.status_code == 200
    assert response.content == PNG_BYTES
    assert response.headers["content-type"] == "image/png"
    assert response.headers["access-control-allow-origin"] == "*"
    assert response.headers["cache-control"] == "public, max-age=86400"


@pytest.mark.asyncio
async def test_uploads_defaults_content_type_for_unknown_extension(
    client: AsyncClient, upload_env: Path
) -> None:
    response = await client.get("/uploads/recipes/unknown_ext")
    assert response.status_code == 200
    assert response.content == b"raw-bytes"
    assert response.headers["content-type"] == "application/octet-stream"


@pytest.mark.asyncio
async def test_uploads_uses_configured_upload_dir(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cwd_dir = tmp_path / "cwd"
    cwd_dir.mkdir()
    monkeypatch.chdir(cwd_dir)

    custom_uploads = tmp_path / "custom_uploads"
    recipes_dir = custom_uploads / "recipes"
    recipes_dir.mkdir(parents=True)
    (recipes_dir / "custom.png").write_bytes(PNG_BYTES)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(custom_uploads))

    response = await client.get("/uploads/recipes/custom.png")
    assert response.status_code == 200
    assert response.content == PNG_BYTES


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("folder", "filename"),
    [
        ("..", "secret.txt"),
        ("other", "private.txt"),
        ("recipes", ""),
        ("recipes", "."),
        ("recipes", ".."),
        ("recipes", "a/b.png"),
        ("recipes", "a\\b.png"),
        ("recipes", "photo.png\x00.jpg"),
        ("recipes", "a..b.png"),
    ],
)
async def test_serve_uploaded_file_direct_validation(
    upload_env: Path, folder: str, filename: str
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        await serve_uploaded_file(folder, filename)
    assert exc_info.value.status_code == 404
