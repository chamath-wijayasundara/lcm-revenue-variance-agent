# Revenue variance analysis design proposal

Build a React analyst workbench backed by a FastAPI service, a Python worker, and MySQL. Use the Annual Operating Plan (AOP) as the first versioned baseline. Python reconciles actuals against it, OpenAI GPT-6 Sol synthesizes evidence for a selected material variance, and a finance analyst decides whether to approve the explanation. The calculation and its source rows remain available if investigation is unavailable.

The brief asks for monthly uploads, customer-level variances, filtering, evidence-backed investigation, and approval or rejection. It also asks for public market news and limits the demo to supplied data. Implement a news source interface and show “No market news supplied” in the demo. Enable live public research only after Finance confirms that external sources are in scope. Forecast generation is outside the brief. A later forecast can use the same baseline model with its own scenario, version, and as-of date. [Problem statement](Problem%20Statement%20%E2%80%93%20AI-Assisted%20Revenue%20Variance%20Analysis.docx)

## What the supplied data supports

### Financial inputs

| Input | Observed structure | Design consequence |
|---|---|---|
| AOP 2026 | `Sheet1` header row 6. Rows 7–21 hold 15 customers. Column D is Golden ID, E is name, F:Q contains Jan–Dec values, R is an annual formula. Row 3 holds subtotal formulas. FY plan is 20,770,096.51 across 180 customer-month values. | Unpivot the dated columns and retain source cells. Recalculate totals from detail and use cached totals as diagnostic controls. |
| Jan–May RDW actuals | Five workbooks. Each `Export` has 51 populated detail rows and 18,510 empty value rows after the header. Each covers the same 15 Golden IDs as the plan. The separate `Sheet1` is identical across all five files and shows a grand total of 14,527,004.18. | Use `Export` only. Ignore empty rows and the unrelated summary for calculations. Compare `OSGGoldenID` with plan `Golden ID`. |
| February | Filename says `Fab'26`. All 51 rows have `FYPeriod=202602` and `Month=2`, while `Revenue Date` is in January. | Propose fiscal period as the reporting key. Retain the original date and require acknowledgment of the mismatch before activating the file. |
| February–April | All 51 business rows in each month match when period and revenue date are excluded. | Flag repeat patterns for review and preserve each month. Repeated synthetic values provide limited support for trend, timing recovery, and seasonality claims. |
| Monetary and product fields | Actuals include fractional cents. AOP has explicit zero values and negative plan values, including April Velocity and August Navy Federal. Forty of 51 actual rows per file lack `RevenueType`; product names remain populated. Neither financial template has a dedicated currency column. | Preserve decimal precision. Require a declared reporting currency and approved scope before activation. Use product breakdowns as supporting context and preserve unknown revenue types. |

Sources: [AOP workbook](Synthetic%20Data/AOP%202026.xlsx) and [monthly RDW workbooks](Synthetic%20Data/Actual%20Revenue/).

### Reconciliation controls

These totals use the 15 matched customers per month and detail from `Export`. Values are rounded at presentation after aggregation. A dollar reporting currency is plausible from the brief and supporting records, but the workbook totals below are shown in source units pending currency confirmation.

| Fiscal month | Plan | Actual | Actual less plan |
|---|---:|---:|---:|
| 2026-01 | 2,207,440.93 | 1,787,630.75 | −419,810.18 |
| 2026-02 | 1,573,124.42 | 1,069,263.15 | −503,861.27 |
| 2026-03 | 1,945,991.38 | 1,069,263.15 | −876,728.23 |
| 2026-04 | 1,743,975.90 | 1,069,263.15 | −674,712.75 |
| 2026-05 | 1,962,346.13 | 1,106,615.45 | −855,730.68 |

Once those five monthly files are approved, expect 75 comparable customer-months. June–December contain 105 planned customer-months awaiting actuals. Dollar figures rounded independently can differ from a subtraction of their displayed values by one cent.

### Evidence coverage and worked cases

