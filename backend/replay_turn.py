"""Replay one recorded turn of a harness through its runner, without a live agent: a hand check of an adapter change.

Record: start the service with COCONUT_RECORD_TURNS=<folder> in its environment. The runner (coconut/runner.py) writes
the raw output of each turn of mote, Claude Code or Codex to <folder>/<harness>-<turn>.jsonl.

Replay, from this folder: `python3 replay_turn.py claude-code <file>`. It prints each event that `events` of that
harness makes from the file, one JSON line each, as the runner reads them: note, session, tool, send, usage and step.
Compare the output before and after a change of the adapter. The service is not involved.
"""
import argparse
import json

from coconut.runtimes import harness


def main(harness_name: str, file: str) -> None:
    runner = harness(harness_name).RUNNER
    # `events` reads only its line and the messages already said, so the runner needs no service here.
    runner = runner.__new__(runner)
    said = set()
    with open(file, encoding='utf-8') as lines:
        for line in lines:
            for event in runner.events(line, said):
                if event[0] == 'send':
                    said.add(event[1])
                print(json.dumps(event, default=str))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('harness_name', metavar='harness', help='mote, claude-code or codex')
    parser.add_argument('file', help='a recorded turn: <folder>/<harness>-<turn>.jsonl')
    main(**vars(parser.parse_args()))
