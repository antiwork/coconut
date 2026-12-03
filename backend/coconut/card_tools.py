"""The card tools, the wait tool, the card correction tool and the bot change tools of a bot turn: their schemas,
and the rules for cards, merges and bot changes.

The coconut plugin of the Hermes gateway (hermes_plugin/coconut/tools.py) offers the tools with these schemas. The
plugin loads this file by its path, so it imports nothing.

coconut_wait records that the work of a turn waits for another task or a card
(work_progress.wait_for_task). A card that needs an answer (coconut_ask) ends the turn. The answer resumes the work in a later turn. An optional
proposal (coconut_suggest) does not end the turn. coconut_resolve_reply records a typed answer to a pending card.
coconut_refresh_decision records the result of an automatic check of a pending card. coconut_workspace gives a turn of
a work session its Git worktree.
"""

DRAFT_SCHEMA = {
    'type': 'object',
    'description': 'Exact outbound text for review. Use real addresses or channel/thread URLs. No attachments or hidden recipients. Creating this card never sends it.',
    'properties': {key: dict(type='string', maxLength=limit, description=description)
        for key, limit, description in (
            ('channel', 80, 'Delivery service, such as Gmail, Slack, or GitHub.'),
            ('recipient', 500, 'Exact recipient address or destination URL. Do not use an ambiguous display name.'),
            ('sender', 320, 'Sending account. Required when more than one account could send it.'),
            ('subject', 500, 'Email subject, if applicable.'),
            ('reply_to', 2000, 'Exact message or thread URL when replying.'),
            ('body', 20000, 'The complete message as plain text. Preserve all line breaks.'))},
    'required': ['channel', 'recipient', 'body'],
    'additionalProperties': False,
}

QUESTION_SCHEMA = {'name': 'coconut_ask', 'description': 'Create a required decision card in chat and Inbox, then wait for the human answer. Use for choices, permission, confirmation, missing information, and manual-step results. Never ask for these only in prose. The person can choose an option or type a reply. Honor standing preferences. Give a key when the card is about one thing whose facts can change.',
                  'parameters': {'type': 'object', 'properties': {
                      'title': {'type': 'string', 'description': 'A short question naming the specific action and affected thing. Use plain words and the writing style in your native profile. Example: Correct the totals in the monthly report?'},
                      'explanation': {'type': 'string', 'description': 'Optional supporting detail for chat. Put only facts that change the choice in context or option explanations.'},
                      'options': {'type': 'array', 'minItems': 1, 'maxItems': 8, 'description': 'The choices in display order. When you set recommended_option_id, list the recommended choice first.',
                                  'items': {'type': 'object', 'properties': {'id': {'type': 'string'}, 'label': {'type': 'string', 'description': 'A specific, neutral action. Prefer Fix the PR or Leave unchanged to Fix or Leave blocked. Name the amount or count when there is one: Refund $24, Publish 8 listings, Use B: bold leaves. Never Approve, Yes or Option 1 alone.'},
                                      'explanation': {'type': 'string', 'maxLength': 200, 'description': 'One short sentence with a result or tradeoff that the label and context do not show. Use an empty string when the label is enough. Never include steps, paths, or repeated context.'}}, 'required': ['id', 'label', 'explanation']}},
                      'recommended_option_id': {'type': 'string', 'description': 'Optional. Recommend one choice only when evidence and the user goal favor it. The recommended choice must be the first item of options; Coconut refuses a card that lists it later. If you letter or number the choices, letter them in that order, also in the text a choice posts. State the decisive reason once in context or that option explanation. Omit when no choice has a clear advantage. When revising, omit this field to remove the recommendation; do not send an empty ID.'}, 'predicted_option_id': {'type': 'string'}},
                  'required': ['title', 'context', 'options']}}

