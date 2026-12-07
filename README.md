# Project Lighthouse

Project Lighthouse is the capstone project. Its application is **Insights Copilot**, a runnable MyBijnessGuru sandbox for Shree Mart. The workspace combines a store-scoped chat panel, reports, and a memory and glossary page. All POS records and outgoing messages are synthetic.

For a walkthrough of the local app, see the [step-by-step user guide](docs/user-guide.md).

## Project structure

```text
LightHouse/
├── app/                 Application package
│   ├── main.py          Web app entry point
│   ├── mcp_servers.py   Analytics, reports, and notifications tools
│   ├── frontend/        React source and assets
│   └── static/          Generated React bundle served by FastAPI
├── data/                SQLite data, checkpoints, and the Qdrant index
├── docs/                User guide and project documentation
├── tests/               Acceptance tests
├── .env                 Local Gemini configuration
└── README.md            Setup and deployment
```

## Run locally

Use Python 3.12 or newer and Node.js 22.12 or newer from the project directory.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix app/frontend ci
npm --prefix app/frontend run build
python -m uvicorn app.main:app --host 127.0.0.1 --port 8766
```

Open <http://127.0.0.1:8766>. Local demo mode opens as Mrs. Rao on the first visit. Use the account picker to switch to a store manager with passcode `demo`. The application seeds a reproducible year of history and starts the three stdio MCP processes on first launch. The sandbox business date is December 1, 2026.

Rebuild the bundle after editing React source. For live reload during development, run `npm --prefix app/frontend run dev` while FastAPI runs on port 8766, then open the Vite URL printed in your terminal.

To enable the hosted query writer, verifier, and analyst, put your key after `GEMINI_API_KEYS=` in the project-root `.env`. Separate multiple keys with commas. The next chat reads the updated file and uses Gemini 3.5 Flash-Lite. Set `LIGHTHOUSE_GEMINI_MODEL` to choose a different compatible model. The query agents receive scoped plans and SQL scaffolds. The analyst receives unlabeled aggregates and verified facts. The demo uses local SDK fixture models when a live model is unavailable. [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)

### Walk through the capstone

1. Ask **Why did margin drop last week?** and reply **Use gross margin**. Open the ranked evidence, close-ledger tie-out, and queries. Edible oil costs, Store B cashier discounts, and a Store C coverage gap are planted.
2. Ask **Break that down by cashier**, then **Only the weekend**. Switch to Ravi Patel and ask for Store C. His dashboard, chat, reports, and inbox are scoped to Store B.
3. As Mrs. Rao, ask for last month's net sales and save it. Open it in Reports and select **Share with accountant**. Approve the preview and open the **Delivery log** to see the mock delivery.
4. Schedule a report and open **Daily watch & digest**. Replay the November 29 close for voids and stock-outs, November 26 for incomplete billing, and the November 30 week start for the digest. Repeat a submission to check deduplication.
5. Open **Memory & glossary**. Publish the alternative sales rule to see affected saved reports flagged. Add a metric named **Profit per bill** with the formula `(net_sales - purchase_cost) / bill_count` and the **INR** result format. Ask for it in chat. The same page shows and deletes your personal copilot memory.

## Request boundaries

- The session contains a signed identity, including user ID, role and store. The API signs per-tool credentials, and each MCP server checks them before executing. Managers can read and save verified reports only in their scope. Owners can schedule work and publish glossary versions. External delivery requires an explicit owner approval.
- The analytics server opens the POS fixture read-only, creates scoped views, applies a SQLite authorizer, binds parameters, and enforces a row limit and time budget. The tie-out compares all underlying totals and the reported metric with the independent close ledger, including GST, units, returns, and both inputs of the discount rate.
- Episodic memory uses Qdrant vector search in local mode. The vectors come from verified query plans, and the index filters by signed identity, metric and store scope. It runs with the Python app and persists under `data/memory_vectors/`. [Memory and retention](docs/memory.md)
- The POS fixture contains 56,319 bill lines from December 1, 2025 through November 30, 2026. It uses integer paise, INR, GST, UPI, card and cash.
- External sends are SQLite mock-outbox entries. Approval is bound to the recipient, report snapshot and delivery key. The notification tool constructs an aggregate-only payload. The owner can separately issue a five-minute customer-column grant with `POST /api/personal-data-grant`. Chat, memory and reports never receive that grant.
- The LangGraph planner delegates SQL drafts and review to separate OpenAI Agents SDK workers. The execution gate checks the complete statement and bindings against the authorized plan, then calls the analytics MCP. The SDK analyst produces the table and narrative; the app checks every returned cell and sentence against the evidence.
- Owners can publish and version arithmetic formulas over approved close-ledger inputs. Formula changes flag old reports and pause their schedules until the report is saved with the new definition.

```mermaid
flowchart LR
    Chat[Chat and reports] --> Graph[LangGraph workflow]
    Graph --> Draft[Query writer]
    Draft --> Verify[Query verifier]
    Verify --> Analytics[Read-only analytics MCP]
    Analytics --> Reconcile[Close-ledger tie-out and analyst]
    Reconcile --> Chat
    Graph --> Reports[Reports MCP]
    Graph --> Approval[Owner approval and checkpoint]
    Approval --> Notifications[Notifications MCP]
    Events[Persisted sandbox events] --> Graph
    Events --> Notifications