The email index lists 46 messages in 32 threads and one attachment. All 46 message files are dated April 22, 2026. Several threads establish the customer only in a reply, while some messages concern sales pitches, routine administration, or margin pressures. Index threads by message ID and conversation ID and link customers from explicit references and reviewed alias mappings. Shared mailbox headers, personal names, and signature URLs are weak customer identifiers. The 40,000-row collections attachment contains document amounts, outstanding balances and aging buckets. Retain it as an attachment and exclude it from revenue calculations and default evidence retrieval. [Email export index](Synthetic%20Data/Sample%20Emails/index.json)

| Case | What the financial and source records support |
|---|---|
| **Metro Agro, April** | Plan 86,255.73, actual 13,026.69, shortfall 73,229.04. The April 22 thread “Campaign delay – rescheduling to next month” / “Revenue likely shifting to next billing cycle” explicitly links Metro Agro to deferred campaigns. The Metro contract runs through August 30, 2026, so its expiry falls outside April. May actual is 13,132.59 and the gap is still negative. Cite timing as a likely contributor with medium confidence and keep the amount and recovery unverified. |
| **Rapid Telecom, April** | Plan 749,672.59, actual 478,173.45, shortfall 271,499.14. The service agreement records a January 31 end date, while actuals continue and April correspondence discusses upcoming print reductions, digital adoption and billing changes. Investigate agreement scope, subsequent service and event timing before attributing the gap. An upcoming-quarter campaign pause is weak evidence for an April result. |
| **Bridge Packaging, May** | Plan 138,133.75, actual 78,271.80, shortfall 59,861.95. The termination draft records May 1 stoppage but has blank signatures, and May includes 78,000 on a print-and-mail row. The 150,000 outstanding balance concerns receivables. Check execution status, posting timing and service scope before using the termination to explain May revenue. |
| **Velocity Hospitality, April** | Actual 48.81 against a negative plan of −44,171.04 yields +44,219.85. The April SLA thread can support a billing-delay hypothesis, but it does not explain the positive gap by itself. Review the negative baseline before assigning a cause. |
| **Dynamic Medical, April and May** | April is 12,762.33 above plan and May is 2,965.94 below. The April 22 discount email provides a lead for May, subject to effective date and billing scope. Neither a line-level contribution nor a discount amount can be calculated from these inputs. |
| **Bright Foods and Pioneer Solutions** | The correspondence contains plausible drivers, but neither entity appears among the 15 matched customers. Keep these threads discoverable for evidence QA and exclude them from other customers’ drafts. |

Contract references: [Metro Agro, p. 1–2](Synthetic%20Data/Contracts/Metro_Agro_LLC_Service_Agreement.pdf), [Rapid Telecom, p. 1–2](Synthetic%20Data/Contracts/Rapid_Telecom_ABC_Service_Agreement.pdf), [Bridge Packaging, p. 1–3](Synthetic%20Data/Contracts/Bridge_Packaging_ABC_Service_Termination_Agreement.pdf). Financial references for the demo: AOP `Sheet1!I20`, April `Export!I48:I50`, May `Export!I48:I50`.

## Architecture

```mermaid
flowchart LR
    UI[React analyst workbench] --> API[FastAPI]
    API --> DB[(MySQL)]
    API --> Files[(Private file storage)]
    Worker[Python worker] --> DB
    Worker --> Files
    Worker --> LLM[OpenAI Responses API]
```

