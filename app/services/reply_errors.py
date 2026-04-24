"""Shared customer-facing error templates + classifier.

Moved here in Phase 7 so the WhatsApp webhook handler and the
web-widget WebSocket handler can both produce identical fallback
replies on graph errors. Keeping the strings in one place prevents
WhatsApp- vs. web-divergent copy when ops tweak the wording.

The classifier is deliberately narrow — it only distinguishes
``litellm.RateLimitError`` (send "one moment please") from every other
exception (send the generic "something went wrong" line). Adding more
branches here bloats copy without improving the customer experience;
prefer server-side retry in the job layer instead.
"""

from __future__ import annotations

RATE_LIMIT_REPLY = (
    "One moment please — we're a bit busy right now. Could you try again "
    "in a few seconds?"
)
GENERIC_ERROR_REPLY = (
    "Sorry, something went wrong on our side. Please try again in a moment — "
    "our team has been notified."
)
GRAPH_EMPTY_REPLY = (
    "I'm not sure how to help with that yet. Could you rephrase?"
)


def classify_error_reply(exc: Exception) -> str:
    """Pick a short customer-facing reply based on the exception class."""
    # Lazy import — litellm is a heavy transitive; keep it off the hot
    # request path by only importing when an exception fires.
    try:
        from litellm.exceptions import RateLimitError  # noqa: PLC0415
    except ImportError:
        RateLimitError = None  # type: ignore[assignment,misc]
    if RateLimitError is not None and isinstance(exc, RateLimitError):
        return RATE_LIMIT_REPLY
    return GENERIC_ERROR_REPLY
