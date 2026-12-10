# Set up a Mac, from the first step to the last

This guide is for an agent in a terminal on the Mac, for example Claude Code that the window of Coconut.app started. Do each step in order, and do not stop between steps. A person is at the Mac, but ask them only where a step says **Ask**.

Each step has the same parts: **Check** (is it done already?), **Do** (the command), **Expect** (what success prints), **If it fails**. When the check says done, go to the next step. Each command is safe to run twice.

`coconut` is `/Applications/Coconut.app/Contents/Helpers/coconut`, or the path that the message that started you gave. Run it by its full path. One command says where everything stands, and each step reads it again:

```
coconut setup --json
```

Rules for the whole guide:

- Never read, copy or use the login of Claude Code, of `gh` or of another tool: no token file, no keychain, no `claude setup-token`, no `gh auth token`. The agent of Coconut gets its own key, or it runs Claude Code as the person does.
- Never write a key into a command line, a file of yours, a message or a note. A key goes only through standard input into `coconut agent key --stdin`.
- Do not run `gh auth login`, `gh auth logout`, `claude auth login` or `claude auth logout`. They are steps of the person.
- Change nothing in the install folder (`install` in the JSON, by default `~/Coconut`).

## 1. Coconut, the space and the iPhone

**Check.** Run `coconut setup --json` and read `next_step`.

| `next_step` | Do |
|---|---|
| `install` | The app installs Coconut. Tell the person: "Open Coconut in the Applications folder and press Install Coconut." Run the check again each 20 seconds, for up to 5 minutes. |
| `space` | Run `coconut setup space`. It makes the space of the person, the agent and the folder of the agent, with the name of the Mac account. |
| `joining` | Wait 30 seconds and check again, up to 5 minutes. |
| `phone` | This step is the person's. Tell them once: "Open Coconut on the Mac. Its window shows a code for your iPhone." Then go on with step 2. Do not wait for the phone. |
| `unknown` | The service does not answer. Wait 20 seconds and check again, up to 3 times. Then stop and tell the person the line that the command printed on the standard error. |
| `none` | Go on. |

**Expect.** `agent` and `agent_folder` have a value. The rest of the guide calls that folder `<agent folder>`.

**If it fails.** `coconut setup space` prints one line that says why. Tell the person that line and stop: without an agent folder no later step works. When `agent` is null and `other_agent` has a value, the agent of the space runs on another Mac: stop, and say that this Mac has nothing to finish.

## 2. The agent folder

The harness that Coconut brings with it runs the agent in `<agent folder>`. It needs nothing made by hand: at its first run it makes `config.json` (with the name of the Mac account as the owner), `mcp.json`, an empty `BODY.md` (the memory of the agent) and the folders `skills`, `users`, `calendar`, `connectors` and `sessions`. It writes none of these when the file is there already. Coconut itself keeps `memory/`, `calendar/`, `blockers/`, `record/` and `pages/` there.

One file is better written now: the file that says who the agent is. Its name is `persona` in the JSON (for example `SOUL.md`). The harness reads it whole at each run. Without it, the harness writes a default that does not know Coconut.

**Check.** `finish.agent_folder` in the JSON is `true`. Then the file is there: leave it as it is, also when it is not this text.

**Do.** Write `<agent folder>/<persona>` with this text. Put the values of `agent`, `space` and `member_name` of the JSON in the three places. When `member_name` is null, leave out the sentence "You work for ...".

```
You are <agent>, the agent of the space <space>. You work for <member_name>.

Be direct. Match the length of a reply to the weight of the ask. Say what changed, what you checked and what is left. When you are not sure, say so.

You answer in chats of the Coconut app. The person reads on a phone: write short lines in plain words.

Before work that touches Coconut (a page, a blocker, a routine, the memory, the pairing of a phone), read skills/coconut/SKILL.md in this folder.

When github.json is in this folder, its "repository" is the repository on GitHub that holds the work of this space. Use the gh command for it.

This file is yours and your person's. Change it to say who you are.
```

**Expect.** `coconut setup --json` now has `finish.agent_folder: true`.

**If it fails.** When the folder is not there, run `coconut setup space` again (step 1). When `persona` is null, the runner is off or Coconut is older than this guide: go on with step 3 and name it in the summary.

## 3. The skills

The install ships skills. The agent reads its own copy, in `<agent folder>/skills/`.

**Check.** `finish.skills` is `true`, and no item of `skills` has the state `older`.

**Do.**

```
coconut skills install
```

**Expect.** One line for each skill: `copied`, `updated` or `kept`. A second run prints `kept` for each. A skill that a person changed is kept as it is, and the line says so: that is right, do not replace it by hand.

**If it fails.** The command prints one line. "has no skills" means an old Coconut: run `coconut update`, wait until `coconut status` says `Last update result: installed`, and run the step again.

