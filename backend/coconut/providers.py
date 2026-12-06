"""Execution adapters. The service owns decisions, permissions, and file writes.

FixtureProvider runs each turn of fixture mode with scripted answers. MoteProvider (mote_provider.py) is the provider
of a service that runs its agents."""

from __future__ import annotations

import re
from pathlib import Path

class FixtureProvider:
    """Deterministic service fixture. This class never runs the harness or a model."""

    name = 'fixture'
    ready = True
    model = 'Deterministic fixture'

    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir).expanduser().resolve()

    def configure(self, *, model: str, base_url: str | None = None):
        pass

    def start_task(self, task, bot, history, emit):
        prompt = next((m.get('text', '') for m in reversed(history) if m.get('role') == 'user' and m.get('task_id') == task['id']), task.get('title', ''))
        if self._team_milestone(task, bot, prompt, emit):
            return
        if re.search(r'^\s*(create|write|draft|prepare)\b', prompt, re.I):
            match = re.search(r'\b([\w-]+\.(?:md|txt|json|csv))\b', prompt)
            filename = match.group(1) if match else 'morning-note.md'
            emit('decision', self.proposal(filename, '# Morning review\n\nThe independent check is complete. Review this proposed file before saving it.\n'))
            return
        text = 'Fixture: 17 × 19 = 323. The check is complete.'
        emit('text_delta', {'text': text})
        emit('completed', {'summary': 'Complete.'})

    @staticmethod
    def _team_milestone(task, agent, prompt, emit):
        from .native_conversation import explicit_bot_messages
        incoming = explicit_bot_messages(task)
        message = incoming[-1] if incoming else None
        text = message['text'] if message else prompt
        if text.startswith('TEAM_MILESTONE_RESULT:'):
            emit('text_delta', {'text': 'Fixture: Lin reports that 17 × 19 = 323.'})
            emit('completed', {'summary': 'Fixture: the team result is ready.'})
            return True
        if not text.startswith(('TEAM_MILESTONE_HANDOFF:', 'TEAM_MILESTONE_REQUEST:')):
            return False
        directory = [peer for peer in task.get('_available_bots', [])
                     if isinstance(peer, dict) and peer.get('id') != agent.get('id')]
        if text.startswith('TEAM_MILESTONE_REQUEST:') and message:
            target = message['sender_bot_id']
            shared = 'TEAM_MILESTONE_RESULT: 17 multiplied by 19 equals 323.'
        else:
            target = next((peer['id'] for peer in directory if peer['name'] == 'Lin'), None)
            if target is None:
                raise ValueError('The fixture milestone needs an available agent named Lin.')
            shared = 'TEAM_MILESTONE_REQUEST: What is 17 multiplied by 19? Send the result to this message sender once. Do not acknowledge the result.'
        receipt = emit('bot_message', {'target_bot_id': target, 'text': shared})
        status = receipt.get('status', 'unconfirmed') if isinstance(receipt, dict) else 'unconfirmed'
        emit('completed', {'summary': 'Fixture: message delivery is ' + status + '.'})
        return True

    @staticmethod
    def proposal(filename, content):
        """A file card with three choices, in the shape that the service records."""
        options = [
            {'id': 'full', 'label': 'Full note', 'explanation': 'Keep all proposed details.', 'answer': 'approve',
             'action': {'type': 'create_file', 'filename': filename, 'content': content}},
            {'id': 'brief', 'label': 'Brief note', 'explanation': 'Keep one short review note.', 'answer': 'approve',
             'action': {'type': 'create_file', 'filename': filename, 'content': 'Morning review is ready for human review.\n'}},
            {'id': 'skip', 'label': 'Do not save', 'explanation': 'Finish without creating this file.', 'answer': 'reject'},
        ]
        return {
            'title': 'Review the morning note',
            'explanation': 'Choose the full note or a brief version before the service saves it.',
            'action_type': 'create_file', 'resource': filename,
            'consequences': 'An approved choice creates its exact file in Coconut storage. Reject saves nothing. '
                            'Modify requests a new proposal.',
            'recommended': 'approve', 'predicted_choice': 'approve',
            'recommended_option_id': 'full', 'predicted_option_id': 'full',
            'options': options, 'action': options[0]['action'],
        }

    def resume_task(self, task, bot, history, decision, emit):
        if decision['status'] == 'replied':
            emit('text_delta', {'text': 'Fixture reply: I received your message. No action ran.'})
            emit('completed', {'summary': 'Reply handled.'})
            return
        if decision['status'] == 'modified':
            action = decision['action']
            content = action['content'] + '\nRequested change: ' + (decision.get('correction') or '') + '\n'
            emit('decision', self.proposal(action['filename'], content))
            return
        if decision['status'] != 'executed':
            raise RuntimeError('The service has not confirmed execution.')
        emit('text_delta', {'text': 'The file is ready. Its execution receipt prevents a repeated write.'})
        emit('completed', {'summary': 'Ready to review.'})

    def answer_context(self, task, bot, history, question, emit):
        proposal = task.get('pending_decision', {})
        resource = proposal.get('resource', 'the proposed file')
        emit('text_delta', {'text': f'Fixture context: approval saves {resource} in Coconut storage. It does not send or publish it. The decision remains pending.'})

    def cancel_task(self, task_id):
        pass



# The agent runner runs each turn of a service with an agent folder (gateway_chat). Coconut has no worker of its own.
