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
