# Releases

Releases go through three channels. The Docker images are the released artifact, on GitHub Container Registry:
`ghcr.io/andyg-0/mealplanner-backend` and `ghcr.io/andyg-0/mealplanner-frontend`.

| Channel | Made by | Git tag | Image tags |
|---|---|---|---|
| edge | every push to `main` (`.github/workflows/edge.yml`) | `edge` | `:edge`, `:sha-<12 hex>` |
| test | the Promote workflow, channel `test` | `test`, `vX.Y.Z-rc.N` | `:test`, `:vX.Y.Z-rc.N` |
| stable | the Promote workflow, channel `stable` | `stable`, `vX.Y.Z` | `:stable`, `:vX.Y.Z`, `:latest` |

Image version tags keep the `v` prefix, the same as the git tags and the images of the earlier tag-push releases
(`:v1.1.0`), so tools can tell version tags from the others.

Edge runs the unit tests, builds both images for `linux/amd64` and pushes them, then moves the `edge` tag.
Promotion never rebuilds: `test` takes the commit tagged `edge`, `stable` takes the one tagged `test`, and each
image's `:sha-` build is retagged (`docker buildx imagetools create`), so what is released is exactly what ran on
edge.

## Promoting

- Actions tab → **Promote** → **Run workflow**, pick `test` or `stable`; or
- `gh workflow run promote.yml -f channel=test` (then `-f channel=stable`) from a terminal.

Both run `scripts/release.sh`, which also works locally (with your own `gh` login and `docker login ghcr.io`):
`scripts/release.sh test --dry-run` shows what it would do.

## Versions and release notes

The version comes from the last `vX.Y.Z` tag and the labels of the PRs merged since: `breaking` is a major bump,
`feature` or `enhancement` a minor bump, anything else a patch. `-f version=1.4.0` (or `--version 1.4.0`)
overrides it. Stable keeps the version of the release candidate it promotes.

GitHub writes the release notes from the merged PRs, sorted into sections by label (`.github/release.yml`), so
label every PR: `breaking`, `feature`, `bug`, `dependencies`, `maintenance`, ... (`skip-changelog` leaves one out).

The version in `backend/pyproject.toml` and `frontend/package.json` is not changed by a release.

## Pulling the images

```bash
echo "$GITHUB_TOKEN" | docker login ghcr.io -u <USERNAME> --password-stdin   # only if the packages are private
docker pull ghcr.io/andyg-0/mealplanner-backend:stable
```
