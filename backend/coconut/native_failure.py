"""Static public failure copy. Never forward native error text or request details."""
from datetime import datetime, timedelta
import re

_FAILURES = {
    'context_overflow': 'The saved conversation exceeds the model context limit. It needs context recovery before retrying.',
    'rate_limit': 'The model provider rate limit prevented this reply.',
    'usage_limit': "The plan's limit is reached.",
    'auth': 'The model provider could not authenticate this reply.',
    'auth_permanent': 'The model provider needs a valid sign-in or credential before retrying.',
    'billing': 'The model provider reported a billing limit.',
    'billing_unverified': 'The model provider could not confirm available billing capacity.',
    'timeout': 'The model provider timed out before this reply completed.',
    'overloaded': 'The model provider could not handle this reply.',
    'server_error': 'The model provider returned a server error before this reply completed.',
    'payload_too_large': 'The model provider rejected the request size. It needs context recovery before retrying.',
    'session_busy': 'The saved conversation is already in use. No second turn was started.',
    'content_policy_blocked': 'The model provider blocked this reply under its content policy.',
    'provider_policy_blocked': 'The model provider blocked this reply under its policy.',
    'model_not_found': 'The configured model is unavailable from its provider.',
    'format_error': 'The model provider rejected the request format.',
    'interpreter_shutdown': 'The worker stopped before this reply completed.',
    'empty_response': 'The model provider returned no usable reply.',
    'invalid_response': 'The model provider returned an invalid reply.',
    'truncated': 'The model provider cut off this reply before completion.',
}


NATIVE_ERROR_CODES = frozenset({'native_' + reason for reason in _FAILURES} | {
    'native_interrupted', 'native_turn_failed', 'worker_preparation_failed'})


# A failure of the model provider that the provider ends on its own: a rate limit, a billing limit, an overload, a timeout.
# Hermes must retry the task later without counting a failure, so its respawn guard does not park the task for good.
TRANSIENT_ERROR_CODES = frozenset('native_' + reason for reason in (
    'rate_limit', 'usage_limit', 'billing', 'billing_unverified', 'overloaded', 'timeout', 'server_error'))
# The text that Hermes stores for such a failure. It must not contain a word that the respawn guard reads as an
# authorization blocker (quota, rate limit, auth, billing, and so on).
TRANSIENT_NATIVE_ERROR = 'The model provider stopped this turn. Coconut retries it later.'


# The words of a harness or a provider for a usage limit of the plan (usage_limit) and for a rate limit (rate_limit).
# Only whole phrases: "quota" or "429" alone also appear in an error that is no limit.
PLAN_WORDS = re.compile(r'usage limit|hit your limit|limit reached|limit will reset', re.I)
RATE_WORDS = re.compile(r'rate.limit|too many requests', re.I)
# A reset time in the error: Unix seconds after a bar (Claude Code), seconds, a duration, or a clock time.
RESET_EPOCH = re.compile(r'\|(\d{10})\b')
RESET_SECONDS = re.compile(r'(?:resets?_in_seconds|retry[_ -]after|(?:try again|resets?|retry) in)[\s"\':=~]*(?:about )?'
                           r'((?:\d+\s*[a-z]*[\s,]*(?:and\s+)?)+)', re.I)
UNITS = {'d': 86400, 'h': 3600, 'm': 60, 's': 1}
# A clock time of this Mac's zone. With a zone after it ("15:30 UTC") the error names no reset that this reads.
RESET_AT = re.compile(r'(?:resets?|reset at|try again at)\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?(?![:\d]|\s*[a-z])', re.I)


def usage_limit(text, now=None):
    """The failure of a turn whose harness or provider answered with a rate limit or a usage limit: its plain line for
    the chat, the seconds until the reset (None when the error names no reset), and its error code. None for another
    error. The line never repeats the error text."""
    text = str(text or '')
    reason = 'usage_limit' if PLAN_WORDS.search(text) else 'rate_limit' if RATE_WORDS.search(text) else None
    if not reason:
        return None
    now = now or datetime.now().astimezone()
    seconds = None
    if match := RESET_EPOCH.search(text):
        seconds = int(match[1]) - int(now.timestamp())
    elif match := RESET_SECONDS.search(text):
        # A number without a unit is seconds ("retry-after: 30"); "2 days 3 hours" and "5 minutes" keep their units.
        seconds = int(sum(int(number) * (0.001 if unit.lower().startswith(('ms', 'milli')) else UNITS.get(unit[:1].lower(), 1))
                          for number, unit in re.findall(r'(\d+)\s*([a-z]*)', match[1], re.I)))
    elif match := RESET_AT.search(text):
        hour, minute = int(match[1]) % 12 if match[3] else int(match[1]), int(match[2] or 0)
        if match[3] and match[3][0].lower() == 'p':
            hour += 12
        if hour < 24 and minute < 60:
            at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            seconds = int(((at if at > now else at + timedelta(days=1)) - now).total_seconds())
    if not seconds or seconds <= 0:
        return _FAILURES[reason], None, 'native_' + reason
    at = (now + timedelta(seconds=seconds + 30)).replace(second=0, microsecond=0)
    day = '' if at.date() == now.date() else at.strftime(' on %-d %b')
    return f"{_FAILURES[reason]} It resets{day} at {at:%H:%M}.", seconds, 'native_' + reason