```

## Tests and MCP Inspector

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The acceptance suite exercises 15 seeded questions, role and tool restrictions, 20 follow-ups, durable event replay, scheduled runs, glossary changes and the external approval workflow.

Run the single-agent comparison with a working Gemini key using `python -m app.baseline`. It records the agent's proposed plan and the verified workflow's result for any differences. [Recorded live comparison](docs/single-agent-evaluation.json)

Start Inspector and connect the three stdio commands from the project root. The development credential command prints a ten-minute token for the selected fixture account.

```sh
npx @modelcontextprotocol/inspector
python -m app.mcp_servers token --user manager-b
```

| Inspector command | Arguments | Example read tool |
| --- | --- | --- |
| `.venv/bin/python` | `-m app.mcp_servers analytics` | `list_tables` |
| `.venv/bin/python` | `-m app.mcp_servers reports` | `list_reports` |
| `.venv/bin/python` | `-m app.mcp_servers notifications` | `list_notifications` |

Pass the token as the `request` tool argument. Use a fixture credential only for local inspection. The corresponding Streamable HTTP ports are 8101–8103 and all three expose `/mcp`. The Inspector CLI checks returned Store B's analytics catalog, that user's empty saved-report list, and that user's empty outbox. All three returned `isError: false`. [MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector)

## Deployment

The Docker image launches FastAPI and the three Streamable HTTP MCP processes. The browser reaches only the FastAPI public port. Persist `/data` to retain the SQLite checkpoints, reports, glossary, event queue, schedules, proof of deliveries and Qdrant index. Run a single replica with this local storage configuration.

```sh
docker build -t lighthouse .
docker run --rm -p 127.0.0.1:8000:8000 -v lighthouse-data:/data lighthouse
```

`render.yaml` defines a disk-backed Docker web service. A connected Git repository and Render account are required to publish it. This blueprint uses a paid service because Render persistent disks require one. [Render persistent disks](https://render.com/docs/disks)

For public deployment, use production mode, terminate TLS at the platform, and set a random `LIGHTHOUSE_SECRET`, a separate random `LIGHTHOUSE_EVENT_KEY`, and unique account passcodes `LIGHTHOUSE_CODE_RAO`, `LIGHTHOUSE_CODE_MANAGER_A`, `LIGHTHOUSE_CODE_MANAGER_B`, and `LIGHTHOUSE_CODE_MANAGER_C`. The production session uses a Secure, HTTP-only cookie.

The sandbox posts to `/api/sandbox/events` with `X-Sandbox-Key` set to its event key. A persisted worker claims the event, restarts unfinished work after lease expiration, and uses stable keys for the resulting deliveries and scheduled runs.

```json
{"id":"close-2026-11-29-abc","kind":"day_closed","date":"2026-11-29","stores":["A","B","C"]}
```

To run the SDK analyst in Docker, set `LIGHTHOUSE_ANALYSIS_MODEL` to a Gemini model with `GEMINI_API_KEYS` configured, or to an OpenAI model with `OPENAI_API_KEY` configured. Run the API on a Docker host. The default image is `python:3.12-slim`; set `LIGHTHOUSE_SANDBOX_IMAGE` to select another compatible image. The agent runs Python against an aggregate evidence file in a container with networking disabled. The local test suite uses SDK fixture models.

## Design and team deliverables

- [Framework decision](docs/framework-decision.md)
- [Memory and retention](docs/memory.md)
- [Demo and team checklist](docs/demo.md)
