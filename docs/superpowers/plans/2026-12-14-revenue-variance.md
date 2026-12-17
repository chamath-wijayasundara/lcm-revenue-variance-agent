# Revenue Variance Analysis Implementation Plan

> **For agentic workers** Use superpowers:executing-plans to implement this plan task by task. Check off steps as they pass.

**Goal**  
Deliver an analyst workbench that reconciles monthly actuals against a versioned AOP and lets Finance investigate, cite, and review material variances.

**Architecture**  
React reads a typed FastAPI contract. A Python worker uses durable MySQL jobs to parse files, build immutable financial snapshots, index evidence, and generate drafts. MySQL stores lineage and review history. Private file storage retains original inputs.

**Tech stack**  
React, TypeScript, FastAPI, Pydantic, SQLAlchemy, Alembic, Python Decimal, openpyxl, Python email, pypdf, MySQL 8.4/InnoDB, Docker Compose, OpenAI Responses API, pytest and Playwright.

**Spec**  
[Revenue Variance Analysis Design Proposal](../../Revenue%20Variance%20Analysis%20-%20Design%20Proposal.md)

## Global constraints

- Use customer Golden ID, fiscal month and declared currency as the reconciliation grain. Use `DECIMAL(24,8)` for money, serialize amounts as strings, and round after aggregation.
- Use `/api/v1`, stable IDs and structured issue codes. Authorize each object by dataset scope before returning data or serving files. Use a seeded local identity, with uploader, reviewer and administrator permissions checked separately. Shared environments use organization SSO.
- Demo inputs are the supplied fixtures. The disabled news adapter displays “No market news supplied”. Enable live research only after Finance approves external sources.
- Use server-only configuration. The workspace declares `OPENAI_API_KEY` in `.env`. Accept `OPEN_AI_KEY` as a fallback for deployments using that spelling. Give the worker the key explicitly and keep it out of frontend builds, MySQL, logs and fixtures.
- Finance sign-off for production covers reporting currency and entity scope, FYPeriod precedence, complete-feed absence handling, thresholds, rounding, review cutoffs and policy for sending customer excerpts to OpenAI. Configure these separately from fixture defaults.

## Local MySQL setup

The workspace includes `compose.yaml`, a persistent `mysql_data` volume, and generated credentials in the ignored `.mysql.env` file. Host applications connect on `127.0.0.1:3307` by default. Compose services connect on `mysql:3306`. The development user is `revenue_app` and the database is `revenue_variance`. Set `MYSQL_PORT` if the host port is occupied.

For a fresh checkout, create the local credential file once:

```sh
if ! test -e .mysql.env; then
  (umask 077
   mysql_root_secret=$(openssl rand -hex 24) &&
   mysql_app_secret=$(openssl rand -hex 24) &&
   printf 'MYSQL_ROOT_PASSWORD=%s\nMYSQL_PASSWORD=%s\n' "$mysql_root_secret" "$mysql_app_secret" > .mysql.env)
fi
docker compose config --quiet
docker compose up -d --wait mysql
docker compose ps mysql
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql --protocol=TCP -h 127.0.0.1 -u "$MYSQL_USER" -D "$MYSQL_DATABASE" -e "SELECT VERSION(), DATABASE();"'
```

