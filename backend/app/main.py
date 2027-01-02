import json
import mimetypes
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api.v1.endpoints import (
    admin,
    ai,
    auth,
    calendars,
    collections,
    features,
    grocery_lists,
    groups,
    kroger,
    recipes,
)
from app.config import get_app_version, settings
from app.logging_config import setup_logging
from app.middleware.rate_limit import RateLimitMiddleware

# Get version dynamically
app_version = get_app_version()

# Set up logging
logger = setup_logging(debug=settings.DEBUG)

logger.info(f"Starting {settings.APP_NAME} v{app_version}")

# Create FastAPI app
app = FastAPI(
    title=settings.APP_NAME,
    version=app_version,
    description="API for meal planning and recipe management",
    docs_url="/docs",
    redoc_url="/redoc",
)

# Configure CORS
try:
    allow_origins = json.loads(settings.BACKEND_CORS_ORIGINS)
except (json.JSONDecodeError, TypeError):
    allow_origins = [origin.strip() for origin in settings.BACKEND_CORS_ORIGINS.split(",")]

logger.debug(f"BACKEND_CORS_ORIGINS raw value: {repr(settings.BACKEND_CORS_ORIGINS)}")
logger.info(f"Parsed CORS allow_origins: {allow_origins}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add rate limiting (increased for normal browsing usage)
app.add_middleware(
    RateLimitMiddleware,
    requests_per_minute=300,  # Increased from 100 - allows for intensive browsing/filtering
    requests_per_hour=10000,  # Increased from 2000 - allows for extended usage sessions
)

ALLOWED_UPLOAD_FOLDERS = frozenset({"recipes"})

# Create uploads directory
uploads_dir = Path(settings.UPLOAD_DIR)
uploads_dir.mkdir(parents=True, exist_ok=True)
# Note: Using custom endpoint for uploads instead of StaticFiles to ensure CORS headers
# app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

# Include routers
app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(recipes.router, prefix=settings.API_V1_PREFIX)
app.include_router(calendars.router, prefix=settings.API_V1_PREFIX)
app.include_router(grocery_lists.router, prefix=settings.API_V1_PREFIX)
app.include_router(groups.router, prefix=settings.API_V1_PREFIX)
app.include_router(admin.router, prefix=settings.API_V1_PREFIX)
app.include_router(ai.router, prefix=settings.API_V1_PREFIX)
app.include_router(features.router, prefix=settings.API_V1_PREFIX)
app.include_router(collections.router, prefix=settings.API_V1_PREFIX)
app.include_router(kroger.router, prefix=settings.API_V1_PREFIX)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "healthy"}


@app.get("/uploads/{folder}/{filename}")
async def serve_uploaded_file(folder: str, filename: str) -> FileResponse:
    """Serve uploaded files with proper CORS headers."""
    if (
        folder not in ALLOWED_UPLOAD_FOLDERS
        or not filename
        or ".." in filename
        or "/" in filename
        or "\\" in filename
        or "\x00" in filename
        or Path(filename).name != filename
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )

    upload_root = Path(settings.UPLOAD_DIR).resolve()
    folder_dir = (upload_root / folder).resolve()
    file_path = (folder_dir / filename).resolve()

    if (
        not folder_dir.is_relative_to(upload_root)
        or not file_path.is_relative_to(folder_dir)
        or not file_path.is_relative_to(upload_root)
        or not file_path.is_file()
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )

    # Determine content type
    content_type, _ = mimetypes.guess_type(str(file_path))
    if not content_type:
        content_type = "application/octet-stream"

    return FileResponse(
        path=file_path,
        media_type=content_type,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "public, max-age=86400",
        },
    )


@app.get("/")
async def root() -> dict[str, str]:
    """Root endpoint."""
    return {
        "message": "Meal Planner API",
        "version": app_version,
        "docs": "/docs",
    }