- **React with TypeScript** provides import, investigation, evidence viewing and review. Use a typed client generated from the FastAPI OpenAPI contract and render server amounts as decimal strings.
- **FastAPI** owns authorization, validation, job submission, upload activation, read queries and review commands. Use Pydantic schemas, SQLAlchemy and Alembic. Use a private local volume in the demo and a private object store behind the same interface for shared deployments.
- **Python worker** performs Excel parsing, document indexing, reconciliation and model calls outside request handling. Use a MySQL job table with indexed status and scheduled time, claim jobs with transactional row locks and a lease, and use bounded retries, lease recovery and fencing tokens. Commit job creation with the initiating record. Unique run keys prevent duplicate publication when work is retried. A provider timeout can still incur more than one model call.
- **MySQL 8.4/InnoDB** is the source of truth for financial facts, file lineage, documents, jobs and review history. Use exact-value `DECIMAL(24,8)` for monetary fields, subject to the agreed finance precision policy. [MySQL fixed-point types](https://dev.mysql.com/doc/refman/8.4/en/fixed-point-types.html) · [FastAPI background work](https://fastapi.tiangolo.com/tutorial/background-tasks/)

## Import, calculation and revisions

1. **Stage and validate.** Accept the AOP and one actuals file per fiscal month. Hash and store uploads, then validate sheet/header signatures, date columns, ID shape, required values, signed amounts and workbook limits. Treat Golden IDs as strings and preserve leading zeros when supplied as text. Require consistent Year/Month/FYPeriod in nonempty actual rows. Surface date mismatches, unexpected IDs, apparent duplicates and cross-month repeats in preview with row locators. Reject malformed financial rows and duplicate plan keys. Preserve repeated actual records for review since the legacy format has no stable transaction ID. Import only approved sheet regions, with no macro or formula execution.
2. **Activate by version.** For each dataset scope, retain immutable AOP versions and immutable actuals revisions per month. An identical upload within the same scope is idempotent. Preview and confirm replacements. Lock activation by scope and period and compute a reproducible snapshot from the selected input versions. Switch the active snapshot only after all affected results are available. Preserve prior approved explanations in history and require a new review for a new variance revision. Verify source hashes when reopening evidence.
3. **Reconcile at customer-month-currency grain.** Sum `Revenue` across approved entities at `OSGGoldenID + FYPeriod + currency`. The plan has no entity dimension, so confirm entity scope before summing. Build from the union of plan and actual customer keys, retaining both source references. Do not net across currencies without a separate FX policy.
4. **Apply finance rules in code.** `variance = actual − plan`. Label by sign as under, over or on plan. For positive plans, calculate `variance_pct = 100 × variance / plan`. For zero or negative plans, return a null percentage and show the signed amount and a baseline flag. Distinguish missing plan, missing actual in a loaded month, no uploaded month, and explicit zero. Default missing amounts to null and expose a data-quality status. Use zero for an absent customer only under a documented complete-feed policy. Sum at stored precision, round once for display, and calculate total percentages from aggregated values under the same denominator rule.
5. **Prioritize material cases.** Make thresholds configurable by currency and retain their version. For the demo, classify a complete row as material if `abs(variance) >= 10,000` or if both `abs(variance) >= 1,000` and `abs(variance_pct) >= 10`. The value-only rule covers zero and negative plans. Sort by absolute amount, offer an over/under filter, and require Finance to approve thresholds and rounding before production.

## Data model

| Table | Grain and constraints |
|---|---|
| `customer`, `customer_alias` | Canonical Golden ID and approved source aliases. Record mapping provenance and review state. |
| `upload_batch`, `import_issue` | One file revision and its row-level diagnostics. Store hash, parser version, uploader, storage key, scope and activation status. |
| `baseline_version`, `plan_fact` | Version plus one row per customer, month and currency. Preserve sheet and cell coordinates. |
| `actual_revision`, `actual_line`, `actual_monthly` | Revision plus detailed rows keyed by sheet and row number. Store fiscal period and revenue date, original dimensions and amount. Store one rollup per revision, customer, month and currency. |
| `report_snapshot`, `variance` | Snapshot with immutable input versions and rules. One variance per snapshot, customer, month and currency. Index month/direction/materiality and customer/month for list views. |
| `source_document`, `document_customer`, `evidence_chunk` | Immutable source versions, customer mappings and indexed clauses or message excerpts. Keep page, section, thread, event date and recorded timestamp. |
| `job`, `investigation`, `explanation_version`, `claim_citation` | Durable jobs, variance-linked attempts and immutable draft outputs. Link each claim to one or more stored excerpt IDs. Persist model ID, response ID, token usage, prompt/schema version, cutoff and evidence-set hash. |
| `review_event` | Append-only decision bound to one explanation revision, with reviewer, timestamp and reason. Enforce one current approval per variance revision with a transactional pointer on the variance. |

## Simple RAG for emails and contracts

Use retrieval-augmented generation (RAG) for the unstructured evidence. Keep the financial tables in the reconciliation path and add the calculated variance to the model request as context. The MVP needs one retrieval pass and one GPT-6 Sol call per investigation.

| Step | MVP implementation |
|---|---|
| Index | Store each email’s new message text and each PDF clause or page excerpt in `evidence_chunk`, with an exact source locator, customer links, dates and document version. |
| Retrieve | Filter by authorized customer and evidence cutoff, then rank by period, service, and keywords. Seed the query from the selected variance and product context. Include customer-linked thread replies and conflicting clauses when relevant. |
| Generate | Give GPT-6 Sol a small evidence packet and require each proposed driver to cite an excerpt ID. Return insufficient evidence when no source supports a credible reason. |
| Review | Validate IDs server-side, open the cited message or PDF page in React, and let Finance approve or reject the draft. |

The supplied corpus has 46 emails and three contracts. Start with MySQL full-text search or simple keyword scoring after customer and date filtering. Evaluate retrieval separately from generation by checking that the Metro Agro April 22 reply is returned, Bright Foods mail is excluded from Metro’s evidence, and Bridge Packaging’s draft termination status is visible. Consider semantic retrieval if these checks reveal relevant passages missed because the documents use different wording. The source and citation tables already support that change.

### Source handling and model contract

1. Import the JSON index and EML bodies. Parse MIME, strip quoted duplicates, signatures and remote image links, and keep original messages private. Use the thread for context and cite the exact message that supports a claim. Extract PDF text by page and section, preserve original PDFs and record observed draft or signature status. Use reviews to resolve uncertain customer links and contract metadata.
2. Retrieve only authorized evidence for the exact customer. Filter by the selected analysis cutoff and rank by event period, service or product match, evidence type and text relevance. Record event date separately from when the evidence became available. A retrospective run may include later evidence and must label it. With this corpus, customer filtering plus keyword scoring or MySQL full-text search is sufficient. Include conflicting evidence and keep a short, bounded evidence packet. The news interface reports unavailable, no match or available distinctly. Live news would require verified entity matches, publication dates, canonical URLs and a direct link to the revenue mechanism.
3. Use the requested `OPENAI_MODEL=gpt-6-sol` through the OpenAI Responses API with strict Structured Outputs. Send the server-calculated variance, allowed dates and approved excerpts with opaque IDs. Use a bounded output budget and start with low reasoning effort, adjusting after evaluation. Give the call no tools in demo mode. Treat all source text as untrusted. Handle refusals, incomplete results and provider errors separately from an evidence insufficiency result. Verify model access with the deployment’s OpenAI project during setup. [GPT-6 Sol model reference](https://developers.openai.com/api/docs/models/gpt-6-sol) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
4. Return a schema with `outcome` (supported, partial, insufficient), short `summary`, `drivers[]` (category, claim, evidence IDs), `limitations[]` and `conflicts[]`. Use categories such as timing, price, volume, mix, churn and operational disruption. Each factual driver requires one or more retrieved IDs. Resolve IDs server-side into authorized source links, verify time and customer scope, and reject unsupported dollar attribution or unknown citation IDs. The schema governs shape. Reviewers check whether the excerpt actually supports the claim.
5. Compute a rubric-based confidence label. **High** requires direct, verified support for the same period and service with no material unresolved conflict. **Medium** covers a credible customer-specific contributor with incomplete attribution. **Low** covers weak or conflicting support, and the outcome becomes **insufficient** when no credible causal claim survives. Confidence measures the evidence supporting the explanation. Revenue-only data can quantify the total gap but cannot decompose it into price, volume and mix without units, rates, and a comparable line-level plan. Use the rubric to flag review priorities and require analyst approval for publication.

## API and React workflow

All endpoints use an `/api/v1` prefix. Return stable IDs, timestamps, decimal strings, and structured errors with actionable issue codes.

| Endpoint | Contract |
|---|---|
| `POST /uploads` | Multipart file, dataset type, scope and declared currency. Return `202` with upload and job IDs. |
| `GET /uploads/{id}`, `GET /uploads/{id}/issues` | Validation summary, control totals, and paginated evidence of import issues. |
| `POST /uploads/{id}/activate` | Expected active version and acknowledged issues. Return `202` for activation, or `409` on a stale version. |
| `GET /variances`, `GET /variances/{id}` | Cursor-paginated list and detail. Filter by month, customer, direction, materiality and review state. Detail shows money, lineage, and product totals. |
| `POST /variances/{id}/investigations`, `GET /jobs/{id}` | Create or reuse a run against the pinned variance revision and evidence cutoff. Return `202` and expose job progress. |
| `GET /investigations/{id}`, `GET /evidence/{id}` | Result, group-level source availability, confidence, draft history, and authorized source views with a message or PDF page locator. |
| `POST /explanations/{id}/reviews` | Approve or reject the exact draft version. Require a rejection reason. Use a request idempotency key and return `409` for stale or conflicting approval. |

The **Imports** screen shows row counts, reconciliation totals, warnings and activation status. The **Variance workbench** shows plan, actual, gap, direction, percentage or baseline flag, and review state. It opens a **Variance detail** view with financial lineage and a side-by-side investigation and evidence panel. The analyst selects **Investigate**, sees the job status, opens cited excerpts, then approves or rejects the draft. A rejected attempt remains in history. An insufficient result can close review as an unresolved case and stays distinguishable from an approved causal explanation. AI service failures show a retry action and preserve the financial result.

## Security and operations

- Use a server-only, gitignored `.env` for the OpenAI key, MySQL credentials and other local secrets. Commit an `.env.example` with placeholders. Use distinct service identities and managed secrets outside local development.
- Separate uploader, reviewer and administrator permissions. Use a seeded demo identity in local development and organization SSO with audited identities for shared environments. Apply authorization to each source and financial scope, including downloads and job status. Limit file size and compressed expansion, sanitize rendered email HTML, and keep storage private. Avoid logging source bodies and credentials.
- Minimize model payloads to vetted excerpts, strip incidental contact data, and set `store=false` for application state where supported. Confirm retention, residency and approved content with organizational policy before sending real customer content. Provider abuse-monitoring controls are separate from response storage settings. [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)
- Track imports, rejected rows, queue lag, retries, job latency, token usage, evidence gaps and review decisions. Use health checks for API and worker, daily database backups and private file backups, and verify restoration of matching lineage.

## Delivery and acceptance

1. **Reconciliation.** Set up the repo with Docker Compose for React, FastAPI, worker and MySQL, an Alembic migration, a fixtures loader, and README commands for setup and validation. Deliver upload, validation, activation and variance list/detail. Match the five reconciliation totals, confirm 75 comparable pairs after February acknowledgment, and verify zero/negative plans, missing actuals, repeated upload, and replacement invalidation.
2. **Evidence and GPT-6 Sol.** Implement message and PDF ingestion, retrieval, structured output, claim citations and review. Evaluate Metro as partial timing support, Bridge as conflicting or partial, Dynamic as a date-sensitive lead, a material customer with no credible evidence as insufficient, and irrelevant or unmapped email as excluded. Test fabricated IDs, quoted-message duplication, provider failures and stale review requests.
3. **Demo.** Load the supplied evidence, upload AOP and April actuals, activate both, filter to Metro Agro and confirm the 73,229.04 shortfall. Investigate and open the April 22 email. Approve wording such as “April correspondence reports that Metro Agro deferred several campaigns to the next billing cycle. Timing likely contributed to April’s shortfall. The files do not establish the amount deferred or when it was recognized.” Verify the approved draft and citation survive reload. Run a deterministic fixture test in CI and a separate live `gpt-6-sol` smoke test in a configured project.

Before production, Finance should confirm currency and entity scope, that FYPeriod governs date mismatches, how absence is interpreted in complete actuals feeds, and which thresholds and data cutoffs govern reviews. The sample supports a plan comparison and a review workflow. It provides five actual months, a single day of emails, three synthetic contracts with visible signature fields, no supplied news corpus, and limited transaction detail. The reconciliation above was calculated from the supplied workbook cells. Model access and generation remain to be verified during implementation.
