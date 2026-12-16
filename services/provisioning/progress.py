"""Progress stages for a tab being built.

The percent and label are fixed here, never taken from a model or from card text, so
the progress shown to the user carries no card content in either mode.

    0%   Getting started                  the tab was queued (state.begin_tab)
    20%  Planning your questions          resume and JD analysed (Waiting for the company brief on Behavioral)
    30%  Company brief ready              Behavioral only, once the company tab has finished
    45%  Writing your questions           the Router briefed the specialist
    85%  Checking your questions          the specialist returned its cards
    45-84% Writing your questions (n of N)  a tab built in several batches (spec 10), after each batch but the last
    100% Ready                            the cards were validated and saved (write_tab)

Technical validation runs after the tab is already ready (100%). Its step is only sent as
a `tab_progress` event, never stored: the percent stays at 100 and the label says what is
going on, so the percent never goes down and 100 still means ready.
"""
READY_PERCENT = 100
READY_STEP = "Ready"

STAGES = {
    "profiled": (20, "Planning your questions"),
    "briefed": (30, "Company brief ready"),
    "assigned": (45, "Writing your questions"),
    "generated": (85, "Checking your questions"),
}
BATCH = "batch"
BATCH_START, BATCH_SPAN = 45, 40  # Writing your questions runs from 45% to 85%, in even steps per batch
VALIDATING = "validating"
VALIDATING_STEP = "Checking questions against current docs"
BEHAVIORAL_WAITING = "Waiting for the company brief"


def batch_value(done: int, total: int) -> tuple[int, str]:
    """(percent, label) after `done` of `total` batches. Only sent between batches, so it stays under 85."""
    if isinstance(done, bool) or isinstance(total, bool) or not isinstance(done, int) or not isinstance(total, int):
        raise ValueError("done and total must be whole numbers")
    if not 0 < done < total:
        raise ValueError("a batch report needs 0 < done < total")
    return BATCH_START + BATCH_SPAN * done // total, f"Writing your questions ({done} of {total})"


def stage_value(stage: str, tab: str, plan: dict | None = None) -> tuple[int, str]:
    """(percent, label) for a stage of one tab."""
    if stage == VALIDATING:
        return READY_PERCENT, VALIDATING_STEP
    if stage not in STAGES:
        raise ValueError(f"unknown progress stage: {stage!r}")
    percent, step = STAGES[stage]
    # Behavioral is built after Company, so while Company is still being built it waits.
    if stage == "profiled" and tab == "behavioral" and (plan or {}).get("company"):
        step = BEHAVIORAL_WAITING
    return percent, step
