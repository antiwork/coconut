"""mote usage [days]: what the agent used, counted from what every session already leaves on disk. Nothing is
written for this and nothing costs a token: the transcripts and the `.usage` lines beside them are the record.

It answers which parts of mote are worth their lines: how often each tool, each `mote` command in the agent's
shell and each MCP server was used, beside the sessions, turns, model calls and tokens."""
import json
import re
import time
from collections import Counter

from . import home

SHELL = re.compile(r"(?:^|[\s;&|(])mote (\w+)")  # `mote recall ...` anywhere in a shell command of the agent


def lines(path):
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        try:
            yield json.loads(line)
        except ValueError:
            continue  # a line cut off by a crash


def usage(days=0):
    since = time.strftime("%Y%m%d", time.localtime(time.time() - days * 86400)) if days else ""
    n, tokens, tools, commands, servers, models = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
    for path in sorted(home.sessions().glob("*-*.jsonl")):
        if path.name[:8] < since:  # the name of a session starts with its day
            continue
        calls = list(lines(path.with_suffix(".usage")))
        n.update(sessions=1, model_calls=len(calls))
        for call in calls:
            tokens.update({k: v for k, v in call.items() if k != "secs"})
            n["seconds_with_the_model"] += round(call.get("secs", 0))
        for m in lines(path):
            blocks = m.get("content") if isinstance(m.get("content"), list) else []
            models.update([m["model"]] if "system" in m and m.get("model") else [])
            n["turns"] += m.get("role") == "user" and not any(b.get("type") == "tool_result" for b in blocks)
            for b in (b for b in blocks if b.get("type") == "tool_use"):
                args = b.get("input") or {}
                tools[b["name"]] += 1
                commands.update(SHELL.findall(str(args.get("cmd", ""))) if b["name"] == "bash" else [])
                servers.update([args["server"]] if b["name"] == "mcp" and args.get("server") else [])
    return {"days": days or "all", **n, "tokens": dict(tokens), "tools": dict(tools), "commands": dict(commands),
            "servers": dict(servers), "sessions_by_model": dict(models)}
