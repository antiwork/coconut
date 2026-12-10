"""Model providers. One file per provider; the loop speaks one plain message format and each file translates.

The format is the transcript as stored in a session file: a list of {"role": "user"|"assistant", "content"},
where content is a string or a list of blocks (plain dicts). The loop relies on these blocks only:

    {"type": "text", "text"}
    {"type": "tool_use", "id", "name", "input"}
    {"type": "tool_result", "tool_use_id", "content", "is_error"}
    {"type": "image", ...}   (passed through, never read)

Every other block (thinking with its signature, compaction, ...) is opaque to the loop. It belongs to the
provider that made it, which gets it back unchanged on the next request.

A provider has a `name` (stored in the session header) and
`request(system, messages, tools, cfg, on_text) -> Reply` (`on_text(piece)`, or `on_text(piece, True)` for thinking), and raises the errors below. The usage in a
Reply is what the request is billed for, every sampling pass of it; context is the size of the final pass.
"""
from typing import NamedTuple

class Reply(NamedTuple):
    content: list  # blocks to store and send back
    stop: str  # "end", "tool_use", "max_tokens", "refusal" or "pause"
    usage: dict  # in, out, read, write: what the request is billed for


class ProviderError(Exception):
    def __init__(self, message=""):
        super().__init__(message)
        self.message = message


class AuthError(ProviderError):
    pass


class RateLimited(ProviderError):
    pass


class StatusError(ProviderError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Unreachable(ProviderError):
    pass


def get(cfg):
    if cfg["provider"] == "openai":  # any server with the chat completions API
        from .openai import Provider
        return Provider(cfg)
    if cfg["provider"] not in ("anthropic", "vertex"):  # never fall back to the direct API in silence
        raise SystemExit(f"mote: provider {cfg['provider']!r} is not supported; "
                         "set \"provider\" to \"anthropic\", \"vertex\" or \"openai\" in config.json")
    if cfg["provider"] == "vertex" and not cfg["vertex_project"]:
        raise SystemExit("mote: Vertex needs \"vertex_project\" in config.json")
    from .anthropic import Provider
    return Provider(cfg)


def image(url):
    """The image block for a picture a client sent as a URL. A data: URL holds the picture itself, as base64."""
    kind, found, data = url[5:].partition(";base64,") if url.startswith("data:") else ("", "", "")
    return {"type": "image", "source": {"type": "base64", "media_type": kind, "data": data} if found else {"type": "url", "url": url}}

