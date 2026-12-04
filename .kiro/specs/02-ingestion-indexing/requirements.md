# 02 Ingestion and indexing: requirements

1. WHEN a user calls `POST /profile/resume` with a PDF, DOCX or text file up to 4 MB, THE SYSTEM SHALL store it at `{user_id}/resume/v{n}/` in S3, increment `resume_version` in `UserProfile`, and start indexing.
2. WHEN a user calls `POST /sessions` with JD text or a file, THE SYSTEM SHALL create a `SessionState` row, store the JD at `{user_id}/jd/{session_id}/`, set `job_title` and `company` when they can be read, and index it.
3. THE SYSTEM SHALL split documents by section (role, project, bullet for resumes; requirements, responsibilities, about for JDs) and attach metadata `user_id`, `session_id` (JD only), `source_type`, `version`.
4. WHEN a new resume version finishes indexing, THE SYSTEM SHALL keep sessions on their current `index_version` and emit a `reindex_ready` event for that user.
5. WHEN more than two resume versions exist for a user, THE SYSTEM SHALL delete the oldest version's chunks and S3 objects.
6. IF a file is unreadable, empty, over the 4 MB size limit or an unsupported type, THEN THE SYSTEM SHALL return a 4xx error with a reason and write nothing.
7. THE SYSTEM SHALL expose one retrieval helper that always filters on `user_id` and `version`, and reject calls missing either.
8. WHEN indexing fails, THE SYSTEM SHALL mark the version `failed`, keep the previous version active, and notify the user.
