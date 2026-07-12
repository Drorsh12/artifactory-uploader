# Artifactory Uploader

This job polls `dev-upload-local`, validates each new npm package artifact, and promotes only
successful ones to `dev-prod-local`.

Validation flow:
- download `.tgz`
- read `package/package.json`
- if Linux-compatible (`os` missing or includes `linux`) -> run `npm install`
- otherwise -> run `npm pack` (skip install on Linux runner)
- upload to target repo only on validation success
- mark source artifact with `promoted=true` (configurable) for idempotency

## Environment variables

- `ARTIFACTORY_BASE_URL` (required)
- `ARTIFACTORY_TOKEN` (required)
- `SOURCE_REPO` (optional, default `dev-upload-local`)
- `TARGET_REPO` (optional, default `dev-prod-local`)
- `REQUEST_TIMEOUT_SECONDS` (optional, default `30`)
- `LOG_LEVEL` (optional, default `INFO`)
- `VERIFY_TLS` (optional, default `true`)
- `PROMOTION_PROPERTY_KEY` (optional, default `promoted`)
- `PROMOTION_PROPERTY_VALUE` (optional, default `true`)
- `AQL_BATCH_LIMIT` (optional, default `100`)

## Run

```bash
python artifactory_script.py
```