The official image uses these credentials to initialize an empty data volume. Keep the local file with its volume. [Official MySQL image](https://hub.docker.com/_/mysql)

## File layout

| Path | Responsibility |
|---|---|
| `compose.yaml`, `.env.example`, `README.md` | Local services, placeholder configuration and run commands |
| `backend/app/main.py`, `backend/app/config.py`, `backend/app/auth.py` | API entry point, typed settings, scoped identities |
| `backend/app/db.py`, `backend/alembic/versions/` | Sessions and versioned InnoDB migrations |
| `backend/app/storage.py`, `backend/app/jobs.py`, `backend/app/worker.py` | Private storage, durable queue and worker entry point |
| `backend/app/uploads.py`, `backend/app/workbooks.py`, `backend/app/reconciliation.py` | Validation, activation and financial calculations |
| `backend/app/evidence.py`, `backend/app/investigations.py`, `backend/app/reviews.py` | Evidence, model adapter and review decisions |
| `frontend/src/api/generated.ts`, `frontend/src/features/` | Generated API client and analyst screens |
| `backend/tests/`, `frontend/e2e/` | Unit, MySQL integration and browser acceptance tests |

## Review focus

- A worker whose lease expired can never publish a snapshot or explanation after another worker took the job. Task 1.
- Text IDs with leading zeros remain distinct, and duplicate actual rows remain visible. Task 2.
- A failed replacement leaves the active snapshot and its approval intact. Task 3.
- A customer name established in a reply links relevant thread context without adding shared-mailbox matches. Task 5.
- A review racing with activation cannot publish an approval for a superseded variance. Task 7.

## Milestone 1 · Reconciliation

### Task 1 · Bootstrap infrastructure and the job lifecycle

- [ ] Add `backend/pyproject.toml`, backend/frontend Dockerfiles, Alembic configuration, `.env.example` and README commands. Extend Compose with `api`, `worker` and `frontend`. Keep the private file volume shared by API and worker. Serve liveness and readiness endpoints and record worker heartbeat.
- [ ] Migrate `job` with an indexed claim predicate on state and scheduled time, attempt count, lease expiry, fencing token and unique run key. Define `enqueue(session, kind, run_key, payload) -> Job` and `claim(session, now) -> JobLease | None`. Create the initiating record and job in the same transaction. Claim with `FOR UPDATE SKIP LOCKED`. Bound retries and make publication conditional on the current fencing token in the same transaction as its result.
- [ ] Implement `PrivateStorage.put(stream) -> StoredFile` and `open_verified(key, sha256) -> BinaryIO`. Enforce scope before opening and verify the recorded hash. Apply limits to uploaded bytes and compressed expansion. Log IDs and issue codes without source text or credentials.
- [ ] Run `cd backend && pytest tests/test_jobs.py tests/test_storage.py` against MySQL. Assert distinct claims, rollback of transactionally queued work, expiry recovery, stale-token write rejection, idempotent publication, unauthorized lookup denial and hash mismatch detection.

### Task 2 · Build upload and preview

- [ ] Migrate `customer`, `customer_alias`, `upload_batch`, `import_issue`, `baseline_version`, `plan_fact`, `actual_revision`, `actual_line` and `actual_monthly`. Uniquely identify uploads by scope, dataset kind and hash. Store parser version, source locators, amounts and original dimensions. Use unique plan keys and sheet/row identity for actual lines.
- [ ] Implement `parse_aop(path, scope) -> PlanPreview` and `parse_actuals(path, scope) -> ActualPreview`. AOP reads `Sheet1` row 6 headers and unpivots Jan–Dec detail, keeping cell references. Actuals reads `Export` only and skips empty rows. Keep textual IDs, fractional cents, signed amounts, source revenue dates and unknown revenue types. Validate fiscal fields and flag the February date mismatch, unknown IDs, apparent duplicates and cross-month repeats. Preserve repeated actuals. Reject malformed rows and duplicate plan keys. Read workbook values without executing formulas or macros.
- [ ] Implement multipart `POST /uploads` and `GET /uploads/{id}` plus `GET /uploads/{id}/issues`. Require a declared currency and scope. Return a job ID and expose counts, control totals, issue severity, acknowledgement requirements and source locators.
- [ ] Run `cd backend && pytest tests/test_workbooks.py tests/test_uploads.py`. Assert 180 plan values, FY plan 20,770,096.51 and 51 lines per supplied actual workbook. Verify February reports `202602` and requires acknowledgment, Feb–Apr repeat warnings retain each period, text IDs keep leading zeros, actual duplicate rows survive, and an identical scoped upload reuses the existing preview.

### Task 3 · Publish versioned financial snapshots

- [ ] Migrate `report_snapshot` and `variance` with immutable input manifests, rule versions and indexes on month/direction/materiality and customer/month. Serialize publication with a scope row lock. Validate expected active version and warning acknowledgments under the lock. Build against pinned revisions, then compare and swap the active snapshot pointer under lock after the build succeeds. Failed or stale activations leave the previous snapshot readable.
- [ ] Implement `calculate_variance(plan, actual, coverage, rules) -> VarianceResult`. Sum approved entities using Decimal. Use the union of customer keys. Return separate statuses for missing plan, missing customer actual, unloaded month and explicit zero. Compute gap as actual less plan. Compute percentage only when plan is positive. Use the demo materiality policy of absolute gap at least 10,000, or absolute gap at least 1,000 and absolute percentage at least 10. Apply the same denominator rule to aggregate totals and preserve all source links.
- [ ] Wire `POST /uploads/{id}/activate`, `GET /variances` and `GET /variances/{id}`. Pin list cursors to a snapshot with a stable absolute-gap and ID ordering. Support month, customer, direction, materiality and review-state filters. Return plan cells, actual rows and product totals in detail. Activation returns 202 or 409 for a stale version.
- [ ] Run `cd backend && pytest tests/test_reconciliation.py tests/test_activation.py`. Assert the following rounded totals, 75 comparable rows after February acknowledgement and 105 planned rows awaiting actuals. Exercise null percentage for zero/negative baselines, missing-versus-zero states, rollback on build failure, and replacement invalidation without deleting history.

| Fiscal month | Plan | Actual | Variance |
|---|---:|---:|---:|
| 2026-01 | 2,207,440.93 | 1,787,630.75 | -419,810.18 |
| 2026-02 | 1,573,124.42 | 1,069,263.15 | -503,861.27 |
| 2026-03 | 1,945,991.38 | 1,069,263.15 | -876,728.23 |
| 2026-04 | 1,743,975.90 | 1,069,263.15 | -674,712.75 |
| 2026-05 | 1,962,346.13 | 1,106,615.45 | -855,730.68 |

### Task 4 · Ship the financial workbench

- [ ] Generate the TypeScript API client from FastAPI's OpenAPI schema. Create `frontend/src/features/imports/` for upload, preview and acknowledged activation, and `frontend/src/features/variances/` for filtering, pagination, financial detail and lineage. Format decimal strings without binary floating-point arithmetic.
- [ ] Add `backend/scripts/load_fixtures.py` with an idempotent financial load through the same service layer as interactive uploads. Treat the February acknowledgement as explicit fixture configuration. Document the setup and test commands.
- [ ] Run `cd frontend && npx playwright test e2e/reconciliation.spec.ts`. Upload AOP and April, activate both, filter to Metro Agro and verify the 73,229.04 shortfall and source cells. Confirm pending months render a coverage status.

## Milestone 2 · Evidence, analysis and review

### Task 5 · Index and retrieve supplied evidence

- [ ] Migrate `source_document`, `document_customer` and `evidence_chunk`. Implement `index_sources(root, scope) -> IndexSummary`. Ingest index JSON and EML using Message-ID and conversation ID. Extract new text without quoted duplicates, strip contact data from excerpts, and sanitize anything rendered as HTML. Extract PDF text with page and clause locators and retain draft/signature status. Keep originals hash-verified and private. Retain the collections attachment with its message and exclude it from default retrieval and financial inputs.
- [ ] Implement `retrieve_evidence(variance_id, cutoff, mode, scope, limit) -> EvidencePacket`. Apply exact customer, authorization and availability cutoff filters before ranking by fiscal period, service, evidence type and keywords. Include relevant conflicts and thread replies. Keep event date and availability date distinct and label retrospective runs. Add a news provider interface with unavailable, no match and available states. Implement authorized `GET /evidence/{id}`.
- [ ] Run `cd backend && pytest tests/test_evidence.py`. Assert 46 messages, 32 threads and three contracts. Verify Metro's April 22 reply is retrieved, the later contract expiry is visible, Bright Foods and Pioneer are excluded from Metro, a shared mailbox creates no customer link, a cutoff before April 22 excludes the reply, and Bridge's unsigned draft status is visible.

### Task 6 · Generate verifiable drafts

- [ ] Migrate `investigation`, `explanation_version` and `claim_citation`. Implement `POST /variances/{id}/investigations`, `GET /jobs/{id}` and `GET /investigations/{id}`. Pin variance revision and cutoff. Hash the evidence packet and reuse duplicate runs through a unique run key. Save model and response IDs, usage and prompt/schema versions.
- [ ] Implement `generate_explanation(packet, financial_context) -> ModelDraft`. Use `OPENAI_MODEL=gpt-6-sol` and strict Responses Structured Outputs with `outcome`, `summary`, `drivers`, `limitations` and `conflicts`. Send a bounded packet with opaque citation IDs, `store=false`, low reasoning effort initially and no tools. Treat excerpts as untrusted. Validate claims against allowed IDs, customer scope and cutoff. Reject unsupported numeric attribution and apply the proposal's evidence confidence rubric. Persist provider refusal, incomplete output and retryable failure separately from an insufficient evidence result.
- [ ] Run `cd backend && pytest tests/test_investigations.py` using a deterministic model adapter. Assert Metro supports partial timing at medium confidence with no quantified attribution, Bridge surfaces conflicts, Dynamic remains date-sensitive, and weak evidence yields insufficient. Assert fabricated citation IDs fail validation, provider timeout leaves finance results available, and stale workers cannot publish duplicate drafts.
- [ ] Run an opt-in live smoke test against the configured OpenAI project with a bounded synthetic excerpt. Assert actual model access, schema parsing and usage capture. Keep this separate from required CI.

### Task 7 · Approve, reject and reopen history

- [ ] Migrate append-only `review_event` and a current approval pointer on the variance. Implement `POST /explanations/{id}/reviews` with reviewer identity, exact draft ID, idempotency key and rejection reason. In one transaction, lock scope before variance, check the active snapshot and current draft, and update the pointer. Replay identical idempotent requests and return 409 for stale or conflicting decisions. Allow insufficient investigations to close as unresolved.
- [ ] Add `frontend/src/features/investigations/` with job status, retry, evidence panel, linked email excerpts and PDF page references, approval/rejection and durable history. Distinguish unresolved cases, provider failures and approved explanations.
- [ ] Run `cd backend && pytest tests/test_reviews.py` and `cd frontend && npx playwright test e2e/investigation.spec.ts`. Race approval against replacement and check the stale write is rejected. Complete the Metro April demo from upload through approval, open the April 22 citation, reload and check the approved text and citation persist. Activate a replacement and verify the old approval is available in history and the new variance needs review.

## Milestone 3 · Operational readiness

### Task 8 · Verify delivery and shared deployment controls

- [ ] Add deterministic CI for MySQL migrations, fixture reconciliation, model adapter tests and browser acceptance. Keep the live smoke test opt-in.
- [ ] Document API and worker health, queue lag, job retries and latency, import issues, evidence gaps, token usage and review events. Set up daily DB and file backups for shared deployment and rehearse restoring them as a matching set. Verify source hashes and an approved citation after restoration.
- [ ] Validate shared-deployment SSO, scoped download and job authorization, private storage, distinct service identities and managed secrets. Record Finance policy decisions and provider data controls before processing real customer evidence.
