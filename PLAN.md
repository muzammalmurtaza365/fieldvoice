# FieldVoice: build plan

Written 2026-12-18, revised 2026-12-19. "FieldVoice" is a working name.

The app stays small. The effort goes into making failures harmless: no lost data, no second call, no second payment.

## 1. What we are building

A research platform in the same category as humantruths.ai, with its own name, text and design.

**Researcher flow:** create a study, describe the goal and audience, get AI-suggested questions, edit and publish, import participants, launch, watch interviews arrive, read findings that link back to the exact quotes.

**Participant flow:** open a link (later: receive a phone call), hear that the interviewer is an AI, give consent, talk, finish. They can stop or opt out at any time.

### First version

Five screens: studies, study builder, participants, interview, findings.

| In | Later |
|---|---|
| Organizations, with two roles: owner and member | Finer roles, billing |
| Study builder with AI-suggested questions | Validated question library |
| Voice interview in the browser, in English | More languages, WhatsApp and SMS |
| Outbound phone calls (phase 4) | Offline collection by human enumerators |
| Transcripts, structured answers, cited themes, CSV export | Dashboard builder, statistical modelling |
| Cross-call memory, opt-outs, retention, verified deletion | Customer-facing webhooks |
| Participant payouts through one provider | More payout providers |

Browser voice comes before phone calls because it exercises the same agent with no carrier, phone number or calling-consent rules in the way.

## 2. Decisions

The user approved the short plan on 2026-12-19. Items marked **open** still need an answer.

| Decision | Default | Why |
|---|---|---|
| Name | FieldVoice | Placeholder, easy to rename before phase 1 |
| CI/CD | GitHub Actions, in a new private repo | Files are written and checked locally. Creating the repo or pushing needs the user's approval |
| Hosting | Google Cloud: one VM with Docker Compose and nginx, Cloud SQL for PostgreSQL, Cloud Storage | BigQuery is required, and one cloud is simpler to secure than two. Blue/green can be proven on a laptop first |
| Retention | Recordings 90 days; transcripts and memory 12 months | Starting values, subject to legal advice |
| Voice runtime | LiveKit Agents | Python, covers browser and SIP calls, can be self-hosted |
| Speech and LLM | One STT and one TTS vendor behind an interface; Claude for the LLM (`claude-haiku-5-5` live, `claude-opus-5-5` for analysis) | Low latency live, stronger model offline. Choose the speech vendors in phase 2 by testing them |
| Participant countries and data region | **Open** | Must be settled before phase 3 creates cloud resources. Also decides legal and tax advice |
| Payout provider | **Open** | Depends on the countries. Choose at the start of phase 4 |

## 3. Stack

Versions were checked on PyPI on 2026-12-18.

| Part | Choice |
|---|---|
| Python | 3.14, in Docker. The host's 3.15 is too new: Celery and others do not list support yet |
| API | Django 6.1.4, DRF 3.18.3, psycopg 3.3, drf-spectacular 0.30 |
| Jobs | Celery 5.7 with Redis |
| Database | PostgreSQL 18 |
| Analytics | BigQuery, through `google-cloud-bigquery` 3.47 |
| Infrastructure | Terraform 1.17, run from its Docker Hub image |
| Migration safety | django-pg-zero-downtime-migrations 0.20 (runtime locks) and our own `check_migrations` (CI) |
| Voice agent | livekit-agents 1.9.5, as a separate service |
| Web | React, TypeScript strict, Vite, TanStack Query; API client generated from the OpenAPI schema |
| Files | Cloud Storage for recordings, behind an interface |

Django 6.1 is not an LTS release. Plan to move to 6.2 LTS, expected in April 2027.

Local ports avoid those already used on this machine (3000, 5432, 6379, 8000): **web 5174, API 8100, Postgres 5433, Redis 6380, LiveKit 7880**.

## 4. Structure