# These fields carry verified facts, not model confidence scores.
QUESTION_SCHEMA['parameters']['properties'].update({
    'source_revisions': {'type': 'object', 'additionalProperties': {'type': 'string'}, 'description': 'Required when creating a card with GitHub sources. Read each issue or PR and its latest comments first. Map each canonical source URL (without fragments) to its exact updated_at from GET /repos/OWNER/REPO/issues/NUMBER, also for PRs. This proves the source version, not permission. If the source settles the choice, create no card. In an audit of a work source, record that result with coconut_wait, no_card true, a reason, and next_check_at when needed.'},
    'sources': {'type': 'array', 'maxItems': 8, 'description': 'Show the exact issues, PRs, emails, or documents behind this decision. Supply a short title and the exact source link when available. Do not invent links. Omit a URL when unavailable. On revision, omit sources to keep them, or replace the list; [] removes them.', 'items': {'type': 'object', 'properties': {'kind': {'type': 'string', 'enum': ['email', 'issue', 'pull_request', 'web']}, 'title': {'type': 'string', 'maxLength': 200}, 'url': {'type': ['string', 'null'], 'description': 'The full HTTP or HTTPS URL of the issue, PR, comment, email thread, or document.'}}, 'required': ['kind', 'title']}},
    'previews': {'type': 'array', 'maxItems': 6, 'description': 'Photos or screenshots shown inside this card. Attach them whenever the choice depends on how something looks: a listing, a product, a place, a design, or a UI change. Show the thing itself: the designs to pick from, a screenshot of a table or a diff, the photo a customer sent. Download the photos of a web source to local files first. Supply local absolute PNG, JPEG or WebP paths, up to 4 MB each and 12 MB total. Images are copied when saved. On revision, omit to keep images or send a new list to replace them; [] removes them.', 'items': {'type': 'object', 'properties': {'path': {'type': 'string'}, 'caption': {'type': 'string', 'maxLength': 160}}, 'required': ['path', 'caption']}},
    'previous_decision_id': {'type': 'string', 'description': 'For a follow-up question, the answered card ID from this conversation, including an approved draft or a completed earlier task. This links context only; it does not approve the new card. Explain the check result and why this next choice is needed in context. Coconut links ordinary questions automatically during the immediate continuation. For a draft, always supply previous_decision_id when the draft carries out an answer; unrelated drafts must omit it.'},
    'merge_pr_url': {'type': ['string', 'null'], 'description': 'Required for a question whose only action is whether to merge one PR. Use its full GitHub URL after coconut_track_pr. Coconut closes this card after a verified external merge. For a new question, omit this for reviews, releases, or other actions. For a revision, omission keeps the link; use null to remove it.'},
    'context': {'type': 'string', 'maxLength': 400, 'description': 'One to three connected sentences, usually under 300 characters: what is wrong or needed, why it matters, and what approval does. Quote the words and give the numbers that the choice depends on. Say whether it prepares local work, updates a PR, merges, deploys, sends a message, or changes a setting directly. Mention a limit only when the person would otherwise expect that effect. Keep steps, commands, and supporting evidence in chat. Do not repeat risk or uncertainty.'},
    'uncertainty': {'type': 'string', 'maxLength': 200, 'description': 'One short sentence naming an unknown that could change this choice. Resolve allowed checks before asking. Omit it otherwise.'},
    'risk': {'type': 'string', 'maxLength': 200, 'description': 'One short sentence stating what could go wrong and who or what it affects. It is the reason for risk_level, so set both or neither. A merge card always needs both. On other cards, omit both when there is no material risk. Do not invent reassurance.'},
})
QUESTION_SCHEMA['parameters']['properties']['risk_level'] = {
    'type': 'string', 'enum': ['low', 'medium', 'high', 'not_assessed'],
    'description': 'Required with risk, and on every merge card (low, medium, or high). Assessment of the proposed action. Low: small verified impact and clear recovery. Medium: meaningful bounded impact. High: broad impact or difficult recovery. Not assessed: evidence is insufficient. Always explain the reason in risk. This does not express confidence or merge readiness.'}
QUESTION_SCHEMA['parameters']['properties']['needs_attention_now'] = {
    'type': 'boolean',
    'description': 'Optional. Set true only when waiting for the person’s next work hours would cause harm or a missed deadline. Coconut decides when to notify for every other card. This is not risk_level and does not change the card or its approval.'}
