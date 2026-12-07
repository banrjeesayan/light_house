# Copilot memory and retention

| Record | Scope and behavior |
| --- | --- |
| Thread context | Keyed by a server-generated thread ID and the signed user, role and store. Retains the last verified plan and result, a small list of recent structured turns and counts of compacted turns. |
| Preferences | Shared across the person's threads within their role and scope. Preferences cover INR, week start, financial year and default stores. |
| Metric definitions | Shared business glossary. The owner publishes a calculation with an effective date and incrementing version. Existing saved reports display the version they used. |
| Episodic cases | SQLite keeps the canonical question, date, plan and verified SQL with bound parameters. Qdrant ranks prior cases by vector similarity within the person's role and stores. Each new request compiles fresh SQL from the current plan. |
| Approval and delivery | An interrupted thread retains the pending approval. The reports workspace retains saved reports, schedules, and mock delivery audit entries as workflow records. |

The application keeps raw chat input in request context for the duration of the run. It persists a structured question shape instead of verbatim prompts. Customer names, phone numbers, email addresses, customer IDs, POS note text, signed session credentials and customer-column grants stay out of copilot memory. The activity audit retains the allowlisted business recipient of a mock delivery.

The local Qdrant collection lives under `data/memory_vectors/`. Its vectors encode the verified grouping, period type, store selection, and query flags. They are generated locally from the structured plan. Each Qdrant query filters by signed user, role, metric and store scope, and SQLite checks the scope again when loading the matching case. Startup indexes existing cases and removes orphaned vectors after an interrupted deletion. [Qdrant local mode](https://github.com/qdrant/qdrant-client#local-mode)

The history compactor retains at most five structured turns together with per-metric counts. The compacted history budget is 1,600 UTF-8 bytes, a conservative bound for tokenizers based on bytes. The last plan retains the selected stores, dates, metric definition, grouping and filters. Long model responses and complete conversation transcripts are kept out of model input. Historical SQLite checkpoints remain until thread deletion so a pending approval can resume.

Use **Memory & glossary → Clear my memory** to delete preferences, episodic cases, their vectors, thread ownership records, and all associated LangGraph checkpoints. Shared metric definitions and application reports, schedules and delivery audits remain available as workflow records. The API provides matching `GET` and `DELETE` operations on `/api/memory`.
