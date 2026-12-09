import {
  TABS,
  TAB_LABELS,
  type GradePayload as Grade,
  type TrendPoint,
} from "../api/types";
import { useApp } from "../state/StoreContext";
import type { GradingState } from "../state/store";

/** The readiness debrief: score, areas, plan, trend and (Grill only) the feedback that was held back. */
export function Results() {
  const grading = useApp((s) => s.grading);
  const start = useApp((s) => s.startGrading);
  const reload = useApp((s) => s.loadGrades);
  const busy = grading.status === "grading";
  const stalled = grading.status === "stalled";

  return (
    <div className="results">
      <h2 className="page-title">Results</h2>
      <p className="results-intro">
        When you have practiced, get a readiness score and a plan for what to
        work on next. You can grade again at any time.
      </p>
      <div className="button-row">
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => void start()}
          disabled={busy}
        >
          {busy
            ? "Grading…"
            : grading.grade
              ? "Grade again"
              : "Get my readiness score"}
        </button>
        {stalled ? (
          <button type="button" className="btn" onClick={() => void reload()}>
            Check again
          </button>
        ) : null}
      </div>
      <p role="status" className="results-status">
        {statusText(grading)}
      </p>
      {grading.status === "failed" && grading.message ? (
        <p role="alert" className="error-text">
          {grading.message}
        </p>
      ) : null}
      {grading.grade ? (
        <GradeView grade={grading.grade} trend={grading.trend} />
      ) : null}
    </div>
  );
}

function statusText(g: GradingState): string {
  if (g.status === "grading")
    return "Grading your session. This usually takes under a minute, and you can keep practicing meanwhile.";
  if (g.status === "complete") return "Your results are ready.";
  if (g.status === "failed" && g.grade) return "Showing your last results.";
  if (g.status === "stalled")
    return g.grade
      ? `${g.message ?? ""} Showing your last results meanwhile.`.trim()
      : (g.message ?? "");
  return "";
}

function GradeView({ grade, trend }: { grade: Grade; trend: TrendPoint[] }) {
  return (
    <div className="grade">
      <section className="grade-score" aria-labelledby="score-heading">
        <h3 id="score-heading">Readiness score</h3>
        <ScoreDial score={grade.readiness_score} />
        <div className="grade-summary">
          <p className="comparison">{comparisonText(grade.comparison)}</p>
          <p>{grade.rationale}</p>
        </div>
      </section>
      <Domains scores={grade.domain_scores} />
      <Plan grade={grade} />
      <Trend points={trend} />
      {grade.deferred_feedback.length > 0 ? (
        <Deferred items={grade.deferred_feedback} />
      ) : null}
    </div>
  );
}

const DIAL_RADIUS = 52;
const DIAL_LENGTH = 2 * Math.PI * DIAL_RADIUS;

function ScoreDial({ score }: { score: number | null }) {
  if (score === null) {
    return (
      <p className="dial-empty">
        No score yet. You have not answered any cards in this session, so there
        is nothing to grade. Answer a few cards and grade again.
      </p>
    );
  }
  const filled = (Math.max(0, Math.min(100, score)) / 100) * DIAL_LENGTH;
  return (
    <div className="dial">
      <svg
        viewBox="0 0 120 120"
        width="160"
        height="160"
        aria-hidden="true"
        focusable="false"
      >
        <circle className="dial-track" cx="60" cy="60" r={DIAL_RADIUS} />
        <circle
          className="dial-value"
          cx="60"
          cy="60"
          r={DIAL_RADIUS}
          strokeDasharray={`${filled} ${DIAL_LENGTH}`}
          transform="rotate(-90 60 60)"
        />
      </svg>
      <p className="dial-text">
        <span className="dial-number">{score}</span>
        <span className="dial-unit">out of 100</span>
      </p>
    </div>
  );
}

function comparisonText(c: Grade["comparison"]): string {
  if (c.change === "first_grade" || c.delta === null) {
    return c.previous_count === 0
      ? "This is your first grade."
      : "There is no earlier score to compare this one with.";
  }
  const points = Math.abs(c.delta) === 1 ? "point" : "points";
  if (c.change === "improved")
    return `Up ${c.delta} ${points} from your last grade.`;
  if (c.change === "declined")
    return `Down ${Math.abs(c.delta)} ${points} from your last grade.`;
  return "The same as your last grade.";
}