```
fieldvoice/
  backend/
    config/            settings, URLs, Celery
    apps/               one Django app per module; business rules live in services.py
      accounts/        Organization, User, Membership
      studies/         Study, StudyVersion, Question
      participants/    Participant, ContactPoint, Consent, MemoryFact, Suppression
      interviews/      Interview, CallAttempt, Turn, Answer, agent API
      analysis/        Theme, Evidence, analysis runs
      lifecycle/       data inventory, retention, DeletionRequest, BigQuery export
      payouts/         Payout, LedgerEntry, reconciliation
      integrations/    webhook inbox, retries, provider adapters and fakes
      common/          idempotency, outbox, tenant scoping
  agent/               LiveKit worker; talks to Django only over HTTP
  web/                 React app
  warehouse/           numbered BigQuery migrations and versioned views
  infra/               Terraform
  deploy/              production compose files, nginx, deploy and rollback scripts
  scripts/             check.sh, which runs every check locally and in CI
  compose.yaml         local development stack
  .github/workflows/
```

Views stay thin and call services. Vendors sit behind adapters. Interviews, calls, payouts and deletions are state machines, and database constraints back up the code.

Three rules hold the design together:

1. **A published StudyVersion never changes.** Each interview points to one version, so editing a study cannot corrupt results already collected.
2. **The agent has no database access.** It uses a small versioned API (`/api/agent/v1/`) with a token limited to one interview. A compromised or buggy call cannot reach other data.
3. **Code decides which question comes next; the LLM does not.** The LLM phrases questions, understands answers and asks limited follow-ups. This keeps interviews comparable and testable.

## 5. Zero-downtime migrations

**The rule:** every schema change must work with both the old and the new release, because both run during a deploy and a rollback keeps the new schema.

| Change | Safe way |
|---|---|
| Add a required column | Use `db_default`, not only `default`. Old code omits the column on INSERT, and Django's `default` exists only in Python |
| Add an index | `AddIndexConcurrently`, alone in a migration with `atomic = False` |
| Add a check constraint | `AddConstraintNotValid`, then `ValidateConstraint` in a later migration |
| Add a foreign key | Through the zero-downtime backend, which adds it NOT VALID and then validates |
| Remove a column | Release 1: make it nullable or give it a `db_default`, and stop using it. Release 2: `RemoveFieldFromState`. Release 3: `DropColumn` |
| Rename a column or table | Do not. Add the new one, write both, backfill, switch reads, then remove the old one |
| Change a type | Same as a rename, unless PostgreSQL can do it without rewriting the table |
| Backfill data | A `Backfill`: batched, resumable, never inside a migration. It must also find rows that went stale during a rollback, and never copy from a column that is no longer written |

**Enforcement**

- The database backend sets `lock_timeout` and `statement_timeout`, and is configured to raise on unsafe operations.
- CI runs `makemigrations --check` and `check_migrations`, which bans raw SQL, renames and direct drops.
- `DropColumn` names the migration that stopped using the column. Deploys and rollbacks refuse if the other release is older than that.
- `make rehearse` runs risky releases and rollbacks under constant traffic, with the real images and scripts. See [deploy/RUNBOOK.md](deploy/RUNBOOK.md).
- **CI runs the previous release's tests against the new schema.** This is the strongest check, because it proves the old release survives the migration rather than inferring it from the SQL.
- Migrations do not run in a transaction, so one can stop halfway. Running it again skips finished steps and rebuilds an index left invalid.

## 6. Idempotency

| Where | How |
|---|---|
| POST from the web app | Required `Idempotency-Key` header. Unique on (organization, key), with a hash of the request and the saved response |
| Incoming webhooks | Verify the signature, then store with a unique (provider, event id). Duplicates return 200 and do nothing |
| Background jobs | Transactional outbox: the job row commits with the data change, then a dispatcher sends it. Tasks check state before acting |
| Agent writes | Turns are unique on (call attempt, sequence number). Resending is harmless |
| Outbound calls | Unique (interview, attempt number), with a fixed room name per attempt |

**HTTP behaviour:** the key row is written in the same transaction as the change. The same key with the same body returns the saved response. The same key with a different body returns 422. A request still running returns 409. A failed request saves nothing, so it can be retried.

**Calls need extra care** because a call cannot be undone. Mark the attempt `dialing` and commit before contacting the provider. If the worker dies after that, never redial automatically: look up the room by its fixed name and reconcile. A missed call is better than phoning someone twice.

## 7. Voice agent

**Call flow:** say it is an AI, ask for consent, ask each question with limited follow-ups, confirm, close. Saying "stop" ends the interview at any point, and opting out adds the person to the suppression list.

