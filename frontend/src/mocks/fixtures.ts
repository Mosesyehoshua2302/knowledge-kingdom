// Fixture data for the mock API. It is only used by `npm run dev:mock` and the Playwright flows.
import type {
  Difficulty,
  FocusTab,
  FocusTopic,
  Grade,
  Mode,
  Tab,
  TabStatus,
} from "../api/types";

export interface FixtureCard {
  card_id: string;
  card_type: Tab;
  difficulty: Difficulty;
  prompt_content: string;
  hint: string;
  /** The answer key. The mock API keeps it server side, like the real one, so a test can check it never shows up. */
  evaluation_criteria: string[];
  parent_card_id: string | null;
}

const card = (
  id: string,
  type: Tab,
  difficulty: Difficulty,
  prompt: string,
  hint: string,
  criteria: string[],
): FixtureCard => ({
  card_id: id,
  card_type: type,
  difficulty,
  prompt_content: prompt,
  hint,
  evaluation_criteria: criteria,
  parent_card_id: null,
});

export const FIXTURE_CARDS: Record<Tab, FixtureCard[]> = {
  technical: [
    card(
      "tech-0001",
      "technical",
      "intermediate",
      "How would you make a payment API safe to retry?",
      "Think about what the client can send with each request.",
      [
        "SECRET-CRITERION idempotency key on each request",
        "SECRET-CRITERION store the first result and return it again",
        "SECRET-CRITERION expire stored keys",
      ],
    ),
    card(
      "tech-0002",
      "technical",
      "intermediate",
      "What happens to a Kafka consumer group when one consumer dies?",
      "Think about who owns each partition.",
      [
        "SECRET-CRITERION rebalance of partitions",
        "SECRET-CRITERION committed offsets decide where work resumes",
        "SECRET-CRITERION duplicate processing is possible",
      ],
    ),
    card(
      "tech-0003",
      "technical",
      "advanced",
      "How do you find the cause of a p99 latency spike?",
      "Start from the shape of the data, not the code.",
      [
        "SECRET-CRITERION compare percentiles across services",
        "SECRET-CRITERION follow a slow trace end to end",
        "SECRET-CRITERION check saturation before code",
      ],
    ),
  ],
  behavioral: [
    card(
      "beh-0001",
      "behavioral",
      "intermediate",
      "Tell me about a time you disagreed with your lead.",
      "Pick a real example with a clear outcome.",
      [
        "SECRET-CRITERION situation and task",
        "SECRET-CRITERION specific action you took",
        "SECRET-CRITERION measurable result",
      ],
    ),
    card(
      "beh-0002",
      "behavioral",
      "intermediate",
      "Describe a project that missed its deadline.",
      "Focus on what you changed afterward.",
      [
        "SECRET-CRITERION cause named without blame",
        "SECRET-CRITERION recovery steps",
        "SECRET-CRITERION lesson applied later",
      ],
    ),
  ],
  experience: [
    card(
      "exp-0001",
      "experience",
      "intermediate",
      "Your resume says you cut batch time by 40 percent. How?",
      "Walk through the before and after.",
      [
        "SECRET-CRITERION baseline measurement",
        "SECRET-CRITERION the change you made",
        "SECRET-CRITERION how you verified the gain",
      ],
    ),
    card(
      "exp-0002",
      "experience",
      "basic",
      "What was your part in the 2023 data migration?",
      "Say what you owned, not the team.",
      [
        "SECRET-CRITERION your role",
        "SECRET-CRITERION the hardest decision",
        "SECRET-CRITERION the outcome",
      ],
    ),
  ],
  company: [
    card(
      "co-0001",
      "company",
      "basic",
      "What do you know about our main product?",
      "Start with who uses it.",
      [
        "SECRET-CRITERION the customers",
        "SECRET-CRITERION the problem it solves",
        "SECRET-CRITERION a recent change",
      ],
    ),
  ],
};

export const FOLLOW_UP: FixtureCard = {
  ...card(
    "tech-0001-f1",
    "technical",
    "intermediate",
    "What would you do when the stored key is missing?",
    "Think about the first request.",
    [
      "SECRET-CRITERION treat it as new",
      "SECRET-CRITERION guard with a lock",
      "SECRET-CRITERION bound the retry window",
    ],
  ),
  parent_card_id: "tech-0001",
};

export interface FixtureSession {
  session_id: string;
  job_title: string;
  company: string;
  /** A name the user gave the session. */
  title?: string;
  last_active_at: string;
  mode: Mode;
  tab_status: Record<Tab, TabStatus | null>;
}

const all = (status: TabStatus | null): Record<Tab, TabStatus | null> => ({
  technical: status,
  behavioral: status,
  experience: status,
  company: status,
});

export const FIXTURE_SESSIONS: FixtureSession[] = [
  {
    session_id: "s-learning",
    job_title: "Senior Backend Engineer",
    company: "Acme",
    last_active_at: "2026-03-03T10:00:00Z",
    mode: "learning",
    tab_status: all("ready"),
  },
  {
    session_id: "s-grill",
    job_title: "Data Engineer",
    company: "Globex",
    last_active_at: "2026-03-02T10:00:00Z",
    mode: "grill",
    tab_status: all("ready"),
  },
  {
    session_id: "s-mixed",
    job_title: "Platform Engineer",
    company: "Initech",
    last_active_at: "2026-03-01T10:00:00Z",
    mode: "learning",
    tab_status: {
      technical: "ready",
      behavioral: "provisioning",
      experience: "failed",
      company: null,
    },
  },
];

