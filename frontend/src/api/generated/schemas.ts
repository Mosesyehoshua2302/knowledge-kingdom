/* eslint-disable */
// Built by scripts/gen-types.mjs from agents/shared/schemas/. Do not edit by hand.
// Run `npm run gen:types` after a schema change.

// flashcard.schema.json
export interface Flashcard {
  card_id: string;
  card_type: "technical" | "behavioral" | "experience" | "company";
  difficulty: "basic" | "intermediate" | "advanced";
  /**
   * One speakable question. The under-40-words limit is checked in code.
   */
  prompt_content: string;
  /**
   * @minItems 3
   * @maxItems 5
   */
  evaluation_criteria:
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string];
  /**
   * Points to the concept, never the answer.
   */
  hint: string;
  hint_used: boolean;
  /**
   * Chunk id of the resume or JD text the card is based on.
   */
  context_pointer: string;
  status: "not_started" | "in_progress" | "cleared" | "failed";
  parent_card_id: string | null;
  /**
   * Optional. Set by Technical card validation.
   */
  validation?: "valid" | "revised" | "replaced" | "backup" | "unverified";
  /**
   * Optional. Pages that back the card, set by Technical card validation.
   */
  sources?: {
    url: string;
    published: string | null;
  }[];
}

// evaluation_result.schema.json
export type EvaluationResult = {
  card_id: string;
  criteria_met: string[];
  criteria_missed: string[];
  outcome: "cleared" | "failed" | "follow_up";
  score: number;
  feedback: string;
  feedback_deferred: boolean;
  follow_up_card: null | Flashcard;
  topics_covered: string[];
};

// cards.schema.json
export interface Cards {
  /**
   * @minItems 1
   */
  cards: [Flashcard, ...Flashcard[]];
}

// gap_analysis.schema.json
export type GapAnalysisOrError = GapAnalysis | Error;

export interface GapAnalysis {
  matched_skills: {
    skill: string;
    evidence: string;
    source: string;
  }[];
  critical_gaps: {
    skill: string;
    importance: "required" | "preferred";
    source: string;
  }[];
  verification_points: {
    claim: string;
    probe_focus: string;
    source: string;
  }[];
  competencies: {
    name: string;
    source: string;
  }[];
  company: string;
  fit_score: number;
  fit_rationale: string;
}
export interface Error {
  error: string;
}

// focus_topics.schema.json
export type FocusTopicList = {
  topic_id: string;
  label: string;
  kind: "gap" | "skill" | "competency" | "claim";
  critical: boolean;
  /**
   * @minItems 1
   */
  sources: [string, ...string[]];
}[];

export interface FocusTopics {
  technical: FocusTopicList;
  behavioral: FocusTopicList;
  experience: FocusTopicList;
}

// grade.schema.json
export type Score = number | null;

/**
 * A GradingHistory item without its keys (user_id, graded_at).
 */
export interface Grade {
  session_id: string;
  mode: "learning" | "grill";
  readiness_score: Score;
  domain_scores: {
    technical: Score;
    behavioral: Score;
    experience: Score;
    company: Score;
  };
  rationale: string;
  improvement_plan: {
    /**
     * @maxItems 3
     */
    weaknesses: {
      domain: "technical" | "behavioral" | "experience" | "company";
      weakness: string;
      practice: string;
      retry_card_ids: string[];
    }[];
  };
  comparison: {
    previous_count: number;
    change: "first_grade" | "improved" | "declined" | "unchanged";
    delta: number | null;
    summary: string;
  };
  deferred_feedback: {
    card_id: string;
    domain: "technical" | "behavioral" | "experience" | "company";
    feedback: string;
  }[];
}
