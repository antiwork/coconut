"""Keep the agent's silence control out of messages shown to the user."""


# The silence markers of the harness (gateway/response_filters.py, LIVE_GATEWAY_SILENT_MARKERS).
SILENCE_MARKERS = ('[SILENT]', 'SILENT', 'NO_REPLY', 'NO REPLY')


def is_silence_reply(text):
    """Whether the reply of a turn that may stay silent is silence: empty, or a silence marker as the whole reply or as
    its first or last line. The harness uses this rule for cron runs (cron.scheduler._is_cron_silence_response)."""
    if not isinstance(text, str) or not text.strip():
        return True
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    return any(line.upper() in SILENCE_MARKERS for line in {lines[0], lines[-1]})
