# Revenue variance workbench

Compare monthly actuals with the Annual Operating Plan. Open a material variance to view its financial source rows, investigate it against the supplied emails and contracts, and approve, reject, or close the explanation as unresolved.

## Run with Docker and MySQL

Docker Desktop and Docker Compose must be available. Run commands from the workspace root.

For a fresh checkout, create database credentials once. Keep this file when reusing the MySQL volume.

```sh
if [ ! -e .mysql.env ]; then
  (
    umask 077
    mysql_root_secret=$(openssl rand -hex 24) &&
    mysql_app_secret=$(openssl rand -hex 24) &&
    printf 'MYSQL_ROOT_PASSWORD=%s\nMYSQL_PASSWORD=%s\n' "$mysql_root_secret" "$mysql_app_secret" > .mysql.env
  )
fi
docker compose up -d --build --wait
docker compose exec worker python -m app.fixtures /fixtures
```

Open [the workbench](http://127.0.0.1:4173). MySQL is bound to `127.0.0.1:3307` by default. The API runs migrations before starting. The worker and API share a private volume for originals. The fixture loader uses USD as the demo reporting currency and includes all entities unless you provide one or more `--entity` arguments when setting up the scope.

For the interactive approval demo, use the April 2026 and Metro Agro filters, then open the material shortfall of 73,229.04. Start an investigation, open any cited sources, and review the draft. To demonstrate workbook uploads from an empty database, start with the fixture loader omitted and upload the AOP and April actuals from `docs/Synthetic Data`. The loader can also be run with `--month Apr` to limit which actuals it activates.

Set `OPENAI_API_KEY` in the root `.env` for live investigations. The worker defaults to `gpt-6-sol` and accepts `OPEN_AI_KEY` as a fallback. The React build uses no API key. Finance reconciliation works independently of provider access.

## Run locally with SQLite

Use a Python virtual environment and Node.js 22 or later. SQLite is a development fallback using the same application and fixtures.

```sh
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt pytest
(cd backend && ../.venv/bin/python -m app.fixtures '../docs/Synthetic Data')
(cd frontend && npm ci)
```

Run the API, worker, and frontend in three terminals.

```sh
(cd backend && ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000)
(cd backend && ../.venv/bin/python -m app.worker)
(cd frontend && npm run dev -- --host 127.0.0.1)
```

Open [the local workbench](http://127.0.0.1:5173). Local database and source files live under `.local/`.

## Verify and operate

```sh
(cd backend && ../.venv/bin/python -m pytest -q)
(cd frontend && npm run build)
docker compose config --quiet
docker compose ps
```

The tests exercise workbook totals, evidence cutoff and customer matching, citation validation, lease fencing, and draft approval surviving a reload and replacement. The approval test uses a deterministic model adapter. CI also migrates MySQL, loads the supplied fixtures, and runs a Chromium upload-to-variance smoke test. To verify live model access with a synthetic excerpt, run `(cd backend && ../.venv/bin/python -m app.smoke_openai)`.

API probes are `/health/live` and `/health/ready`. The worker reports a database-backed heartbeat through its Compose health check. Use the Compose service status and worker logs during local operation. Queue state and attempt count are available by job ID. Review history is available on each variance revision. Back up the database and private file volume together, with publication paused or under an equivalent consistent snapshot policy. Restore into a separate environment and verify the fixture totals and an approved citation before serving traffic.

The bundled identity and single dataset scope are for local demonstrations. Shared deployment needs organization SSO and separate roles, managed secrets, a private storage and backup policy, and Finance approval for currency, entity, materiality, cutoff, and provider data policies. The demo uses supplied evidence with the news provider disabled.
