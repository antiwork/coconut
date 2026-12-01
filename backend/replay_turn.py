"""Replay one recorded turn of a harness through its runner, without a live agent: a hand check of an adapter change.

Record: start the service with COCONUT_RECORD_TURNS=<folder> in its environment. The runner (coconut/runner.py) writes
the raw output of each turn of mote, Claude Code or Codex to <folder>/<harness>-<turn>.jsonl.

Replay, from this folder: `python3 replay_turn.py claude-code <file>`. It prints each event that `events` of that
harness makes from the file, one JSON line each, as the runner reads them: note, session, tool, send, usage and step.
Compare the output before and after a change of the adapter. The service is not involved.
"""
import json
import sys

from coconut.runtimes import harness


def main(name: str, path: str) -> None:
    runner = harness(name).RUNNER
    # `events` reads only its line and the messages already said, so the runner needs no service here.
    runner = runner.__new__(runner)
    said = set()
    with open(path, encoding='utf-8') as lines:
        for line in lines:
            for event in runner.events(line, said):
                if event[0] == 'send':
                    said.add(event[1])
                print(json.dumps(event, default=str)[:400])


if __name__ == '__main__':
    main(*sys.argv[1:3])