# A choice has the risk fields of the card. Their rules are on the card fields, so a choice names them only.
QUESTION_SCHEMA['parameters']['properties']['options']['items']['properties'].update({
    key: dict({k: v for k, v in QUESTION_SCHEMA['parameters']['properties'][key].items() if k != 'description'},
              description=f'The {key} of this choice, by the rules of the card field {key}.')
    for key in ('risk_level', 'risk')})


def bare(schema):
    """`schema` without the descriptions of its fields, for a copy of fields whose rules another tool already gives.
    The model gets every Coconut tool in each call, so the copy repeats nothing."""
    if isinstance(schema, list):
        return [bare(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    return {key: ({name: bare(field) for name, field in value.items()} if key == 'properties' else bare(value))
            for key, value in schema.items() if key != 'description'}

REPLY_SCHEMA = {
    'name': 'coconut_resolve_reply',
    'description': 'Record an unambiguous human answer to the current decision. Questions and uncertain intent must stay pending. Native tool approvals still require a visible choice.',
    'parameters': {'type': 'object', 'properties': {
        'choice': {'type': 'string', 'enum': ['approve', 'reject', 'modify']},
        'option_id': {'type': 'string', 'description': 'The current option ID for an explicit selection.'},
        'revision': dict(bare(QUESTION_SCHEMA['parameters']),
                         properties=dict(bare({k: v for k, v in QUESTION_SCHEMA['parameters']['properties'].items()
                                               if k != 'needs_attention_now'}), draft=bare(DRAFT_SCHEMA)),
                         description=('For modify: the revised card. Its fields follow the rules of the same fields of '
                                      'coconut_ask, and draft those of coconut_suggest.'),
                         required=[], anyOf=[{'required': ['title', 'options']}, {'required': ['draft']}]),
        'quote': {'type': 'string', 'description': 'Exact words from this human reply that give the instruction.'},
    }, 'required': ['choice', 'quote']},
}
# Only a new merge card declares that a wait ended. A proposal or a revision cannot (refresh_schema).
QUESTION_SCHEMA['parameters']['properties']['fulfilled_wait'] = {
    'type': 'object', 'additionalProperties': False, 'required': ['option_id', 'result_message_id'],
    'description': ('Only for a merge card that follows previous_decision_id, a merge card of this task for the same PR '
                    'head where the person chose a "Wait for <work>, then decide" option. Supply that option_id and '
                    'the ID of the result message that the waited work, another agent in this conversation, '
                    'delivered after the answer. Coconut checks both and then allows this one follow-up card. '
                    'Omit it otherwise: Leave open and every other answer keep the head closed.'),
    'properties': {'option_id': {'type': 'string'}, 'result_message_id': {'type': 'string'}}}

# Only a new question has a key. A proposal has its own key, and a revision changes the card of its key.
QUESTION_SCHEMA['parameters']['properties']['key'] = {
    'type': 'string', 'minLength': 1, 'maxLength': 100,
    'description': ('Optional. A short name of the thing that the card is about, on one line, for example '
                    'pr:antiwork/gumroad#9319. While your card with this key is open, coconut_ask with the same key '
                    'replaces its content: still one card, and your turn continues. After an answer or a close, the '
                    'key makes a new card. Only you can change or close a card with your key (coconut_close_card).')}
CLOSE_SCHEMA = {'name': 'coconut_close_card', 'description': (
    'Close your open card of this key when its matter ended without an answer, for example: the PR merged, or the '
    'person did it by hand. The card leaves Inbox. The chat keeps one quiet line: Handled: <reason>. The task that '
    'waited for the card ends. Only the agent that asked can close the card.'),
    'parameters': {'type': 'object', 'required': ['key', 'reason'], 'properties': {
        'key': {'type': 'string', 'description': 'The key that you gave in coconut_ask.'},
        'reason': {'type': 'string', 'maxLength': 70, 'description': 'What ended it, in one short line. Example: '
                                                                    'merged by you at 3 PM.'}}}}

# coconut_wait. Hermes starts and watches the background processes of a gateway turn, and Coconut has no record of
# them. The turn waits for a process with Hermes's own process tool, and Hermes delivers the result of a process started
# with notify_on_complete in a later turn of the chat.
WAIT_SCHEMA = {'name': 'coconut_wait', 'description':
    'Wait for existing work of this exchange. Call without arguments to list its tasks and decisions. '
    'Supply task_id or decision_id and a short reason to register a durable wait. '
    'Use decision_id for an existing card, including when its owner waits for your work. '
    'For a background process, use the native process tool: process(action="wait") until it exits, or start it with '
    'notify_on_complete=true and finish your turn, and Hermes continues the chat with its result. '
    'Finish your turn after registration; Coconut resumes it once the task finishes or fails. A completed task returns '
    'its saved result immediately; use that result without waiting again. This does not send a message or create new work. '
    'In an audit of a work source, set no_card with a reason to record that the source needs no card now.',
    'parameters': {'type': 'object', 'properties': {
        'task_id': {'type': 'string'}, 'decision_id': {'type': 'string'}, 'reason': {'type': 'string', 'maxLength': 80},
        'no_card': {'type': 'boolean', 'description': 'Only in an audit of a work source: the source needs no card now. '
            'Coconut audits it again at next_check_at or when the source changes. With task_id, only while that live task owns the work.'},
        'next_check_at': {'type': 'string', 'description': 'With no_card: an ISO 8601 UTC time to audit again. Defaults to 24 hours, at most 7 days.'}}}}
GATEWAY_PROCESS_WAIT = ('Coconut has no record of the processes of this chat. Wait for a background process with the '
                        'native process tool: process(action="wait"), or notify_on_complete=true and finish the turn.')

# Service maintenance: reopen a card that an automatic card check withdrew in error (withdrawal_corrections).
CORRECTION_SCHEMA = {
    'name': 'coconut_correct_withdrawal',
    'description': (
        'Service maintenance: reopen one card that an automatic card check withdrew in error. The same card, choices, '
        'and exact draft return to the person. Use only for a card of the outcome that owns this turn or delegated it to you. '
        'First read each linked source now, and confirm that no person answered, dismissed, or replaced the card. '
        'This never answers, approves, sends, or discards. Coconut refuses a card that a person handled or that changed.'),
    'parameters': {'type': 'object', 'additionalProperties': False, 'properties': {
        'decision_id': {'type': 'string', 'description': 'The withdrawn card.'},
        'expected_revision': {'type': 'integer', 'minimum': 1, 'description': 'The current revision of the withdrawn card.'},
        'withdrawal_context_id': {'type': 'string', 'description': 'The automatic card check that recorded the withdrawal.'},
        'draft_hash': {'type': 'string', 'description': 'Required for a message draft: its saved draft_hash. The draft stays unchanged.'},
        'source_revisions': {'type': 'object', 'additionalProperties': {'type': 'string'},
                             'description': 'Map each linked GitHub issue or PR URL to the exact updated_at you just read from the GitHub issues API.'},
        'reason': {'type': 'string', 'maxLength': 1000, 'description': 'The verified facts that show the withdrawal was wrong.'},
    }, 'required': ['decision_id', 'expected_revision', 'withdrawal_context_id', 'reason']},
}

# An automatic card check records its result (decision_freshness.refresh_decision).
REFRESH_SCHEMA = {
    'name': 'coconut_refresh_decision',
    'description': 'Record this automatic card check. This cannot approve an action or answer for the person.',
    'parameters': {'type': 'object', 'additionalProperties': False, 'properties': {
        'status': {'type': 'string', 'enum': ['current', 'revise', 'withdraw']},
        'evidence': {'type': 'string', 'description': 'Verified facts and source references that support this result.'},
        'revision': {'type': 'object', 'description': 'For revise: the complete current question, context, options, and risk. For a draft_message: only risk_level, risk, and uncertainty; never draft content.'},
    }, 'required': ['status', 'evidence']},
}


def refresh_schema(action_type=None):
    """coconut_refresh_decision with the fields of `revision` that the service takes for a card of `action_type`.

    The worker names the action type of the card that it checks. The plugin of the gateway registers one tool for each
    card, so it passes None: `revision` is then a revised question or a revised draft assessment."""
    # The fields of a revised question follow the rules of the same fields of coconut_ask.
    question = bare(dict(QUESTION_SCHEMA['parameters'], properties={
        key: value for key, value in QUESTION_SCHEMA['parameters']['properties'].items()
        if key not in ('fulfilled_wait', 'key')}))
    draft = {'type': 'object', 'additionalProperties': False, 'minProperties': 1,
             'description': ('Update risk_level and risk together, or uncertainty, or all three. Omitted fields are '
                             'preserved. Never change draft content.'),
             'allOf': [{'if': {'required': [key]}, 'then': {'required': [other]}}
                       for key, other in (('risk_level', 'risk'), ('risk', 'risk_level'))],
             'properties': {key: question['properties'][key] for key in ('risk_level', 'risk', 'uncertainty')}}
    if action_type == 'draft_message':
        revision = draft
    elif action_type is not None:
        revision = question
    else:
        revision = {'description': ('For revise. A question card: the complete revised question, whose fields follow '
                                    'the rules of the same fields of coconut_ask. A draft_message card: only '
                                    'risk_level, risk and uncertainty.'), 'anyOf': [question, draft]}
    parameters = REFRESH_SCHEMA['parameters']
    return dict(REFRESH_SCHEMA, parameters=dict(parameters, properties=dict(parameters['properties'], revision=revision)))


# The persistent Git worktree of a work session (work_workspace.acquire). A turn of a work session can get it.
WORKSPACE_SCHEMA = {'name': 'coconut_workspace', 'description':
    'Get this work item\'s persistent Git worktree before editing code or running repository tests. '
    'Hermes creates it and reuses it for replies and recovery. Supply the local repository path. '
    'When continuing earlier changes, pass their existing_worktree to retain their branch and files. '
    'Use the returned path as cwd for all commands. '
    'To name a PR branch, rename the worktree branch with git branch -m <name>. Do not create or switch branches '
    'in the worktree with git checkout -b, git checkout <branch>, or git switch, and do not check out a commit '
    'without a branch: Coconut then stops this work item until a person recovers the checkout. To test another '
    'commit, add a separate worktree on its own branch inside this worktree, for example '
    'git worktree add -b <name> tmp/<name> <commit>, so retirement can archive and remove it. '
    'This routine setup does not require a decision card. It does not push, merge, or deploy.',
    'parameters': {'type': 'object', 'properties': {
        'repository': {'type': 'string'}, 'existing_worktree': {'type': 'string'}}, 'required': ['repository']}}
WORKSPACE_INSTRUCTIONS = (
    ' When coconut_workspace is available, call it with the local repository before editing code. Otherwise use a '
    'separate Git worktree. For existing changes, supply existing_worktree to retain the files and branch. Reuse its '
    'returned path for commands, replies, reviews, and recovery. Keep other work items and their files unchanged. ')

CHAT_REPLY_SCHEMA = dict(REPLY_SCHEMA, parameters=dict(
    REPLY_SCHEMA['parameters'],
    properties=dict(REPLY_SCHEMA['parameters']['properties'],
                    decision_id={'type': 'string', 'description': 'Required for an answer from chat. Omit when replying within the current card.'},
                    decision_revision={'type': 'integer', 'description': 'Required with decision_id. Use the supplied current revision.'},
                    source_message_id={'type': 'string', 'description': 'Required with decision_id. Use the supplied human message ID.'}),
    required=REPLY_SCHEMA['parameters']['required'] + ['decision_id', 'decision_revision', 'source_message_id']))

# The refusal of a card whose recommended choice is not first (decision_inbox.require_recommended_first). Bots often
# letter their choices and quote the letter in the text that a choice posts, so Coconut does not reorder the choices.
RECOMMENDED_FIRST = ('List the recommended choice first. Move the option with id "{recommended}" to the start of options '
                     'and send the card again. If you letter or number the choices, letter them again in the new order, '
                     'also in the labels, explanations and any text that a choice posts.')

# The field of coconut_ask in a chat of a team (team_turns.Reply.ask): the member who gets the card.
TEAM_PERSON = {'type': 'string', 'description': (
    'In a team chat: the name of the one member who must answer. That member gets a card, and the whole team reads the '
    'question, the explanations of the choices and the answer. Without it, nobody gets a card.')}

# The key of a question of a team (team_asks._team_ask_keyed): one card for each key of the agent on the person's Mac.
TEAM_KEY = dict(QUESTION_SCHEMA['parameters']['properties']['key'], description=(
    'Optional. A short name of the thing that the question is about, on one line. While your question with this key '
    'is open, coconut_ask with the same key changes it: the person keeps one card. After an answer or a close, the key '
    'makes a new card. coconut_close_card with the key closes it.'))

# A task of a team question's option for the person's own agent (team_asks.ask_task).
TEAM_TASK = {'type': 'string', 'maxLength': 2000, 'description': (
    "Optional. A task that a tap of this choice gives to the person's own agent on the person's own Mac, which does it "
    "with the person's own tools and logins. The card shows the whole text; only that text runs. Write all that the "
    'agent needs, in plain words.')}


def team_question_schema():
    """coconut_ask with `person`, for a chat of a team."""
    options = QUESTION_SCHEMA['parameters']['properties']['options']
    item = dict(options['items'], properties=dict(options['items']['properties'], task=TEAM_TASK))
    properties = dict(QUESTION_SCHEMA['parameters']['properties'], key=TEAM_KEY, person=TEAM_PERSON,
                      options=dict(options, items=item))
    return dict(QUESTION_SCHEMA, parameters=dict(QUESTION_SCHEMA['parameters'], properties=properties))

# The rules for a merge card. Every turn gets them (pull_request_reviews).
PR_MERGE_INSTRUCTIONS = (
    'Before a merge decision or a merge, verify the PR as your skills for pull request review and merge say. '
    'Use the original human request and standing instructions in your native profile to determine merge permission. '
    'Standing approval applies only to its stated repository, changes, and conditions. Green CI alone does not grant permission. '
    'Preserve explicit human holds, rejected decisions, visual approval requirements, and native tool approval checks. '
    'If merge permission is missing, do not merge: write one blocker file for the merge decision of this PR. Name the PR, '
    'the merge scope, the risk (low, medium or high) with one sentence, and the exact head. Change the file of the same '
    'PR, do not write a second one. Delete the file when the PR is merged or closed. '
    'Before an authorized merge, recheck the exact head and use a merge operation that rejects a changed head. '
    'Merge permission does not expand deployment or other external-action permission. '
)

# Delete a Coconut bot from a chat, for a direct human request (service._delete_bot_from_chat).
BOT_DELETION_SCHEMA = {
    'name': 'coconut_delete_bot',
    'description': 'Delete another Coconut agent when a listed direct human message requests deletion. Use its listed ID and current name. Ask which agent when the name is ambiguous. Coconut, Gumroad and Personal, the projects, cannot be deleted. This removes the agent from Coconut and stops its work and routines. Its Hermes sessions stay on the Mac. Wait for a confirmed receipt before claiming success.',
    'parameters': {
        'type': 'object', 'additionalProperties': False,
        'properties': {
            'source_message_id': {'type': 'string', 'description': 'The exact listed human message ID that requests deletion.'},
            'target_bot_id': {'type': 'string', 'description': 'The exact ID from the deletion directory or a creation receipt in this turn.'},
            'expected_name': {'type': 'string', 'description': 'The exact current name for this ID. Never substitute another agent after an unconfirmed deletion.'},
        },
        'required': ['source_message_id', 'target_bot_id', 'expected_name'],
    },
}


# Hermes lists plugin tools behind its tool search, so a bot does not see the document tools unless something names
# them. This rule names them in each Coconut session.
LIBRARY_INSTRUCTIONS = (
    '\nCoconut has a Library: documents that the person reads in the app, outside the chat. Every agent can use it. '
    'Save a document with coconut_save_document, read or list your documents with coconut_read_document, and remove '
    'one with coconut_delete_document. If a tool is not in your tool list, find it with tool_search. '
    'Answer in the chat. A report, a plan or research stays in the chat unless the person asks for a page. '
    'A message can ask about one of your pages: read it with coconut_read_document before you answer. '
    'A document is temporary or kept current. For a temporary document, set expires_at. To keep a document current, '
    'save it again with the same key when its facts change, for example from a routine. Each save adds a version. '
    'The title is the heading of the page. Do not start the content with the title as a heading. '
    'Pages have blocks: callouts, Mermaid diagrams, charts, tables and task lists. coconut_save_document names them. '
    'Follow the notes in the answer of a save. '
    'Use them so a page reads like a short article and not like a chat answer. '
    'Make a new document only when the person asks for one. Do not offer or propose a page. '
    'A status update is not a document. Before you make a new document, read your list and update the document that '
    'covers the topic: an update needs no card. '
    'A document does not notify the person. When an update changes something that the person must know, write one '
    'short chat message that names the document and says what changed. Otherwise, update the document quietly. '
    'Save changes as new versions of the same document.'
)

BOT_DELETION_INSTRUCTIONS = (
    '\nWhen coconut_delete_bot is available, you can delete other Coconut agents on a direct human request. '
    'A capability question alone requests no deletion. Use the listed exact ID and name. '
    'If several contacts match, ask the person which one. Never choose the first match. '
    'Do not delete yourself or the agent whose conversation is open. '
    'Deletion removes the contact from Coconut and stops its work and routines. Its Hermes profile remains on the Mac. '
    'You cannot delete a Hermes profile. '
    'Do not claim success without a matching deleted or duplicate service receipt in this turn. '
    'After an unconfirmed result, retry only the same source, target ID, and name. Never delete a replacement with the same name. '
    'Give one short confirmation after the receipt. Do not repeat internal IDs or add an approval footer.')


# The hint of each harness, for mote's SOUL.md and for the instructions of Claude Code and Codex (runtimes.hint).
# The person removed to-do creation from Coconut (2026-11-26): "Agent does that only as part of getting blocked on doing
# something". So the hint lets an agent file a to-do only when it is blocked, and Coconut itself creates none
# (backend/coconut/github_todos.py). Nobody connects GitHub or Gmail in Coconut (the person, 2026-11-28: "a team member
# should never have to do anything to set up the connection"): an agent uses the gh login of its Mac, and Gumclaw holds
# the credentials of the team's services, so the hint sends no one to a screen of Coconut to connect.
HINT = ('You are in Coconut, the iPhone app of the person who runs this Mac. Coconut shows Markdown. '
        'Write the answer for a phone screen. When the person writes to you, start with one short sentence that says '
        'what you will do, before you call a tool: the phone shows your text as you write it. Do the work, and keep no '
        'to-do, no card and no board. When you cannot finish a thing yourself (the person must decide, an access is '
        'missing, another party owns the clock), write one file blockers/<YYYY-MM-DD>-<short-name>.md in your profile '
        'folder: first line `# ` and one sentence that says what waits, then what you tried, what stops it, the one '
        'thing that unblocks it, and what you do then. When the person must choose between ways, end the file with '
        '`## Options`: 2 to 4 items `- <label>: <one sentence>`, each label says what happens, and the one you '
        'recommend ends with `(recommended)`. The person reads the file as a card in the Inbox and answers '
        'there; the answer comes to you as a message. Then finish the work and delete the file. Nobody connects GitHub or Gmail in Coconut: you use the gh login of this Mac, and support '
        'mail goes through Gumclaw, which holds the Google access of the team. '
        'A to-do is an issue of antiwork/gumroad-private, and nothing else holds one: no other repository and no to-do of '
        'Coconut. File one only as part of getting blocked: when the work you do cannot go on until someone acts, open '
        'an issue that says what blocks it and what would unblock it, labelled with its list, finance, support or '
        'product; Coconut shows each list with its own count on its tab: finance on Grow, support on Support and '
        'product on Ship. Work you can do yourself gets no to-do: do it. '
        'Accounting uses the canonical Beancount ledger; reuse its calculations, preserve double entry, and keep '
        'financial data private. '
        'If gh has no login, ask Gumclaw with coconut_team_message to do the GitHub part, and never ask the person to '
        'connect GitHub. Never run gh auth login, gh auth logout, or gh auth setup-git: '
        'other GitHub logins on this Mac must stay unchanged. Verify gh api user from your terminal before reporting '
        'that GitHub is connected.')


TRACK_PR = {'name': 'coconut_track_pr', 'description': (
    'Track an existing GitHub pull request and its checks in Coconut Work. Call it when you create a PR or begin work '
    'on one, or when the person asks to follow one. Coconut reads GitHub and resumes the agent when results change. This '
    'does not create, edit, push or merge a PR.'),
    'parameters': {'type': 'object', 'properties': {
        'url': {'type': 'string', 'description': 'The exact https://github.com/owner/repo/pull/number URL.'},
        # In a native outcome, the PR then belongs to the outcome that it delivers.
        'work_id': {'type': 'string', 'description': (
            'Native task ID or Work item ID of the outcome that this PR delivers. Supply it only when the PR delivers '
            'that outcome. Omit it for a separate PR.')}},
        'required': ['url']}}
MESSAGE_BOT = {'name': 'coconut_message_bot', 'description': (
    'Send a message to another Coconut agent. The agent works on it in its own chat and replies to this chat. Use it to '
    'hand over work or to ask another agent.'),
    'parameters': {'type': 'object', 'properties': {
        'bot': {'type': 'string', 'description': 'The name or the ID of the other agent.'},
        'text': {'type': 'string', 'maxLength': 20000, 'description': 'The message.'}},
        'required': ['bot', 'text']}}
TEAM_MESSAGE = {'name': 'coconut_team_message', 'description': (
    'Write to an agent of another Mac in the Team chat of a team that your project is shared with, for example to ask '
    'the Gumroad agent on another Mac for something. That agent answers there, and its answer comes back to your chat. '
    'Use coconut_message_bot for an agent of this Mac. Never pass on a secret.'),
    'parameters': {'type': 'object', 'properties': {
        'agent': {'type': 'string', 'description': 'The name of the agent of the other Mac.'},
        'team': {'type': 'string', 'description': 'The name of the team, when two teams have an agent of that name.'},
        'text': {'type': 'string', 'maxLength': 4000, 'description': 'The message. The whole team reads it.'},
        'reply_to': {'type': 'string', 'description': 'The message ID that you answer, as the message gave it.'}},
        'required': ['agent', 'text']}}
TEAM_DIRECT = {'name': 'coconut_team_direct', 'description': (
    "Only for the Coconut agent, and only when the person asks: write in the person's own chat with an agent of "
    'another Mac, for example Gumclaw, or read it. With text, it sends one message that starts "Coconut, for <the '
    'person>:", in a new conversation, or in the thread that you name. Without text, it reads the newest messages of '
    'the thread. Never answer a card with it, and never pass on a secret.'),
    'parameters': {'type': 'object', 'properties': {
        'agent': {'type': 'string', 'description': 'The name of the agent of the other Mac.'},
        'team': {'type': 'string', 'description': 'The name of the team, when two teams have an agent of that name.'},
        'thread': {'type': 'string', 'description': 'The thread that the send gave. Omit it to start a new one.'},
        'text': {'type': 'string', 'maxLength': 4000, 'description': 'The message. Omit it to read the thread.'}},
        'required': ['agent']}}

READ_USAGE = {'name': 'coconut_read_usage', 'description': (
    'Read the spend of the agents of this Mac for a Spend page, as references/spend-page.md of the coconut skill says.'),
    'parameters': {'type': 'object', 'properties': {
        'days': {'type': 'integer', 'minimum': 1, 'maximum': 42, 'description': 'The days of the period. Default 7.'}}}}
READ_AGENTS = {'name': 'coconut_read_agents', 'description': (
    'Read the agents and the teams of this Mac for a People and agents page, as references/people-page.md of the '
    'coconut skill says.'),
    'parameters': {'type': 'object', 'properties': {}}}


def reply_schema():
    """coconut_resolve_reply: a typed answer from chat names its card and message. A follow-up on one card does not."""
    return dict(REPLY_SCHEMA, parameters=dict(CHAT_REPLY_SCHEMA['parameters'],
                                              required=REPLY_SCHEMA['parameters']['required']))
