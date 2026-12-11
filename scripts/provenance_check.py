#!/usr/bin/env python3
"""Check that each commit says which model wrote it, who served that model, and what the model was asked.

    python3 scripts/provenance_check.py origin/main..HEAD      each commit of the range, but no merge commit
    python3 scripts/provenance_check.py --message <file>       one commit message (the commit-msg hook)

A commit message ends with one paragraph of git trailers:

    AI-Model: claude-opus-5-5
    AI-Provider: Anthropic
    AI-Prompt: Let a person give a chat a color.
    AI-Prompt: Keep the choice in layout.json, as the bar does.

or, when no model wrote any of it:

    AI-Model: none

There is one `AI-Prompt:` for each prompt, in their order. A long prompt goes on with lines that start with a space.
The prompts are public with the commit, so the check refuses a mail address, a phone number or a text with the shape
of a key in a prompt: write [redacted] in its place. CONTRIBUTING.md ("Say which model wrote a commit") has the rule.

The check reads the commits and not only the description, because `main` takes a pull request with a merge commit or
with a squash that keeps the commit messages: what `git log` shows on `main` is the message of each commit. With a
range, the check also reads PR_BODY: a description that has such a block must end with it, by the same rules.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

TRAILER = re.compile(r'^([A-Za-z][A-Za-z0-9-]*):[ \t]+(\S.*)$')
PLACEHOLDER = re.compile(r'^<[^>]*>$|^(tbd|todo|n/a|na|\?+|-+|\.\.\.)$', re.I)
NONE = ('none', 'no', 'human')
# A commit of git itself that is gone before the push (git commit --fixup, --squash).
PASSING = ('fixup! ', 'squash! ', 'amend! ')
SCISSORS = '# ------------------------ >8 ------------------------'
DATE = re.compile(r'\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?Z?)?\b')

# What a prompt never has. Each pattern is loose on purpose: a false alarm costs one [redacted], and a miss puts the
# address of a person or a key that works into the history of `main`.
SENSITIVE = (
    ('a mail address', re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+')),
    ('a phone number', re.compile(r'(?<![\w.-])\+?\d[\d ().-]{8,}\d(?![\w-])')),
    ('a text with the shape of a key', re.compile(
        r'\b(sk|pk|rk)[-_](live|test|proj|ant)?[-_]?[A-Za-z0-9_-]{16,}'
        r'|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}'
        r'|\bAKIA[0-9A-Z]{16}\b|\bxox[abprs]-[A-Za-z0-9-]{10,}'
        r'|-----BEGIN [A-Z ]*PRIVATE KEY-----'
        r'|\b(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*\S{6,}'
        r'|\b[A-Fa-f0-9]{40,}\b|\b[A-Za-z0-9+/_-]{48,}={0,2}(?![\w/+-])', re.I)),
)

HOW = '''
End the commit message with this paragraph, after a blank line, with no blank line in it and nothing after it:

  AI-Model: <the exact ID of the model, for example claude-opus-5-5 or gpt-5.4>
  AI-Provider: <who served it, for example Anthropic, OpenAI, Amazon Bedrock>
  AI-Prompt: <the first prompt, in the words that were used>
  AI-Prompt: <the next prompt>

or with `AI-Model: none` when no model wrote any of it. The prompts are public: write [redacted] for a name, a mail
address, a phone number, a detail of a customer or of money, and each secret. To change the message of the last
commit: git commit --amend. CONTRIBUTING.md, "Say which model wrote a commit".'''


def block(message: str) -> list[tuple[str, str]] | None:
    """The last paragraph of a message as trailers, each a key and a value, or None when a line of it is no trailer.

    A line that starts with a space goes on with the value of the line above, as in git."""
    paragraphs = [part for part in re.split(r'\n[ \t]*\n', message.replace('\r\n', '\n').strip()) if part.strip()]
    if not paragraphs:
        return None
    trailers: list[tuple[str, str]] = []
    for line in paragraphs[-1].split('\n'):
        if line[:1] in (' ', '\t') and trailers:
            key, value = trailers[-1]
            trailers[-1] = (key, f'{value} {line.strip()}')
            continue
        match = TRAILER.match(line)
        if not match:
            return None
        trailers.append((match.group(1), match.group(2).strip()))
    return trailers


def sensitive(text: str) -> str:
    """The kind of sensitive value in a text, or '' when it has none. A date is not a phone number."""
    text = DATE.sub(' ', text)
    return next((kind for kind, pattern in SENSITIVE if pattern.search(text)), '')


def _real(value: str) -> bool:
    return bool(value) and not PLACEHOLDER.match(value.strip('`*_ '))


def fault(message: str) -> str:
    """Why a commit message, or a description that ends as one, does not say who wrote it, or '' when it does."""
    trailers = block(message)
    if trailers is None or not any(key.lower().startswith('ai-') for key, _ in trailers):
        if re.search(r'^AI-Model:', message, re.M | re.I):
            return 'the AI-Model lines are not the last paragraph, so git does not read them as trailers'
        return 'the message does not end with an AI-Model paragraph'

    def values(name: str) -> list[str]:
        return [value for key, value in trailers if key.lower() == name]

    models, providers, prompts = values('ai-model'), values('ai-provider'), values('ai-prompt')
    if not models:
        return 'the last paragraph has no AI-Model line'
    if not all(_real(model) for model in models):
        return 'AI-Model is still a placeholder'
    if all(model.lower() in NONE for model in models):
        return 'AI-Model: none goes with no AI-Provider and no AI-Prompt' if providers or prompts else ''
    if any(model.lower() in NONE for model in models):
        return 'AI-Model names a model and also none'
    if not providers or not all(_real(provider) for provider in providers):
        return 'AI-Provider is missing or still a placeholder'
    if not prompts:
        return 'there is no AI-Prompt line: write each prompt that the model got'
    for prompt in prompts:
        if not _real(prompt) or len(prompt) < 8:
            return f'an AI-Prompt says nothing ({prompt!r})'
        kind = sensitive(prompt)
        if kind:
            return f'an AI-Prompt has {kind}: write [redacted] in its place'
    return ''


def description_fault(body: str) -> str:
    """Why the block of a description is wrong, or '' for a right block and for a description with no block.

    The commits are the record. A description with a block is as public as they are, so the same rules hold."""
    body = re.sub(r'<!--.*?-->', '', body, flags=re.S)
    return fault(body) if re.search(r'^AI-(?:Model|Provider|Prompt):', body, re.M | re.I) else ''


def written(text: str) -> str:
    """A message as git keeps it: without the comment lines of the editor and without the diff of `commit -v`."""
    text = text.split(SCISSORS)[0]
    return '\n'.join(line for line in text.splitlines() if not line.startswith('#'))


def _git(*arguments: str) -> str:
    return subprocess.run(['git', *arguments], check=True, capture_output=True, text=True).stdout


def _merging() -> bool:
    return subprocess.run(['git', 'rev-parse', '-q', '--verify', 'MERGE_HEAD'], capture_output=True).returncode == 0


def main(arguments: list[str]) -> int:
    if len(arguments) == 2 and arguments[0] == '--message':
        message = written(open(arguments[1], encoding='utf-8', errors='replace').read())
        # git writes the message of a merge, and a fixup commit is gone before the push.
        if not message.strip() or message.lstrip().startswith(PASSING) or _merging():
            return 0
        problem = fault(message)
        if problem:
            print(f'This commit does not say which model wrote it: {problem}.\n{HOW}', file=sys.stderr)
            return 1
        return 0
    if len(arguments) != 1 or arguments[0].startswith('-'):
        print(__doc__)
        return 64
    failed = 0
    commits = _git('rev-list', '--no-merges', '--reverse', arguments[0]).split()
    for commit in commits:
        problem = fault(_git('log', '-1', '--format=%B', commit))
        if problem:
            failed += 1
            print(f'{commit[:8]} {_git("log", "-1", "--format=%s", commit).strip()[:80]}: {problem}', file=sys.stderr)
    problem = description_fault(os.environ.get('PR_BODY', ''))
    if problem:
        failed += 1
        print(f'The description of the pull request: {problem}', file=sys.stderr)
    if failed:
        print(f'\n{failed} message(s) do not say which model wrote the change.\n{HOW}', file=sys.stderr)
        return 1
    print(f'Each of the {len(commits)} commit(s) says which model wrote it, who served it and what it was asked.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