- **Adapters** for STT, TTS and LLM, each with a fake. The whole test suite runs with no network and no cost.
- **Text mode** runs the same interview logic without audio. Build this first; most bugs are in the logic, not the sound.
- **Saved as it goes:** every turn is sent to the API straight away, so a dropped call loses at most the current sentence and can resume.
- **Limits:** maximum call length, maximum silence, cost cap per interview and per organization, and a switch that stops all calling.
- **Distress:** if a participant appears to be in distress, stop the survey, read an approved message and flag it for a human.
- **Evaluation set:** scripted participants (talkative, silent, off-topic, changes language, refuses consent, tries to manipulate the agent). Run on every prompt or model change.
- **Latency target:** median under 1 second from the participant finishing to the agent speaking. Measure this from the first version.

Participant speech is untrusted input. The LLM has no tool that can reach other data, and everything it returns is validated against a schema.

## 8. Blue/green deployment

Two copies of api, web, worker and agent: `blue` and `green`. nginx sends traffic to one of them.

1. Take a deploy lock, so two deploys cannot overlap.
2. Read the live slot from the nginx config. **If it cannot be read, stop.** Never guess.
3. Run migrations (additive only), using the new image. BigQuery migrations run last; if BigQuery is down, exports pause and the deploy continues.
4. Start the idle slot.
5. Check it. `/readyz` must confirm the database, Redis and **the expected release version**.
6. Run smoke tests against the idle slot directly.
7. Validate the nginx config, switch, then check the public URL reports the new version. If not, switch back.
8. Drain the old slot, and keep it stopped but ready for rollback.

Points that commonly break blue/green:

- **The nginx config is the only record of which slot is live.** A second record can disagree with it.
- **Calls last many minutes.** The old agent stops taking new calls but finishes its current ones, with a drain limit longer than the maximum call length.
- **Old agents keep calling the API after the switch**, so `/api/agent/v1/` and Celery task arguments must accept the previous release's format.
- **Only one scheduler runs.** Celery beat takes a PostgreSQL advisory lock.
- **The old browser tab problem:** keep the previous release's web assets available so open tabs do not fail.
- **Rollback switches the slot and never reverses a migration.** Contract migrations go in their own later release, because rolling back past one is not possible.
- Job timeouts must be longer than all the waits inside the job added together.

## 9. CI/CD

**On each pull request**

| Job | Checks |
|---|---|
| backend | ruff, type check, pytest on real PostgreSQL and Redis |
| migrations | missing migrations, safety rules, release rehearsals, **previous release's tests on the new schema** |
| agent | unit tests and scripted interviews with fakes |
| web | ESLint, type check, Vitest, build |
| contract | OpenAPI schema and generated client are up to date; no breaking change to the agent API |
| infra | Terraform format and validate; BigQuery SQL parsed and checked for destructive statements |
| e2e | Playwright against the full stack, with fakes |
| security | dependency audit, secret scan, image scan |

**On main:** build images once, tagged with the commit; deploy to staging; smoke test; then a person approves production. Production uses the same images, never a rebuild.

Every workflow has a timeout, and deploy and rollback share one concurrency group that queues rather than cancels. Third-party actions are pinned to a commit.

## 10. Privacy and consent

Interviews may contain health, religious or political information, so these are part of the first version:

- Consent is stored with the exact wording, language, version and time. No consent means no recording.
- Suppression is checked again immediately before each call.
- Recordings and transcripts have a retention period, and deleting a participant really deletes their files.
- Phone numbers are encrypted. Access to transcripts is audit logged.
- Findings always link to their source quotes. Small groups are hidden in reports so individuals cannot be identified.

**Before calling real people, get legal advice for each country.** In the United States, for example, AI-generated voices count as artificial voices under the TCPA, so calls generally need prior consent. Recording rules also vary by state and country.

## 11. Data model and lifecycle

**PostgreSQL is the source of truth. BigQuery is a copy that can be rebuilt.** BigQuery holds no names, phone numbers, transcripts or free-text answers, and identifies people only by a random participant key.

- **Sync:** outbox, then batch load jobs with fixed job IDs into staging, then `MERGE`. Running it twice changes nothing. Row counts are reconciled daily.
- **Data inventory:** every table and column in both stores is listed with its class and deletion method. CI fails if one is missing.
- **Memory:** off by default per study, with its own consent. Each fact links to its source turn, expires, and never crosses organizations. The agent gets a read-only copy through its interview token, and uses it only after confirming who is speaking. Memory is untrusted input.
- **Opt-out:** one service is the only code that can dial. It takes a lock on the contact, checks suppression and marks the attempt `dialing` in one transaction. Recording an opt-out takes the same lock. Suppression stores a keyed hash of the number, so it survives deletion of the person.
- **Retention:** a daily job applies each organization's limits through the deletion process below. A legal hold pauses it.