## 4. The model

The agent answers a chat with a model. It needs one of two things.

**Check.** `finish.model` is `true`. Then go to step 5. (`key` is `true` when the harness has a key, and `null` when the harness takes none.)

**Ask** the person this one question, and wait for the answer:

> Your agent needs a model to answer you. Choose one:
> **A.** Copy an API key of your model provider to the clipboard (do not paste it here), then answer "A".
> **B.** Answer "B" to let the agent answer with the Claude Code of this Mac, as you use it.

**Do, for A.** The key goes from the clipboard into the command, and you never see it:

```
pbpaste | coconut agent key --stdin && printf '' | pbcopy
```

The second part empties the clipboard. A key alone is stored as `ANTHROPIC_API_KEY`. For another provider the person copies one line `NAME=key`, with `OPENAI_API_KEY` or `MOTE_KEY` as the name. The file is `<install>/.runtime/host/mote/mote.env`, with mode 0600. Do not read it.

When the person would rather type the key, tell them to run `coconut agent key` (with the full path) in a Terminal window of their own: it asks for the key and does not show it. When the person pasted the key into your chat anyway, do not repeat it: ask them to copy it and answer "A", and tell them that the key is now in the record of this session, so a new key is safer.

**Do, for B.**

```
coconut agent use claude-code
```

It writes the setting and starts the service again when its turns have ended. Each run of the agent then starts `claude` as the Mac account, with the login that Claude Code already has. Coconut copies no token. Then run `coconut agent status --json`: when the harness `claude-code` has `signed_in: false`, tell the person to run `claude auth login` in Terminal themselves, and go on.

**Expect.** For A: one line that starts with "Coconut keeps the key of the model", and `key: true` in `coconut setup --json`. For B: "The harness of this Mac is claude-code", and `harness: "claude-code"` in the JSON. In both cases `finish.model` is `true`.

**If it fails.** "This is not a key of a model" means that the clipboard held something else: ask the person to copy the key again, one time, then go on without it. When the person answers neither A nor B, go on. In both cases the summary says: "The agent cannot answer yet: it has no model."

## 5. GitHub

The agent works in GitHub with the `gh` command, as the Mac account. Coconut keeps one fact: the repository that holds the work of the space, in `<agent folder>/github.json`.

**Check.** `finish.github` is `true`. Else run `coconut github status --json` and read its three fields.

**Do**, for the first field that is null:

1. `gh` is null. When `brew` is on this Mac, run `brew install gh`. Else tell the person: "Install the GitHub command from https://cli.github.com, then tell me." Check again.
2. `login` is null. Tell the person: "Open a new Terminal window and run `gh auth login`. Tell me when it is done." You do not run it: it is interactive, and it is the person's login. After the answer, check again. When `login` is still null after two tries, go on and name it in the summary.
3. `repository` is null. **Ask**: "Which repository on GitHub holds the work of your space? Answer as owner/name." Check that `gh` can read it, then store it:

   ```
   gh repo view <owner>/<name> --json nameWithOwner --jq .nameWithOwner
   coconut github use <owner>/<name>
   ```

**Expect.** `coconut github status` prints `gh: <path>`, `Signed in as: <login>` and `Repository: <owner>/<name>`.

**If it fails.** When `gh repo view` fails, the name is wrong or the account cannot read the repository: tell the person the line of `gh`, ask one more time, then go on without a repository.

Tell the person one thing about the phone, because the Mac cannot do it: "In Coconut on your iPhone, open Settings, then GitHub, and sign in. The inbox then shows the issues and pull requests that are assigned to you." The phone asks GitHub itself. The Mac writes nothing for the inbox, so an issue shows there when it is assigned to the person on GitHub.

## 6. The end

**Check.** Run `coconut setup --json` one more time.

No command on the Mac sends a test message as the person. The test is the person's: tell them "Write a message to <agent> in Coconut on your iPhone. The answer comes in the same chat." When `next_step` is `phone`, the iPhone comes first: "Open Coconut on the Mac and pair your iPhone with the code in its window."

Then print the summary: exactly five lines, each with what is true now. Take each from the JSON, not from what you did.

```
Space and agent: <space>, with the agent <agent> in <agent folder>.
Skills: <the count> installed in <agent folder>/skills.
Model: <"the agent answers with a key of a model" | "the agent answers with Claude Code" | "none yet: the agent cannot answer">.
GitHub: <login>, repository <owner>/<name> | <what is missing>.
Left for you: <each thing that only the person can do, in one line, or "nothing">.
```

"Left for you" names, when they are true: pair the iPhone (`paired_phones` is 0), give a model (step 4), run `gh auth login`, name the repository, sign in to GitHub on the iPhone, write the first message to the agent.
