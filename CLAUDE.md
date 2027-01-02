# CLAUDE.md

How to work in this repo. How the parts fit together is in [ARCHITECTURE.md](ARCHITECTURE.md); feature docs
are in [docs/](docs/).

## Install, run, test

Backend (Python 3.11, FastAPI), in `backend/`:

```bash
uv venv --python 3.11 && uv pip install -e '.[dev]'
.venv/bin/ruff check app/ tests/
.venv/bin/ruff format --check app/ tests/
.venv/bin/mypy app/ --ignore-missing-imports
.venv/bin/pytest tests/ --timeout=300 --cov=app
.venv/bin/uvicorn app.main:app --reload --port 8180    # SQLite ./meal_planner.db unless DATABASE_URL is set
```

Frontend (Node 24, React + Vite), in `frontend/`:

```bash
npm ci
npm run lint
npm run format:check
npx vitest run --coverage
npm run build
npm run dev          # http://localhost:3080, proxies /api, /uploads to VITE_BACKEND_URL (default :8180)
```

Those are the checks `.github/workflows/ci.yml` runs on every PR (and `edge.yml` before each edge release). The
whole stack with Postgres: `docker compose up` (`docker-compose.yml`, backend on :8180, frontend on :3080).

Preview smoke tests (Playwright 1.63.0), against a running copy with the demo seed loaded:

```bash
cd .preview/e2e && npm ci && BASE_URL=http://localhost:3080 npx playwright test
```

## Layout

- `backend/app/main.py`: the FastAPI app, middleware, `/health` and `/uploads`. The image proxy is
  `GET /api/v1/recipes/image-proxy` (recipes router, SSRF checks in `services/image_proxy.py`).
- `backend/app/api/v1/endpoints/`: one router per area (auth, recipes, calendars, grocery_lists, groups,
  collections, admin, ai, features, kroger). `api/v1/dependencies.py` has the current-user dependencies.
- `backend/app/models/__init__.py`: all SQLAlchemy models. `backend/app/schemas/`: Pydantic request/response models.
- `backend/app/services/`: outside services (OpenAI, Kroger, SendGrid) and calendar pre-population.
- `backend/app/config.py`: settings from the environment, `backend/.env`, or files in `/run/secrets`.
- `backend/app/preview/seed.py`: demo/live data for preview and edge copies.
- `backend/alembic/versions/`: migrations. `backend/data/seed_recipes.json`: the built-in recipes.
- `backend/*.py` outside `app/` and `scripts/`: standalone maintenance scripts, not part of the app or the image
  except `seed_docker.py` and `populate_sample_data.py`:
  - `seed_docker.py`: called at container start to run `import_seed_recipes`.
  - `populate_sample_data.py`: loads sample users, recipes, calendars, and meal plans (used by
    `scripts/populate-data.sh` and `scripts/populate-data-docker.sh`).
  - `create_admin.py`: creates or promotes an admin user (or lists admins with `list`).
  - `seed_kroger_brands.py`: seeds Kroger family brand URLs (see [docs/KROGER_BRAND_URLS.md](docs/KROGER_BRAND_URLS.md)).
  - `seed_recipes.py`: idempotent CLI loader for `backend/data/seed_recipes.json` (supports `--dry-run` and an
    optional path argument; creates/uses the `_seed_recipes` user).
  - `cleanup_and_reload_seeds.py`: deletes all `_seed_recipes`-owned recipes and reloads them via `seed_recipes.py`.
- `scripts/data/` and `scripts/utils/`: unreferenced ad-hoc one-off scripts (kept outside `backend/`).
- `frontend/src/pages/`: one component per route (routes in `App.jsx`); `components/`: shared UI and dialogs;
  `services/`: the axios client (`api.js`) and one service object per API area (`index.js`); `store/`: Zustand
  stores (auth and setup state persist in localStorage).
- `.preview/`: the preview contract (`preview.toml`, `compose.yaml`) and the e2e suite (`e2e/`).
- `.github/workflows/`: `ci.yml` (PR checks), `e2e.yml` (preview smoke tests), `edge.yml` (images and the `edge`
  tag on every push to main), `promote.yml` (test/stable releases via `scripts/release.sh`).

## Conventions

- Python: ruff (line length 100, rules E/F/I/N/W/UP) and `ruff format`; mypy with `disallow_untyped_defs`. Files
  that predate a check are listed in `backend/pyproject.toml` (`[tool.ruff.format] exclude`,
  `[[tool.mypy.overrides]] ignore_errors`): remove a file from the list once it passes, never add new code to it.
- JS: ESLint 9 (`eslint.config.js`, at most one warning) and Prettier: no semicolons, single quotes, es5 trailing
  commas. Old unformatted files are listed in `frontend/.prettierignore`.
- Errors: endpoints raise `HTTPException` with a `detail` string; the frontend shows `err.response.data.detail`.
  A 401 from any call logs the user out and reloads `/login` (`services/api.js`).
- Backend tests: pytest + pytest-asyncio (`asyncio_mode = "auto"`), in-memory SQLite. Use the `conftest.py` fixtures
  (`client`, `db_session`, `test_user`, `test_token`). Outside HTTP calls are mocked: monkeypatch
  `<module>.httpx.AsyncClient` with an `httpx.MockTransport`; never call OpenAI or Kroger for real.
- Frontend tests: Vitest + Testing Library, `*.test.jsx` next to the component; mock `../services`.
- New endpoints go in the matching router under `api/v1/endpoints/`, new tables need an Alembic migration
  (`alembic revision --autogenerate -m "..."`), new settings go in `config.py` and `.env.example`.

## Gotchas

- Tests use `Base.metadata.create_all`, not the migrations: a model change without a migration passes the tests and
  breaks Postgres. Migrations only run against Postgres in Docker (`alembic upgrade head` at container start).
- `SECRET_KEY` has an insecure default in `config.py`; set it (or `/run/secrets/SECRET_KEY`) anywhere real.
- The frontend image runs the Vite dev server, not a static build; `VITE_API_URL` is unset there so the browser
  calls `/api/v1` on the frontend's own origin.
- The first registered user only becomes admin through `/setup` (shown while there are no users).
- Images: both Dockerfiles pin their base image by digest (Dependabot updates them) and run as uid 1000.
- Version numbers in `pyproject.toml`/`package.json` are not bumped by releases any more; releases are git tags
  (see [docs/RELEASE.md](docs/RELEASE.md)).

## Preview and edge copies

claude-queue starts `.preview/compose.yaml` for every PR (`.preview/preview.toml`), runs
`python -m app.preview.seed` in the backend and then the e2e suite. Demo login: `demo` / `mealplanner-demo`
(fake data only). `SECRET_KEY` and the database password are generated per preview and arrive as files in
`/run/secrets`. A UI or seed change updates `.preview/e2e/` in the same PR; the suite runs on persistent data, so
tests read seeded fixtures or create uniquely named data and never count rows.