function Domains({ scores }: { scores: Grade["domain_scores"] }) {
  return (
    <section className="grade-section" aria-labelledby="domains-heading">
      <h3 id="domains-heading">By area</h3>
      <ul className="domain-list">
        {TABS.map((tab) => {
          const value = scores[tab];
          return (
            <li key={tab} className="domain">
              <span className={`domain-name tag tag-${tab}`}>{TAB_LABELS[tab]}</span>
              <span className="progress-track domain-bar" aria-hidden="true">
                <span
                  className="progress-fill"
                  style={{ transform: `scaleX(${(value ?? 0) / 100})` }}
                />
              </span>
              <span className="domain-value">
                {value === null ? "Not answered yet" : `${value} out of 100`}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Plan({ grade }: { grade: Grade }) {
  const tabs = useApp((s) => s.tabs);
  const retry = useApp((s) => s.retryCard);
  const weaknesses = grade.improvement_plan.weaknesses;
  const promptOf = (id: string) =>
    TABS.flatMap((t) => tabs[t].cards).find((c) => c.card_id === id)
      ?.prompt_content ?? null;

  return (
    <section className="grade-section" aria-labelledby="plan-heading">
      <h3 id="plan-heading">Improvement plan</h3>
      {weaknesses.length === 0 ? (
        <p>Nothing stands out yet. Keep practicing and grade again.</p>
      ) : (
        <ol className="plan">
          {weaknesses.map((w, i) => (
            <li key={`${w.domain}-${i}`} className={`plan-item box-${w.domain}`}>
              <p className={`plan-domain tag tag-${w.domain}`}>{TAB_LABELS[w.domain]}</p>
              <h4>{w.weakness}</h4>
              <p>{w.practice}</p>
              {w.retry_card_ids.length > 0 ? (
                <ul
                  className="retry-list"
                  aria-label={`Cards to retry for ${w.weakness}`}
                >
                  {w.retry_card_ids.map((id) => {
                    const prompt = promptOf(id);
                    return (
                      <li key={id}>
                        <button
                          type="button"
                          className="btn"
                          onClick={() => retry(id, w.domain)}
                          /* The name starts with the visible text and says which card it opens. */
                          aria-label={`Retry card: ${prompt ?? `a card in the ${TAB_LABELS[w.domain]} tab`}`}
                        >
                          Retry card
                        </button>
                        {prompt ? (
                          <span className="retry-prompt">{prompt}</span>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              ) : null}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

const W = 320;
const H = 140;
const PAD = 16;

function formatDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
      });
}

function Trend({ points }: { points: TrendPoint[] }) {
  if (points.length === 0) return null;
  const scored = points
    .map((p, i) => ({ ...p, i }))
    .filter((p) => p.readiness_score !== null);
  const x = (i: number) =>
    points.length === 1
      ? W / 2
      : PAD + (i * (W - 2 * PAD)) / (points.length - 1);
  const y = (score: number) => H - PAD - (score / 100) * (H - 2 * PAD);
  const line = scored
    .map((p) => `${x(p.i)},${y(p.readiness_score as number)}`)
    .join(" ");

  return (
    <section className="grade-section" aria-labelledby="trend-heading">
      <h3 id="trend-heading">Readiness over time</h3>
      <svg
        className="trend"
        viewBox={`0 0 ${W} ${H}`}
        aria-hidden="true"
        focusable="false"
      >
        <line
          className="trend-axis"
          x1={PAD}
          x2={W - PAD}
          y1={H - PAD}
          y2={H - PAD}
        />
        <line
          className="trend-guide"
          x1={PAD}
          x2={W - PAD}
          y1={y(50)}
          y2={y(50)}
        />
        {scored.length > 1 ? (
          <polyline className="trend-line" points={line} />
        ) : null}
        {scored.map((p) => (
          <circle
            key={p.graded_at}
            className="trend-point"
            cx={x(p.i)}
            cy={y(p.readiness_score as number)}
            r="4.5"
          />
        ))}
      </svg>
      <p className="muted">
        {points.length === 1
          ? "One grade so far. Grade again after more practice to see how you are moving."
          : `Your last ${points.length} grades, oldest first.`}
      </p>
      <table className="sr-only">
        <caption>Readiness score by grade, oldest first</caption>
        <thead>
          <tr>
            <th scope="col">Graded</th>
            <th scope="col">Readiness score</th>
          </tr>
        </thead>
        <tbody>
          {points.map((p) => (
            <tr key={p.graded_at}>
              <td>{formatDate(p.graded_at)}</td>
              <td>
                {p.readiness_score === null ? "No score" : p.readiness_score}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Deferred({ items }: { items: Grade["deferred_feedback"] }) {
  const tabs = useApp((s) => s.tabs);
  const promptOf = (id: string) =>
    TABS.flatMap((t) => tabs[t].cards).find((c) => c.card_id === id)
      ?.prompt_content ?? null;
  return (
    <section className="grade-section" aria-labelledby="deferred-heading">
      <h3 id="deferred-heading">Deferred feedback</h3>
      <p className="muted">
        In Grill mode we held this back while you practiced. Here it is, card by
        card.
      </p>
      <ul className="deferred">
        {items.map((f) => (
          <li key={f.card_id} className={`deferred-item box-${f.domain}`}>
            <p className={`plan-domain tag tag-${f.domain}`}>{TAB_LABELS[f.domain]}</p>
            {promptOf(f.card_id) ? (
              <p className="deferred-prompt">{promptOf(f.card_id)}</p>
            ) : null}
            <p>
              {f.feedback}
              {f.truncated ? (
                <>
                  {"… "}
                  <span className="deferred-cut">Shortened</span>
                </>
              ) : null}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
