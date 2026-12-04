# Ingestion

Resume and job description upload, section chunking, indexing into the Knowledge Base, and two-version retention (spec 02).

## Flow

1. `handlers.resume_upload` (`POST /profile/resume`) and `handlers.create_session` (`POST /sessions`) check type, size and readability first. A bad file gets a 4xx with a reason and nothing is written. A good one is stored at `{user_id}/resume/v{n}/` or `{user_id}/jd/{session_id}/`, DynamoDB is updated, and the handler returns `202`.
2. The S3 upload fires an EventBridge rule, which puts the event on a queue. `handlers.index_document` reads one message at a time: extract, split, write chunk files with `.metadata.json` sidecars under `chunks/`, start an ingestion job and wait for it.
3. On success a resume version is marked `ready`, becomes `indexed_version` (if newer), the user gets a `reindex_ready` WebSocket event, and the cleanup function is invoked. On failure the version is marked `failed`, `indexed_version` stays on the previous one, and the user gets `index_failed`.
4. `handlers.cleanup` keeps the two newest resume versions, deletes the rest (uploads and chunk files), then starts a re-sync so their vectors go too.

Sessions keep their `index_version` when a new resume version is indexed. New sessions pin the current `indexed_version` (0 if no resume is indexed yet).

## Chunks

Chunk ids are the `context_pointer` values: `resume:v{n}:experience:{role_idx}:bullet:{i}`, `resume:v{n}:projects:{idx}`, `resume:v{n}:skills:{i}`, `jd:{session_id}:requirements:{i}` and so on. Each id maps to one file:

- `resume:v3:experience:0:bullet:1` → `chunks/{user_id}/resume-v3/experience/0/bullet/1.txt`
- `jd:abc:requirements:2` → `chunks/{user_id}/jd-abc/requirements/2.txt`

Sidecar metadata is `user_id`, `source_type`, `version`, `chunk_id`, plus `session_id` for JDs. A session has one JD, so JD chunks are always `version` 1.

Text above the first resume heading (name, contact details) is not indexed.

## Request format

API Gateway passes JSON to Lambda, so files are sent base64 encoded: `{"filename": "cv.pdf", "content_base64": "..."}`. The file limit is 4 MB: Lambda caps a synchronous request at 6 MB and base64 adds a third, so about 4.4 MB is the most that fits. A presigned S3 upload would allow larger files later; it changes the API contract, so it is not part of v1. `POST /sessions` also accepts `{"jd_text": "..."}` and optional `job_title` and `company`, which override what is read from the JD.

## Tests

```sh
python3.11 -m venv services/.venv
services/.venv/bin/pip install -r services/requirements-dev.txt
services/.venv/bin/python -m pytest      # from the repo root
```

S3 and DynamoDB run on moto. Bedrock, Lambda invoke and the WebSocket client are small fakes in `tests/conftest.py`.
