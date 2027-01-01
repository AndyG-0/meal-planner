import json
import mimetypes
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware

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

# Create uploads directory and mount static files
uploads_dir = Path("uploads")
uploads_dir.mkdir(exist_ok=True)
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
async def serve_uploaded_file(folder: str, filename: str) -> Response:
    """Serve uploaded files with proper CORS headers."""
    file_path = Path("uploads") / folder / filename

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )

    # Read file content
    content = file_path.read_bytes()

    # Determine content type
    content_type, _ = mimetypes.guess_type(str(file_path))
    if not content_type:
        content_type = "application/octet-stream"

    return Response(
        content=content,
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
