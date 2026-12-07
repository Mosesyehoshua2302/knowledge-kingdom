# 02 Ingestion and indexing: design

Code: `services/ingestion/`, shared retrieval helper in `agents/shared/retrieval.py`.

## Flow

1. API Lambda validates type and size, writes to S3 under the user prefix, updates DynamoDB, returns `202` with the version or `session_id`.
2. An S3 event starts an indexing Lambda: extract text (PDF via Textract or `pypdf`, DOCX via `python-docx`), split into section chunks, write chunk files plus `.metadata.json` sidecars to the Knowledge Base source prefix, call `StartIngestionJob`.
3. The indexing Lambda polls `GetIngestionJob` until the job ends (Bedrock publishes no EventBridge event for knowledge base ingestion jobs). On completion it updates the version status (`indexing`, `ready`, `failed`), pushes a WebSocket event, and starts cleanup. If the job outlasts the Lambda, the message goes back to the queue and retries.
4. A cleanup Lambda runs after each successful resume index: lists versions, deletes all but the newest two (S3 objects, then a re-sync of the data source).

## Chunking

Own section splitter, not default Bedrock chunking, so that `context_pointer` values are stable: `resume:v{n}:experience:{role_idx}:bullet:{i}` and `jd:{session_id}:requirements:{i}`. Chunk ids are the pointers.

## Retrieval helper

`retrieve(user_id, version, query, session_id=None, source_type=None, top_k=8)` builds the metadata filter itself. Agents never call `Retrieve` directly.

## Edge cases

- Same file uploaded twice: still creates a new version; cheap and keeps behaviour simple.
- JD with no company name: `company` is empty and the Profiler decides.
- Resume uploaded while a prior index is running: queue behind it; latest wins.

## Tests

Unit tests for the splitter on sample resumes and JDs, size and type validation, retention (3 versions in, 2 out), and a filter test that a query for user A never returns user B chunks (against a local stub).
