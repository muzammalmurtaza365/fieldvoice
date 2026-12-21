# FieldVoice

Voice AI research platform. [PLAN.md](PLAN.md) explains the design and the build phases.

You need Docker and `make`; nothing else has to be installed.

| Command | What it does |
|---|---|
| `make up` | Start everything: web on http://localhost:5174, API on http://localhost:8100 |
| `make seed` | Add demo data: 3 organizations, 6 users, studies and interviews |
| `make check` | Run every check that CI runs, in parallel |
| `make contract` | Regenerate the API schema and web client types after an API change |
| `make demo` | Run three releases through blue/green with demo data, ending on http://localhost:8200 |
| `make demo-down` | Remove the demo stack and its data |
| `make rehearse` | Try risky releases and rollbacks under constant traffic |
| `make logs` | Follow the logs |
| `make down` | Stop everything and keep the data |

`make demo` shows a data fix done the safe way, as three real releases:

1. **A** stores participant references as typed ("crm 0042 ", "CRM_0042").
2. **B** (expand) adds a nullable `external_ref_key` column; a resumable backfill fixes old rows.
3. Rolling back to A keeps the column. A writes rows without the key, so the backfill finds them.
4. **C** (contract) requires the backfill, so its deploy is refused until the backfill runs again.
   Then it builds an index `CONCURRENTLY` and matches participants on the clean key.

Applied migrations are never edited: a database that already ran one would never run the new
version. Fixes go in new migrations and backfills.

To release or roll back, see [deploy/RUNBOOK.md](deploy/RUNBOOK.md). Cloud resources are in
[infra/](infra/README.md) (Terraform; nothing has been applied).

Everything runs on fakes by default: the AI, the phone provider, the payout provider and the
warehouse. Nothing costs money or reaches a real person until a real provider is configured.
