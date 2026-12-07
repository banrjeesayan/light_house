# Project Lighthouse · Insights Copilot

Insights Copilot is a retail analytics workspace built for the MyBijnessGuru capstone. Store owners and managers can ask questions about sales and margins, inspect the SQL and close-ledger evidence behind each answer, and save reports for later. The demo uses synthetic point-of-sale data and mock deliveries for Shree Mart's three stores.

[Quick start](#quick-start) · [Try the demo](#try-the-demo) · [Architecture](#architecture) · [MCP servers](#mcp-servers) · [Repository structure](#repository-structure) · [Deployment](#deployment)

## What you can do

| Workspace | What to use it for |
| --- | --- |
| **Overview** | Check net sales, gross margin, bill volume, returns, and store-level close findings. |
| **Insights Copilot** | Compare periods, break results down by cashier or product, and ask follow-up questions in the same thread. Expand an answer to see the metric definition, verified SQL and parameters, and reconciliation with the close ledger. |
| **Reports** | Save verified answers, review scheduled runs and daily watch findings, and inspect mock deliveries. Owners can schedule reports and approve sharing with the sandbox accountant. |
| **Memory & glossary** | Manage personal preferences and past cases. Owners can publish versioned metric definitions and formulas. |

Mrs. Rao, the owner, can analyze all three stores. Managers can analyze their assigned store and save and view their own verified reports. Anika Shah manages Store A, Ravi Patel manages Store B, and Meera Iyer manages Store C.

## Quick start

Use **Python 3.12** and **Node.js 22.12 or newer**. Run these commands from the repository root on a fresh checkout. If you already have a working virtual environment, activate it and start at the package install command.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix app/frontend ci
npm --prefix app/frontend run build
python -m uvicorn app.main:app --host 127.0.0.1 --port 8766
```

Open <http://127.0.0.1:8766>. On first launch, the app generates the SQLite fixture and starts the three local MCP servers. The demo opens as Mrs. Rao. Use the account picker in the sidebar and the passcode `demo` to switch users.

The fixture contains **56,319 synthetic bill lines** from December 1, 2025 through November 30, 2026. It includes sales, returns, discounts, voids, GST and stock snapshots. The sandbox business date is **December 1, 2026**, which anchors relative dates such as “last week.”

For live frontend changes, keep FastAPI running on port 8766 and run `npm --prefix app/frontend run dev` in another terminal. Open the URL Vite prints. To update the UI served by FastAPI, rerun the build command.

### Optional Gemini setup

The local demo runs with built-in fixture models and needs no API key. To use hosted Gemini for the SQL writer, verifier, and analyst, add this to a project-root `.env` file using your own key.

```dotenv
GEMINI_API_KEYS=your_gemini_api_key
```

The app reads the file on the next request. Separate multiple keys with commas. The configured default is `gemini-3.5-flash-lite`. Set `LIGHTHOUSE_GEMINI_MODEL` to use another compatible Gemini model. The query workers receive scoped plans and SQL details. The analyst receives unlabeled aggregates and verified facts. Expand **Metric definition** in a chat answer and check **Analysis worker** to see whether the answer used Gemini or the local SDK fixture. The fixture also handles requests when the hosted model is unavailable. [Gemini API compatibility](https://ai.google.dev/gemini-api/docs/openai)

## Try the demo

1. **Investigate a margin drop.** Ask “Why did margin drop last week?” and reply “Use gross margin” when asked to clarify. Open **Ranked evidence** for the edible-oil cost increase and Store B cashier discounts, then check **Tie-out** for the Store C coverage gap.
2. **Drill down and check store access.** In the same chat, ask “Break that down by cashier,” then “Only the weekend.” Switch to Ravi Patel and ask “Show sales at Store C last week.” His account is scoped to Store B.
3. **Save and share a report.** Switch back to Mrs. Rao, ask “Show net sales last month,” and select **Save report**. Open it in **Reports**, select **Share with accountant**, approve the preview, and check the **Delivery log**.
4. **Replay an event.** Schedule a saved report before replaying a matching event in **Reports → Daily watch & digest**. Use **26 Nov close** for incomplete billing, **29 Nov close** for the daily watch, or **30 Nov week start** for the weekly owner digest. Replaying the same event again reuses its queue record.
5. **Try the glossary.** In **Memory & glossary**, add **Profit per bill** with the formula `(net_sales - purchase_cost) / bill_count` and select **INR**. Ask for it in chat and inspect the definition and tie-out.

[Step-by-step user guide](docs/user-guide.md)

## Architecture

FastAPI serves the React workspace. LangGraph coordinates planning, analytics, follow-up context, and approvals. The OpenAI Agents SDK runs the query writer, query verifier, and analyst. FastAPI and the workflows use a shared MCP client to call the three tool servers.

```mermaid
flowchart TD
    UI["React workspace"] --> API["FastAPI"]
    API --> Graph["LangGraph copilot"]
    API --> Gateway["MCP client"]
    API -->|"Queues events"| Workflow[("SQLite workflow data")]
    Workflow -->|"Queued events"| Worker["Sandbox event worker"]
    Worker -->|"Runs scheduled and weekly analytics"| Graph
    Worker -->|"Runs watch queries and sends notes"| Gateway

    Graph --> Agents["Agents SDK writer, verifier, and analyst"]
    Graph -->|"Saves thread state and approvals"| Threads[("SQLite checkpoints")]
    Graph -->|"Stores verified cases"| Workflow
    Graph -->|"Finds similar verified plans"| Qdrant[("Local Qdrant index")]
    Graph --> Gateway

    Gateway --> Analytics["Analytics MCP"]
    Gateway --> Reports["Reports MCP"]
    Gateway --> Notifications["Notifications MCP"]
    Analytics --> POS[("SQLite POS fixture and close ledger")]
    Reports --> Workflow
    Notifications --> Workflow
```

### How a chat answer is produced

```mermaid
sequenceDiagram
    actor User as Store owner or manager
    participant API as React and FastAPI
    participant Graph as LangGraph
    participant SDK as Agents SDK workers
    participant MCP as Analytics MCP

    User->>API: Ask about last week's gross margin
    API->>Graph: Send question with the signed-in identity
    Graph->>Graph: Resolve metric, dates, stores, and follow-up context
    Graph->>SDK: Draft and review parameterized SQL
    SDK-->>Graph: Return query drafts and review verdicts
    Graph->>Graph: Check statements and bindings against the plan
    Graph->>MCP: Execute checked queries in parallel with signed credentials
    MCP-->>Graph: Return store-scoped results and close-ledger totals
    Graph->>Graph: Reconcile totals and rank contributing factors
    Graph->>SDK: Format the checked aggregates and facts
    SDK-->>Graph: Return a table and explanation
    Graph-->>API: Return the checked answer, tie-out, and SQL
    API-->>User: Show the result and its evidence
```

- **Planning and execution.** The planner asks for clarification when a metric or period is ambiguous. The app checks complete SQL statements and bindings against the authorized plan and uses checked templates for rejected drafts. The analytics server opens the fixture read-only and applies scoped views, a SQLite authorizer, and a 200-row cap.
- **Evidence and coverage.** The worker reconciles the metric and its inputs against independently recorded close totals. The answer flags missing or conflicting data, and the app validates the analyst's table and explanation against the calculated evidence.
- **Memory and metric versions.** SQLite stores thread state, preferences, and verified cases. Local Qdrant searches plan vectors within the caller's signed identity, metric, and store scope. Publishing a new metric definition flags affected saved reports and pauses their scheduled runs. To schedule the updated metric, save a fresh report and schedule it. [Memory and retention](docs/memory.md)
- **Approval and event replay.** Sharing pauses the graph at a SQLite checkpoint while the owner reviews the recipient and report. Approval binds the recipient, snapshot, and delivery key. The event worker uses a durable queue and stable keys so replays reuse the same notes and run records.

[Framework decision](docs/framework-decision.md)

## MCP servers

**Model Context Protocol (MCP)** gives the app a common interface for discovering and calling tools. Lighthouse's FastAPI backend runs an MCP client and attaches a signed `request` credential to each tool call. The server validates the caller's identity and enforces its own role, store, and approval rules.

| Server | Tools | Scope |
| --- | --- | --- |
| **Analytics** | `list_tables`, `describe_table`, `run_query` | Read-only access to store-scoped views for sales, close totals, inventory, supplier costs, and staff. |
| **Reports** | `list_reports`, `save_report`, `schedule_report`, `cancel_schedule`, `mark_old_definition`, `update_definition` | Users can list and save their own verified reports. Scheduling and definition changes require the owner. |
| **Notifications** | `list_notifications`, `send_notification` | Lists scoped inbox entries and records approved mock deliveries. Accountant shares contain aggregate evidence and exclude customer records. |

Analytics exposes customer columns only when the owner presents a separate five-minute grant. The regular chat, memory, and report workflows use the standard scoped views.

Local development uses **stdio** subprocesses. Docker starts the same servers with **Streamable HTTP**, bound to loopback on ports **8101** (analytics), **8102** (reports), and **8103** (notifications). Each uses the `/mcp` path. The browser talks to FastAPI.

### Inspect the tools locally

From the repository root, launch MCP Inspector and use a second terminal to create a ten-minute fixture credential for Ravi Patel. Check the Inspector docs for its Node.js requirements. [MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector)

```sh
npx @modelcontextprotocol/inspector
```

```sh
.venv/bin/python -m app.mcp_servers token --user manager-b
```

In Inspector, select **STDIO** and set the command to the absolute path to your virtual environment's Python executable, such as `.venv/bin/python` resolved from the repository root. Try these arguments and read tools.

| Arguments | Tool | Expected scope |
| --- | --- | --- |
| `-m app.mcp_servers analytics` | `list_tables` | The analytics catalog and `stores: ["B"]`. |
| `-m app.mcp_servers reports` | `list_reports` | Reports saved by Ravi Patel. |
| `-m app.mcp_servers notifications` | `list_notifications` | Ravi Patel's notification inbox. |

Paste the generated token into the tool's **request** argument. Use this credential command for the local sandbox.

## Repository structure

```text
LightHouse/
├── app/
│   ├── frontend/         React and Vite workspace
│   ├── main.py           FastAPI routes, sessions, and chat streaming
│   ├── graph.py          LangGraph routing, analytics fan-out, and approvals
│   ├── planning.py       Metric, date, and store resolution
│   ├── queries.py        Parameterized SQL and execution checks
│   ├── query_agents.py   SQL writer and verifier
│   ├── worker.py         Reconciliation, ranked evidence, and analyst
│   ├── agents_runtime.py Gemini and local fixture model adapters
│   ├── mcp_servers.py    Three MCP tool servers and the client gateway
│   ├── analytics.py      Scoped, read-only SQLite access
│   ├── metrics.py        Metric definitions and formula evaluation
│   ├── events.py         Daily watch, weekly digest, and scheduled runs
│   ├── storage.py        Workflow storage and mock delivery records
│   ├── memory.py         Thread context, preferences, and past cases
│   ├── vector_memory.py  Local Qdrant indexing and retrieval
│   ├── seed.py           Synthetic POS and close-ledger data
│   ├── settings.py       Demo accounts, signed credentials, and store scope
│   ├── baseline.py       Single-agent comparison
│   └── deploy.py         Docker process supervisor
├── docs/                 User guide, design notes, and demo materials
├── tests/                Analytics, workflow, memory, and model tests
├── requirements.txt      Python runtime dependencies
├── requirements-dev.txt  Test dependencies
├── Dockerfile            Container build
└── render.yaml           Render service and disk configuration
```

The frontend build generates `app/static/`. Local runtime files live under `data/` by default. `sandbox.sqlite` contains the fixture, `threads.sqlite` holds LangGraph checkpoints, `workflow.sqlite` holds application records, and `memory_vectors/` holds the Qdrant index.

## Tests and evaluation

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The suite covers 15 seeded questions, 20 follow-ups, store isolation, SQL verification, reconciliation, event replay, report sharing, and memory and glossary updates. To rerun the single-agent comparison against the verified workflow, configure Gemini and run `python -m app.baseline`. [Recorded comparison](docs/single-agent-evaluation.json)

## Deployment

Run the local Docker demo with a named volume for runtime data.

```sh
docker build -t lighthouse .
docker run --rm -p 127.0.0.1:8000:8000 -v lighthouse-data:/data lighthouse
```

Open <http://127.0.0.1:8000>. The image runs FastAPI and the three private MCP servers. Persist `/data` and use one replica with this local SQLite and Qdrant configuration. The readiness endpoint is `GET /api/health`.

For a public deployment, use TLS and set `LIGHTHOUSE_MODE=production`. Configure separate random values of at least 32 characters for `LIGHTHOUSE_SECRET` and `LIGHTHOUSE_EVENT_KEY`, and distinct passcodes of at least 12 characters for `LIGHTHOUSE_CODE_RAO`, `LIGHTHOUSE_CODE_MANAGER_A`, `LIGHTHOUSE_CODE_MANAGER_B`, and `LIGHTHOUSE_CODE_MANAGER_C`. Production session cookies are Secure and HTTP-only. The Render blueprint configures a paid disk-backed web service. [Blueprint](render.yaml) · [Render persistent disks](https://render.com/docs/disks)

The sandbox accepts `day_closed` and `week_started` events at `POST /api/sandbox/events` with the configured event key in the `X-Sandbox-Key` header. The worker claims events from a persisted queue and can retry unfinished work after its lease expires. A day-close request uses this JSON body.

```json
{
  "id": "close-2026-11-29-abc",
  "kind": "day_closed",
  "date": "2026-11-29",
  "stores": ["A", "B", "C"]
}
```

For the optional Docker-backed analyst, run the API with access to a Docker daemon and set `LIGHTHOUSE_ANALYSIS_MODEL` to a Gemini model with `GEMINI_API_KEYS`, or an OpenAI model with `OPENAI_API_KEY`. The analyst tool computes over an aggregate evidence file inside a container with networking disabled. The default sandbox image is `python:3.12-slim`. Set `LIGHTHOUSE_SANDBOX_IMAGE` to override it.

[Demo and team checklist](docs/demo.md)
