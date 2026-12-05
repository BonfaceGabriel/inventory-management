# First stockist demo

A local rehearsal for [issue #30](https://github.com/BonfaceGabriel/inventory-management/issues/30).
Each branch runs the existing Django API against its own demo database. Branch A
aggregates the website catalogue and provides the directory for the read-only BI CLI.
The sample product is **Demo Daily Pack**, barcode `DEMO-001`, priced at KES 1,000.

## Start the demo

Use a demo checkout of both repositories with Python 3.12, Node.js and Docker Compose.
From the inventory repository root:

```bash
python3.12 -m venv .venv-demo
.venv-demo/bin/python -m pip install -r backend/requirements.txt
docker compose -f demo/compose.yml up -d --wait
bash demo/run-branch.sh a reset
bash demo/run-branch.sh b reset
```

Run the following in separate terminals from the inventory repository root:

```bash
bash demo/run-branch.sh a serve
```

```bash
bash demo/run-branch.sh b serve
```

In `inventory-management/frontend`:

```bash
npm ci
VITE_API_URL=http://127.0.0.1:8011/api/v1 \
VITE_WS_URL=ws://127.0.0.1:8011 \
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

In `bf-suma/website`:

```bash
npm ci
VITE_INVENTORY_BASE_URL=http://127.0.0.1:8011/api/v1/inventory \
VITE_INVENTORY_API_KEY=local-demo-catalog \
VITE_SUPABASE_URL=http://127.0.0.1:54321 \
VITE_SUPABASE_ANON_KEY=local-demo-placeholder \
npm run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Open the staff app at `http://127.0.0.1:5173/` and the public catalogue at
`http://127.0.0.1:5174/products`. Sign in as `demo-staff` with
`Stockist-demo-only-2026!`. This local account has the administrator role so
one operator can record payments and fulfil them in the same rehearsal. The
website still uses the Eagle Shop theme and its existing catalogue client.
The placeholder Supabase settings allow the catalogue to start. Website content
editing requires a separate demo Supabase project and configuration. Use the
provided tokens and passwords only on the local demo services.

## Rehearse and verify

From the inventory repository root, run:

```bash
.venv-demo/bin/python demo/check.py
```

This records two fictional PDQ payments through the real staff endpoints,
scans two units per payment, completes both fulfilments, and checks the
catalogue API and BI totals at each step.

| Checkpoint | Branch A units | Branch B units | Branch A receipts | Branch A fulfilled sales | First balance |
|---|---:|---:|---:|---:|---:|
| Opening | 4 | 3 | KES 0 | KES 0 | — |
| First collection | 2 | 3 | KES 3,000 | KES 2,000 | KES 1,000 |
| Second collection | 0 | 3 | KES 5,000 | KES 4,000 | KES 1,000 |

To check BI with the normal CLI, use a separate virtual environment because
the agent and Django backend use different dependency versions:

```bash
python3.12 -m venv .venv-demo-bi
.venv-demo-bi/bin/python -m pip install -e ./bi-agent
export BI_BRANCH_DISCOVERY_URL=http://127.0.0.1:8011/api/v1/
export BI_BRANCH_DISCOVERY_TOKEN=local-demo-bi-a
export BRANCH_A_BI_TOKEN=local-demo-bi-a
export BRANCH_B_BI_TOKEN=local-demo-bi-b
.venv-demo-bi/bin/python -m whatsapp_bi branches
day=$(TZ=Africa/Nairobi date +%F)
.venv-demo-bi/bin/python -m whatsapp_bi revenue --branch "Branch A" --start "$day" --end "$day"
```

The CLI branch directory and receipt check run with the demo credentials.
Natural-language answers and WhatsApp delivery require separate model and
Meta configuration.

## Reset for the next rehearsal

Stop both Django demo processes first so their catalogue caches clear. The two
reset commands clear and reseed the disposable databases on the demo PostgreSQL
port. Restart the Django processes after resetting.

```bash
bash demo/run-branch.sh a reset
bash demo/run-branch.sh b reset
```

With the four apps running, verify the opening quantities and zero receipts
using `.venv-demo/bin/python demo/check.py --opening-only`.
