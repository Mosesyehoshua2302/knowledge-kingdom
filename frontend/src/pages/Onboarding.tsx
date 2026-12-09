import { useId, useState, type FormEvent } from "react";
import { checkDocument, type Api } from "../api/client";
import { useAppStore } from "../state/StoreContext";
import { messageOf } from "../state/store";

interface Props {
  api: Api;
  /** A stored flag per user. There is no route to ask whether a resume exists. */
  resumeOnFile: boolean;
  hasSessions: boolean;
  onResumeUploaded: () => void;
  onCancel?: () => void;
}

export function Onboarding({ api, resumeOnFile, hasSessions, onResumeUploaded, onCancel }: Props) {
  const store = useAppStore();
  const ids = { resume: useId(), jdText: useId(), jdFile: useId(), title: useId(), company: useId() };

  const [resumeError, setResumeError] = useState<string | null>(null);
  const [resumeBusy, setResumeBusy] = useState(false);
  const [resumeNote, setResumeNote] = useState<string | null>(null);
  const [replacing, setReplacing] = useState(false);

  const [jdText, setJdText] = useState("");
  const [jdFile, setJdFile] = useState<File | null>(null);
  const [jobTitle, setJobTitle] = useState("");
  const [company, setCompany] = useState("");
  const [jdError, setJdError] = useState<string | null>(null);
  const [jdBusy, setJdBusy] = useState(false);

  async function uploadResume(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const file = new FormData(e.currentTarget).get("resume");
    if (!(file instanceof File) || !file.name) return setResumeError("Choose your resume first.");
    const problem = checkDocument(file);
    if (problem) return setResumeError(problem);
    setResumeBusy(true);
    setResumeError(null);
    try {
      await api.uploadResume(file);
      setResumeNote("Resume uploaded. We are indexing it now.");
      setReplacing(false);
      onResumeUploaded();
    } catch (err) {
      setResumeError(messageOf(err, "The resume could not be uploaded."));
    } finally {
      setResumeBusy(false);
    }
  }

  async function createSession(e: FormEvent) {
    e.preventDefault();
    if (!jdText.trim() && !jdFile) return setJdError("Paste the job description or choose a file.");
    if (jdFile) {
      const problem = checkDocument(jdFile);
      if (problem) return setJdError(problem);
    }
    setJdBusy(true);
    setJdError(null);
    try {
      await store.getState().createSession(jdFile ? { file: jdFile } : { text: jdText }, { jobTitle, company });
    } catch (err) {
      setJdError(messageOf(err, "The session could not be created."));
      setJdBusy(false);
    }
  }

  const showResumeForm = !resumeOnFile || replacing;
  const canCreate = resumeOnFile || hasSessions;

  return (
    <div className="onboarding">
      <h2 className={hasSessions ? "page-title" : "page-title display"}>Start a practice session</h2>

      <section aria-labelledby="resume-heading" className="panel">
        <h3 id="resume-heading">1. Your resume</h3>
        {showResumeForm ? (
          <form onSubmit={(e) => void uploadResume(e)} noValidate>
            <p className="muted">PDF, DOCX or TXT, up to 4 MB. You only need to do this once. Upload again to replace it.</p>
            <div className="field">
              <label htmlFor={ids.resume}>Resume file</label>
              <input id={ids.resume} name="resume" type="file" accept=".pdf,.docx,.txt" aria-describedby={resumeError ? `${ids.resume}-error` : undefined} />
            </div>
            {resumeError ? (
              <p id={`${ids.resume}-error`} className="error-text" role="alert">
                {resumeError}
              </p>
            ) : null}
            <button type="submit" className="btn btn-primary" disabled={resumeBusy}>
              {resumeBusy ? "Uploading…" : "Upload resume"}
            </button>
          </form>
        ) : (
          <div>
            <p role="status">{resumeNote ?? "Your resume is on file."}</p>
            <button type="button" className="btn" onClick={() => setReplacing(true)}>
              Replace resume
            </button>
          </div>
        )}
      </section>

      <section aria-labelledby="jd-heading" className="panel">
        <h3 id="jd-heading">2. The job description</h3>
        <form onSubmit={(e) => void createSession(e)} noValidate>
          <div className="field">
            <label htmlFor={ids.jdText}>Paste the job description</label>
            <textarea id={ids.jdText} rows={8} value={jdText} onChange={(e) => setJdText(e.target.value)} disabled={!!jdFile} />
          </div>
          <div className="field">
            <label htmlFor={ids.jdFile}>Or upload it as a file</label>
            <input id={ids.jdFile} type="file" accept=".pdf,.docx,.txt" onChange={(e) => setJdFile(e.target.files?.[0] ?? null)} />
          </div>
          <div className="field-row">
            <div className="field">
              <label htmlFor={ids.title}>Job title (optional)</label>
              <input id={ids.title} type="text" value={jobTitle} onChange={(e) => setJobTitle(e.target.value)} maxLength={200} />
            </div>
            <div className="field">
              <label htmlFor={ids.company}>Company (optional)</label>
              <input id={ids.company} type="text" value={company} onChange={(e) => setCompany(e.target.value)} maxLength={200} />
            </div>
          </div>
          {!canCreate ? <p className="muted">Upload your resume first, then start the session.</p> : null}
          {jdError ? (
            <p className="error-text" role="alert">
              {jdError}
            </p>
          ) : null}
          <div className="button-row">
            <button type="submit" className="btn btn-primary" disabled={jdBusy || !canCreate}>
              {jdBusy ? "Creating…" : "Start session"}
            </button>
            {onCancel ? (
              <button type="button" className="btn" onClick={onCancel}>
                Cancel
              </button>
            ) : null}
          </div>
        </form>
      </section>
    </div>
  );
}
