"""A minimal MCP client: stdio and plain HTTP, tools only.

Token rule: no server's tool schemas are ever put in the prompt. The model sees
server names, asks for a server's tool list when it needs one, and gets a full
schema only for the tool it is about to call.
"""
import json
import os
import queue
import string
import subprocess
import threading
import time
import urllib.request

from . import secrets
from .home import HOME

PROTOCOL = "2025-06-18"


def _own_environment():
    """The environment a connector starts in: everything but credentials, which it declares in its own file.

    A connector is someone else's program. The agent's tokens are not its to read, so a name that looks like a
    credential — the provider keys, GH_TOKEN, anything with KEY, TOKEN or SECRET in it — stays with the agent.
    """
    return {k: v for k, v in os.environ.items() if k not in secrets.PROVIDER and not secrets.SENSITIVE.search(k)}


class Stdio:
    def __init__(self, spec):
        self.proc = subprocess.Popen(
            [spec["command"], *spec.get("args", [])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, env={**_own_environment(), **spec.get("env", {})},
        )
        self.inbox = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.proc.stdout:
            if line.lstrip().startswith("{"):
                try:
                    self.inbox.put(json.loads(line))
                except ValueError:
                    pass
        self.inbox.put(None)

    def _send(self, msg):
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def request(self, msg, timeout):
        self._send(msg)
        if "id" not in msg:
            return None
        deadline = time.monotonic() + timeout
        while True:
            try:
                got = self.inbox.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                raise TimeoutError(f"no reply within {timeout}s") from None
            if got is None:
                raise RuntimeError("server exited")
            if "method" in got:
                if "id" in got:  # the server is asking us for something we don't offer
                    self._send({"jsonrpc": "2.0", "id": got["id"],
                                "error": {"code": -32601, "message": "unsupported"}})
            elif got.get("id") == msg["id"]:
                return got

    def close(self):
        self.proc.terminate()


class Http:
    def __init__(self, spec):
        self.url = spec["url"]
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL,
            **spec.get("headers", {}),
        }

    def request(self, msg, timeout):
        req = urllib.request.Request(self.url, json.dumps(msg).encode(), self.headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.headers.get("Mcp-Session-Id"):
                self.headers["Mcp-Session-Id"] = resp.headers["Mcp-Session-Id"]
            if "id" not in msg:
                return None
            if "event-stream" not in resp.headers.get("Content-Type", ""):
                return json.loads(resp.read())
            for raw in resp:
                line = raw.decode().strip()
                if line.startswith("data:"):
                    try:
                        got = json.loads(line[5:])
                    except ValueError:
                        continue  # keep-alives and other non-JSON events
                    if isinstance(got, dict) and got.get("id") == msg["id"] and "method" not in got:
                        return got
        raise RuntimeError("stream ended without a reply")

    def close(self):
        pass


class Server:
    def __init__(self, spec, name=""):
        self.spec = spec
        # Credentials belong in connectors/<name>.env; $NAME in headers, args or env is filled from it.
        own = secrets.for_connector(name)
        fill = lambda v: string.Template(v).safe_substitute(own) if isinstance(v, str) else v
        spec = {**spec, "args": [fill(a) for a in spec.get("args", [])],
                "env": {**own, **{k: fill(v) for k, v in spec.get("env", {}).items()}},
                "headers": {k: fill(v) for k, v in spec.get("headers", {}).items()}}
        self.transport = Http(spec) if "url" in spec else Stdio(spec)
        self.n = 0
        self._tools = None
        try:
            self.rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "mote", "version": "0.1"}}, timeout=30)
            self.transport.request({"jsonrpc": "2.0", "method": "notifications/initialized"}, 30)
        except BaseException:
            self.transport.close()  # never leave a half-started server running
            raise

    def rpc(self, method, params=None, timeout=120):
        self.n += 1
        msg = {"jsonrpc": "2.0", "id": self.n, "method": method}
        if params is not None:
            msg["params"] = params
        reply = self.transport.request(msg, timeout)
        if "error" in reply:
            raise RuntimeError(reply["error"].get("message", "error"))
        return reply["result"]

    def tools(self):
        if self._tools is None:
            found, cursor = [], None
            while True:
                page = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
                found += page.get("tools", [])
                cursor = page.get("nextCursor")
                if not cursor:
                    break
            self._tools = {t["name"]: t for t in found}
        return self._tools

    def call(self, name, args):
        result = self.rpc("tools/call", {"name": name, "arguments": args or {}})
        parts = [c["text"] if c.get("type") == "text" else f"[{c.get('type')} content]"
                 for c in result.get("content", [])]
        if not parts and "structuredContent" in result:
            parts = [json.dumps(result["structuredContent"])]
        return "\n".join(parts), bool(result.get("isError"))


def specs():
    """The servers of mcp.json that are not switched off."""
    try:
        found = dict(json.loads((HOME / "mcp.json").read_text()).get("mcpServers", {}))
    except (FileNotFoundError, ValueError):
        found = {}
    return {k: v for k, v in found.items() if v.get("enabled", True)}


_live = {}


def server(name):
    available = specs()
    if name not in available:
        raise LookupError(f"no server '{name}'. Servers: {', '.join(available) or 'none'}")
    if name in _live and _live[name].spec != available[name]:  # config or connector file changed
        _live.pop(name).transport.close()
    if name not in _live:
        _live[name] = Server(available[name], name)
    return _live[name]


def close_all():
    for s in _live.values():
        s.transport.close()
    _live.clear()


def signature(tool):
    schema = tool.get("inputSchema") or {}
    required = set(schema.get("required", []))
    args = ", ".join(
        f"{name}{'' if name in required else '?'}: {p.get('type', 'any')}"
        for name, p in (schema.get("properties") or {}).items()
    )
    summary = " ".join((tool.get("description") or "").split())
    if len(summary) > 160:
        summary = summary[:157] + "..."
    return f"{tool['name']}({args})" + (f" - {summary}" if summary else "")


def use(name=None, tool=None, args=None):
    """The one entry point. Returns (text, is_error)."""
    if not name:
        return ", ".join(specs()) or "no servers configured", False
    try:
        srv = server(name)
        tools = srv.tools()
        if not tool:
            return "\n".join(signature(t) for t in tools.values()) or "no tools", False
        if tool not in tools:
            return f"no tool '{tool}' on {name}. Tools: {', '.join(tools)}", True
        schema = tools[tool].get("inputSchema") or {}
        missing = [k for k in schema.get("required", []) if k not in (args or {})]
        if missing:
            return (f"{tool}: missing {', '.join(missing)}\n{tools[tool].get('description', '')}\n"
                    + json.dumps(schema, separators=(",", ":"))), args is not None
        return srv.call(tool, args)
    except (LookupError, RuntimeError, TimeoutError, OSError, ValueError) as e:
        dead = _live.pop(name, None)
        if dead:
            dead.transport.close()
        return f"mcp {name}: {e}", True
