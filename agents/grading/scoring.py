"""Readiness scoring lives in agents/shared/scoring.py, so the submit Lambda can use it too."""
from agents.shared.scoring import (  # noqa: F401
    DOMAINS,
    HINT_FACTOR,
    WEIGHTS,
    _round,
    answered_cards,
    compute_scores,
    latest_applied,
)
