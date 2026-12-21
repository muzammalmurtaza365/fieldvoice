# FieldVoice

Voice AI research platform. [PLAN.md](PLAN.md) explains the design and the build phases.

You need Docker and `make`; nothing else has to be installed.

| Command | What it does |
|---|---|
| `make up` | Start everything: web on http://localhost:5174, API on http://localhost:8100 |
| `make seed` | Add demo data: 3 organizations, 6 users, studies and interviews |
| `make check` | Run every check that CI runs, in parallel |
| `make contract` | Regenerate the API schema and web client types after an API change |
| `make rehearse` | Try risky releases and rollbacks under constant traffic |
| `make logs` | Follow the logs |
| `make down` | Stop everything and keep the data |

To release or roll back, see [deploy/RUNBOOK.md](deploy/RUNBOOK.md). Cloud resources are in
[infra/](infra/README.md) (Terraform; nothing has been applied).

Everything runs on fakes by default: the AI, the phone provider, the payout provider and the
warehouse. Nothing costs money or reaches a real person until a real provider is configured.
