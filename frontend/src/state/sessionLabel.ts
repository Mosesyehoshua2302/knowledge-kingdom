import type { SessionSummary } from "../api/types";

/** What a session is called: the name the user gave it, else "job title at company". */
export function sessionLabel(s: SessionSummary): string {
  const named = s.title?.trim();
  if (named) return named;
  const title = s.job_title || "Untitled role";
  return s.company ? `${title} at ${s.company}` : title;
}
