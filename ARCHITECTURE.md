# Architecture

Meal Planner is a two-part web app: a FastAPI backend with a SQL database and a React single-page app (a PWA)
served by Vite. This describes the code as it is; how to work in it is in [CLAUDE.md](CLAUDE.md).

## Components

```
browser (React SPA, PWA service worker)
   |  same origin: /api/v1/*, /uploads/*
   v
frontend container: Vite dev server :3080 ---- proxy ----> backend container: uvicorn/FastAPI :8000 (:8180 locally)
                                                              |            |
                                                              v            v
                                                      Postgres (SQLite   uploads/ on disk
                                                      in dev and tests)
                                                              |
                                      outside services, all optional: OpenAI, Kroger API, SendGrid,
                                      any image URL (image proxy), web pages the AI assistant reads
```

- **Frontend** (`frontend/src`). Routes in `App.jsx`, one page component per route. Pages call the service
  objects in `services/index.js`, which use one axios client (`services/api.js`) with base URL `/api/v1` (or
  `VITE_API_URL`). The client adds the JWT from the auth store and, on any 401, logs out and reloads `/login`.
  Zustand stores (`store/`) hold auth (persisted in localStorage), setup state, recipes and calendars. On start
  the app asks `/auth/setup-required` and sends a fresh install to `/setup` to create the first admin.
- **Backend** (`backend/app`). `main.py` builds the app: CORS, an in-memory per-process rate limiter
  (`middleware/rate_limit.py`), the `api/v1` routers, `/health` and `/uploads/{folder}/{file}`. The image proxy
  (`GET /api/v1/recipes/image-proxy`, signed-in users, public image URLs only) is in the recipes router and
  `services/image_proxy.py`; see [docs/IMAGE_BLOCKLIST_FEATURE.md](docs/IMAGE_BLOCKLIST_FEATURE.md).
  Each router in `api/v1/endpoints/` gets an `AsyncSession` from `database.get_db` and runs its SQLAlchemy
  queries itself; there is no repository layer. `services/` wraps outside APIs (OpenAI, Kroger, email) and the
  calendar pre-population logic.
- **Database.** All models are in `models/__init__.py` (users, recipes and ingredients, tags, ratings, favorites,
  calendars and meals, groups, grocery lists, collections, pantry, Kroger data) plus `models/blocked_domain.py`.
  Alembic (`alembic/versions/`) owns the schema in Postgres; the container runs `alembic upgrade head` on start.
- **Preview/edge** (`.preview/`). The same images with Postgres, the demo seed (`app/preview/seed.py`) and a
  Playwright suite; see `.preview/preview.toml`.

## Where state lives

- Postgres: all user data, and also run-time configuration that admins change in the app: OpenAI settings
  (`openai_settings`, row 1), Kroger settings, email settings, session TTL, feature toggles, blocked image domains.
- Environment / `backend/.env` / `/run/secrets/<NAME>` (`config.py`): database URL and password, `SECRET_KEY`,
  CORS origins, public URLs, defaults for the outside-service keys.
- Local disk: uploaded recipe images in `uploads/` (a volume in Docker), logs in `logs/app.log`.
- Browser localStorage: the JWT pair, the setup-complete flag, the tutorial flag.
- Redis and Celery are configured (`config.py`, `docker-compose.yml`) but no code uses them yet.

## Auth and permissions

JWT bearer tokens (python-jose, HS256 with `SECRET_KEY`); passwords hashed with bcrypt (`utils/auth.py`).
`api/v1/dependencies.py` resolves the current user; admin-only routes check `is_admin`. Content has a
`visibility` of private, group or public; access is checked inside each endpoint (for example
`calendars.check_calendar_access` and the recipe get/update handlers), not in a shared layer.
See [docs/PERMISSIONS.md](docs/PERMISSIONS.md).

## Boundaries

- The browser only talks to its own origin; the backend is reached through the frontend's proxy. Keep new
  backend routes under `/api/v1` (or add the prefix to the proxy in `vite.config.js`).
- Pages call `services/`, never axios directly, so the token and 401 handling stay in one place.
- Calls to outside services go through `services/` (or the image proxy) and must be optional: the app works with
  no OpenAI, Kroger or SendGrid key, and tests mock every outside call.
- Settings come from the environment at run time, never from build arguments, so the released images run as
  they are on preview, edge, test and stable.
- Schema changes go through an Alembic migration.

## Releases

Every push to `main` builds `ghcr.io/andyg-0/mealplanner-backend` and `-frontend` (`:edge`, `:sha-<12>`) and
moves the `edge` git tag (`.github/workflows/edge.yml`). `promote.yml` retags those images for `test` and
`stable` without rebuilding. See [docs/RELEASE.md](docs/RELEASE.md).

## Known issues

- Endpoints mix HTTP handling, queries and permission checks (`recipes.py` and `admin.py` are well over 1000
  lines); `services/permissions.py:PermissionService` is an unused synchronous version of those checks.
- 20 modules are excluded from mypy and many files from `ruff format` (the baselines in `backend/pyproject.toml`).
- The frontend image runs the Vite dev server rather than serving a static build.
- `import_seed_recipes` (`POST /recipes/seed/import`, also run by `seed_docker.py` at container start) looks for
  `app/data/seed_recipes.json` instead of `backend/data/`, so it never imports anything.
- On a wrong password the 401 handler reloads `/login`, so the login error message is never shown.
- The rate limiter keeps its counters in process memory, so they reset on restart and are per worker.
- Version numbers in `pyproject.toml`/`package.json` (shown by the API) stay at 1.1.0; releases are git tags.