const allNull = {
  technical: null,
  behavioral: null,
  experience: null,
  company: null,
};

/** What the mock Grading Agent returns per session. A session not listed gets NULL_GRADE. */
export const FIXTURE_GRADES: Record<
  string,
  Omit<Grade, "session_id" | "comparison"> & { summary: string }
> = {
  "s-learning": {
    mode: "learning",
    readiness_score: 72,
    domain_scores: {
      technical: 78,
      behavioral: 64,
      experience: 81,
      company: 55,
    },
    rationale:
      "Your technical answers were specific and well ordered. Behavioral stories need a clearer result, and the company answers stayed general.",
    improvement_plan: {
      weaknesses: [
        {
          domain: "behavioral",
          weakness: "Stories stop before the result",
          practice:
            "End every story with one number or one concrete change that followed.",
          retry_card_ids: ["beh-0002"],
        },
        {
          domain: "technical",
          weakness: "Failure cases in distributed systems",
          practice:
            "For each design, say what happens when one part dies and how the system recovers.",
          retry_card_ids: ["tech-0002", "tech-0003"],
        },
      ],
    },
    deferred_feedback: [],
    summary: "A solid first grade to build on.",
  },
  "s-grill": {
    mode: "grill",
    readiness_score: 58,
    domain_scores: {
      technical: 62,
      behavioral: 50,
      experience: 60,
      company: 55,
    },
    rationale:
      "Under interview conditions your answers were shorter and skipped the reasoning. The structure is there; the detail is not yet.",
    improvement_plan: {
      weaknesses: [
        {
          domain: "technical",
          weakness: "Retries without idempotency",
          practice:
            "Explain how a repeated request is detected and answered the same way.",
          retry_card_ids: ["tech-0001"],
        },
      ],
    },
    deferred_feedback: [
      {
        card_id: "tech-0001",
        domain: "technical",
        feedback:
          "You named retries but not how a repeat is recognised. Mention an idempotency key.",
      },
      {
        card_id: "beh-0001",
        domain: "behavioral",
        feedback:
          "Good situation, but the action was the team's, not yours. Say what you did.",
      },
      {
        // Longer than 300 characters, so the event and the grades route cut it and mark it truncated.
        card_id: "tech-0002",
        domain: "technical",
        feedback:
          "You described the happy path well, but the question was about failure. Walk through what happens when the queue consumer dies halfway through a batch: which messages are seen again, how the handler knows it already did the work, and what the user sees while that happens. Then say how you would test it, and which metric would tell you it is going wrong in production before a customer does.",
      },
    ],
    summary: "A first grade under Grill conditions.",
  },
  "s-mixed": {
    mode: "learning",
    readiness_score: 70,
    domain_scores: { ...allNull, technical: 70 },
    rationale:
      "Only the Technical tab has answers so far, so this score covers that area alone.",
    improvement_plan: { weaknesses: [] },
    deferred_feedback: [],
    summary: "Only one area has answers yet.",
  },
};

export const NULL_GRADE: Omit<Grade, "session_id" | "comparison" | "mode"> & {
  summary: string;
} = {
  readiness_score: null,
  domain_scores: allNull,
  rationale: "No cards have been answered in this session yet.",
  improvement_plan: { weaknesses: [] },
  deferred_feedback: [],
  summary: "There is nothing to compare yet.",
};

export const ALL_CRITERIA: string[] = [
  ...Object.values(FIXTURE_CARDS).flat(),
  FOLLOW_UP,
].flatMap((c) => c.evaluation_criteria);

/** Topics for the focus picker, like SessionState.focus_topics without the sources. */
export const FIXTURE_FOCUS_TOPICS: Record<FocusTab, FocusTopic[]> = {
  technical: [
    {
      topic_id: "t-sql",
      label: "SQL query tuning",
      kind: "gap",
      critical: false,
    },
    {
      topic_id: "t-kafka",
      label: "Event streaming with Kafka",
      kind: "gap",
      critical: true,
    },
    {
      topic_id: "t-k8s",
      label: "Kubernetes operations",
      kind: "gap",
      critical: true,
    },
    {
      topic_id: "t-api",
      label: "REST API design",
      kind: "skill",
      critical: false,
    },
  ],
  behavioral: [
    {
      topic_id: "b-conflict",
      label: "Handling disagreement",
      kind: "competency",
      critical: false,
    },
    {
      topic_id: "b-lead",
      label: "Leading without authority",
      kind: "competency",
      critical: false,
    },
    {
      topic_id: "b-own",
      label: "Ownership under pressure",
      kind: "competency",
      critical: false,
    },
  ],
  experience: [
    {
      topic_id: "e-migrate",
      label: "The billing migration at Initrode",
      kind: "verification",
      critical: false,
    },
    {
      topic_id: "e-latency",
      label: "Cutting p99 latency by 40%",
      kind: "verification",
      critical: false,
    },
  ],
};

/** A new session whose build waits for the focus pick. Only in the `focus` and `focus-pending` scenarios. */
export const FOCUS_SESSION: FixtureSession = {
  session_id: "s-focus",
  job_title: "Staff Platform Engineer",
  company: "Umbrella",
  last_active_at: "2026-03-04T10:00:00Z",
  mode: "learning",
  tab_status: {
    technical: "awaiting_focus",
    behavioral: "awaiting_focus",
    experience: "awaiting_focus",
    company: "provisioning",
  },
};