**Deletion**

1. Mark the person deleted, which blocks calls, exports and memory reads.
2. Delete from storage, vendors, Redis, BigQuery and PostgreSQL, including quotes, exports and saved idempotency responses. Each store is a separate step that can be retried.
3. A separate check counts what is left in every inventoried table, and runs again later to catch a late export.
4. Keep a record of deletions outside the database, and replay it after any restore.

BigQuery keeps recoverable history for at least 9 days (2 of time travel, 7 of fail-safe). A request is fully complete only after that window and the backups have expired; say so to whoever asked.

## 12. Change control and infrastructure

- **BigQuery migrations** are numbered SQL files with stored checksums and one statement each, because BigQuery cannot roll back a group of DDL statements. Section 5's expand and contract rules apply. Reports read versioned views, never tables.
- **Rollback plan:** every migration says how the previous release keeps working and how to recover. Before a destructive BigQuery change, take a snapshot that expires within days; it counts as personal data.
- **Review gate:** the owner approves changes to migrations, `warehouse/`, the agent API, event formats, `infra/` and the gate itself. CODEOWNERS and branch protection enforce it once the GitHub repo exists.
- **AI coding agents** pass the same gate, use their own GitHub identity, hold no production credentials and never approve their own work.
- **Terraform owns** projects, network, VM, Cloud SQL, buckets, BigQuery datasets, permissions, keys and alerts. **It does not own** BigQuery tables (migrations do), the live slot (nginx does) or secret values.
- Staging and production have separate projects and state. State is remote and locked. The reviewed plan is the one applied. Databases, datasets, buckets and keys have deletion protection.

## 13. Integrations and payouts

Every integration has a fake, limited retries, a failed-event queue with replay, and the webhook rules in section 6.

- **Trigger:** backend code checks consent, completion, required answers, minimum length, and that the interview is neither a test nor a duplicate. Neither the agent nor the LLM can start a payout.
- **Limits:** a fixed amount per study, one payout per interview, caps per person, study and day, and a stop switch. Money is stored as whole minor units with a currency.
- **States:** `eligible`, `reserved`, `submitting`, `submitted`, then `paid`, `failed` or `unknown`. Commit `submitting` before contacting the provider. Look an `unknown` payout up by its fixed reference; never send it again blindly.
- **Audit:** an append-only ledger, reconciled daily with the provider. A mismatch pauses payouts.
- **Privacy:** the provider collects bank details. Opting out of calls does not cancel money already earned.

## 14. Phases

Finish and demonstrate each gate before starting the next phase.

| Phase | Build | Gate |
|---|---|---|
| **0. Foundation** | Compose stack, Django and React skeletons, `/healthz` and `/readyz` with version, linting, tests, CI files, Terraform skeleton | One command starts everything; all checks pass locally |
| **1. Safety** | Tenant scoping, idempotency, outbox, PostgreSQL and BigQuery migration checks, data inventory, review gate, blue/green | Unsafe changes are rejected; 20 parallel requests with one key create one row; under load, a deploy and a rollback finish with **zero failed requests** |
| **2. Core app** | Accounts, studies, participants, opt-outs, voice agent (text, then browser), findings | Scripted participants pass; a full browser interview produces findings linked to real quotes; killing the agent loses at most one turn; another organization gets a 404 |
| **3. Data** | Staging project through Terraform, BigQuery sync, memory, retention, deletion | A deleted test participant is gone from every store and stays gone after a restore; interviews continue with BigQuery down |
| **4. Payouts and phone** | One payout provider in its sandbox, ledger, reconciliation, outbound calls | Crash tests never pay or call twice; an opt-out racing a dial is safe; test calls go only to the user's own number |
| **5. Production** | Production Terraform, monitoring, backups, security review | A restore has been tested; a deploy during a live call does not drop it |

**No real participant data before phase 3 passes.** Cloud resources, the GitHub repo, real calls and real payouts each need the user's approval first.

## 15. Start here

Work on the first phase whose gate has not been shown to the user, and stop for review when it passes.
