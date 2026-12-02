"""Coconut has three projects, Coconut, Gumroad and Personal, and each is served by its own Hermes profile.

A project is a bot without `chat_of`. Its chats are bots with `chat_of` (agent_chats.py), each a Hermes session of its
own on the project's profile. Nobody creates a project: the service makes the bot of a project once, when one of its profile
folders exists and no bot runs on it (`_ensure_projects`). Personal and Coconut are on every Mac with a person: without a
profile of their own they run on the Hermes home, the `default` profile, which every Coconut has. Coconut creates no
profile, scans no profile folder, and deletes no profile.

The `profiles` table (profile_registry) maps each bot to the Hermes home that runs it. A bot of an earlier release that
is no project keeps its row and its chats, and the Swift apps list it under no project. It takes new chats as a project
does (agent_chats._new_chat), but only the Exact app offers them.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
import subprocess

from . import profile_registry
from .profiles import SKILLS

LOG = logging.getLogger(__name__)
COMMAND_SECONDS = 300
# The projects: a key, the name, and the Hermes profiles that can serve it, first match wins. `default` is the Hermes
# home. The Coconut project is the Coconut chat (coconut_chat.py). Personal ran on `home` in earlier releases.
PROJECTS = (('coconut', 'Coconut', ('coconut',)), ('gumroad', 'Gumroad', ('gumroad',)),
            ('personal', 'Personal', ('personal', 'home', profile_registry.DEFAULT)))
ONLY_PROJECTS = 'Coconut has three projects, Coconut, Gumroad and Personal. Start a new chat in one of them.'
PROJECTS_STAY = 'Coconut, Gumroad and Personal stay: they are the projects of Coconut.'
SHARED_SETTINGS = ('A project has no settings of its own in Coconut. Change the model and the access in the Coconut '
                   'chat.')
# The fields that only a per-agent setting gave one bot.
PROFILE_FIELDS = ('instructions', 'approval_override', 'worker_limit')


class BotProfiles:
    def _init_profiles(self, hermes_home) -> None:
        # Without a Hermes home (fixture mode), the one profile lives in <data>/hermes.
        self.uses_hermes = hermes_home is not None
        self.hermes_home = Path(hermes_home).expanduser().absolute() if hermes_home else self.root / 'hermes'
        profile_registry.ensure_table(self.db)
        # One dict, shared with the provider and the model catalog, holds the table in this process.
        self.profiles.rows = profile_registry.rows(self.db)
        catalog = getattr(self.provider, 'catalog', None)
        for target in (self.provider, catalog):
            if target is not None:
                try:
                    target.profile_rows = self.profiles.rows
                except AttributeError:
                    pass
        if self.uses_hermes and hasattr(catalog, 'use_hermes_home'):
            # The settings are those of the one profile, `<Hermes home>/config.yaml`.
            catalog.use_hermes_home(self.hermes_home)

    def _reload_profile_rows(self) -> None:
        """Follow the table after a rolled back transaction. Other threads read the dict, so it never becomes empty."""
        fresh = profile_registry.rows(self.db)
        self.profiles.rows.update(fresh)
        for bot_id in set(self.profiles.rows) - set(fresh):
            self.profiles.rows.pop(bot_id, None)

    def _write_profile_row(self, row: dict) -> None:
        profile_registry.write(self.db, row)
        self.profiles.rows[row['bot_id']] = dict(row, home=str(row['home']))

    def _attach_profile(self, bot: dict, profile: dict) -> None:
        """Run the bot on `profile` ({name, home})."""
        self._write_profile_row(dict(bot_id=bot['id'], name=profile['name'], home=profile['home'], state='active'))
        bot.update(profile=profile['name'], profile_state='active')

    def _remove_profile_row(self, bot_id: str) -> None:
        """Remove from Coconut: the row stays `removed`. Hermes keeps the sessions of the chat."""
        row = self.profiles.rows.get(bot_id)
        if row is not None and row['state'] != 'removed':
            self._write_profile_row(dict(row, state='removed', seen_at=profile_registry.now()))

    def _check_shared_settings(self, data: dict) -> None:
        """Refuse a setting of one project that only a profile of its own could hold. Older apps still send them."""
        from .service_base import ServiceError
        if not isinstance(data, dict):
            return
        if data.get('model_override') is not None or any(field in data for field in PROFILE_FIELDS):
            raise ServiceError(409, SHARED_SETTINGS)

    def _project_ids(self) -> dict[str, str]:
        """The bot of each project: {bot ID: project key}. The Coconut project is the bot with the mark `coconut_chat`.
        Else a project is the oldest bot without `chat_of` that runs on one of the project's profiles, the first
        profile in PROJECTS first. A bot serves one project at most."""
        bots = sorted((bot for bot in self._all('bots') if not bot.get('chat_of') and not bot.get('_deleted')
                       and (row := self.profiles.rows.get(bot['id'])) and row['state'] == 'active'),
                      key=lambda bot: bot.get('created_at') or '')
        # The Coconut agent can run on the Hermes home (_ensure_projects), so its mark finds it, not its profile.
        found = next(({bot['id']: 'coconut'} for bot in bots if bot.get('coconut_chat')), {})
        for key, _, names in PROJECTS:
            if key in found.values():
                continue
            for name in names:
                match = next((bot for bot in bots if bot['id'] not in found
                              and self.profiles.rows[bot['id']]['name'] == name), None)
                if match:
                    found[match['id']] = key
                    break
        return found

    def _is_project(self, bot_id: str) -> bool:
        return bot_id in self._project_ids()

    def _project_home(self, names) -> tuple[str, Path] | None:
        """The first profile of a project that exists: (name, folder). Without Hermes (fixture mode), the
        last profile, the one that a fresh install has, lives in <data>/hermes."""
        for name in names:
            home = self.hermes_home if name == profile_registry.DEFAULT else self.hermes_home / 'profiles' / name
            if not self.uses_hermes and name == names[-1]:
                home.mkdir(parents=True, exist_ok=True, mode=0o700)
            if home.is_dir():
                return name, home
        return None

    def _ensure_projects(self) -> None:
        """Make the bot of each project that has a profile and no bot yet, and mark the Coconut project as the Coconut
        chat. The caller holds the transaction."""
        from .service_base import now, uid
        projects = {key: bot_id for bot_id, key in self._project_ids().items()}
        # The Coconut agent is on every Mac with a person: without its profile it runs on the Hermes home, as Personal
        # can. Its mark keeps it the Coconut agent after that (_project_ids). It comes after Personal, so the oldest
        # row of the home stays Personal's, which answers a request that names only the home (_gateway_profile).
        for key, title, names in PROJECTS + (('coconut', 'Coconut', (profile_registry.DEFAULT,)),):
            if key in projects:
                continue
            found = self._project_home(names)
            if found is None and key == 'coconut' and names != (profile_registry.DEFAULT,):
                continue
            if found is None:
                LOG.warning('No Hermes profile serves the project %s.', title)
                continue
            # Older apps read `avatar` and `color`. A project has no face, so both stay empty.
            bot = dict(id=uid(), session_id=uid(), name=title, role='', avatar='', color='', instructions='',
                       notifications=True, status='idle', last_message='', unread_count=0, last_read_message_id=None,
                       archived=False, pinned=False, created_at=now(), model_override=None)
            bot['profile_id'] = bot['id']
            self._attach_profile(bot, dict(name=found[0], home=str(found[1])))
            self._put('bots', bot)
            self._event('bot.created', bot, bot['id'])
            projects[key] = bot['id']
        coconut = projects.get('coconut')
        for bot in self._all('bots'):
            marked = bot['id'] == coconut
            if bool(bot.get('coconut_chat')) != marked and not bot.get('chat_of'):
                if marked:
                    bot['coconut_chat'] = True
                else:
                    bot.pop('coconut_chat', None)
                self._put('bots', bot)

    def _refuse_project_removal(self, bot_id: str, data: dict | None = None) -> None:
        """A project stays: no archive and no delete. A chat of a project can go."""
        from .service_base import ServiceError
        if self._is_project(bot_id) and (data is None or data.get('archived') is True):
            raise ServiceError(409, PROJECTS_STAY)

    def agent_tool(self, method: str, path: str, data, turn: str = '') -> dict:
        """`coconut agent` (mac/Sources/CoconutKit/AgentCommand.swift), on the main listener with the token of the bridge
        file. GET /v1/agents lists the agents of this Mac. PATCH /v1/agents/<id> with only `archived` is Delete and
        Restore of the Exact app (exact/app.ts, archiveChat): the same PATCH /v1/bots/<id>, with the same refusals. It
        archives: the folder, the chats and the pages stay, the routines stop and the work waits until a restore.
        POST /v1/agents/<id>/usage records a run that Coconut did not start (usage.record_outside_run).

        The token of the bridge file is the token of every process of this Mac's user, so it names no turn. The tool
        sends the COCONUT_TURN of a runner turn (`turn`). A turn of mail from another Mac, or work that it started, is
        refused, as for coconut_read_agents (gateway_chat._gateway_tool). A shell can drop the variable: this keeps a
        model from acting on mail by mistake. It does not guard against this Mac's own user."""
        from uuid import uuid4
        from .service_base import ServiceError
        task_id = self.gateway_bridge.task_of(turn) if turn else None
        if task_id is not None:
            with self.lock:
                task = self._get('tasks', task_id)
            if task.get('_agent_mail') or task.get('_outside_origin'):
                raise ServiceError(403, "Only the person or this Mac's own agents do this. Ask the person.")
        elif turn and not path.endswith('/usage'):
            # A turn that ended does not list or delete agents. The usage of a helper is often sent after its turn.
            raise ServiceError(409, 'This Coconut turn no longer runs.')
        parts = path.strip('/').split('/')
        if method == 'GET' and parts == ['v1', 'agents']:
            return {'agents': self._tool_agents()}
        if method == 'PATCH' and len(parts) == 3 and isinstance(data, dict) \
                and set(data) in ({'archived'}, {'archived', 'name'}) and isinstance(data['archived'], bool):
            agent = next((agent for agent in self._tool_agents() if agent['id'] == parts[2]), None)
            if agent is None:
                raise ServiceError(404, 'No agent of this Mac has this ID. Run coconut agent to see them.')
            # The name that the person confirmed: an agent renamed since then changes nothing.
            if 'name' in data and data['name'] != agent['name']:
                raise ServiceError(409, f'The agent with this ID is called {agent["name"]} now. Nothing changed.')
            self.mutate('PATCH', '/v1/bots/' + parts[2], {'archived': data['archived']}, str(uuid4()), 'coconut-tool')
            return {'agent': next(agent for agent in self._tool_agents() if agent['id'] == parts[2])}
        if method == 'POST' and len(parts) == 4 and parts[3] == 'usage':
            return self.record_outside_run(parts[2], data)
        raise ServiceError(404, 'This route was not found.')

    def _tool_agents(self) -> list[dict]:
        """Each agent of this Mac (a bot without `chat_of`): what a delete archives, stops and holds."""
        from .coconut_chat import view as named
        from .profiles import ProfileError
        hermes_job = lambda routine: not str(routine.get('_native_id') or 'calendar:').startswith('calendar:')
        with self._read_view() as view, view._read_transaction():
            projects = view._project_ids()
            routines, tasks = view._all('routines'), view._all('tasks')
            own = lambda bot: [routine for routine in routines if routine['bot_id'] == bot['id']
                               and routine.get('enabled') and not routine.get('_deleted')]
            mine = lambda bot: [task for task in tasks if task['status'] in self.ACTIVE
                                and bot['id'] in (task['bot_id'], task['conversation_bot_id'])]
            agents = []
            for bot in view._all('bots'):
                if bot.get('_deleted') or bot.get('chat_of'):
                    continue
                try:
                    folder = str(view.profiles.existing_home(bot))
                except ProfileError:
                    folder = None
                stays = projects.get(bot['id'])
                agents.append(dict(
                    id=bot['id'], name=named(view, bot, dict(bot))['name'], folder=folder,
                    state='deleted' if bot.get('archived') else 'active',
                    stays=None if stays is None else ('The Coconut agent stays: it is where you change Coconut.'
                                                      if stays == 'coconut' else PROJECTS_STAY),
                    # Coconut's clock skips the routines of an archived agent. Hermes runs its own jobs all the same.
                    routines=[routine['name'] for routine in own(bot) if not hermes_job(routine)],
                    hermes_jobs=[routine['name'] for routine in own(bot) if hermes_job(routine)],
                    # A turn that runs now goes to its end. The dispatch starts no other work of an archived agent.
                    waiting=[task.get('title') or task['id'] for task in mine(bot) if task['status'] != 'working'],
                    running=[task.get('title') or task['id'] for task in mine(bot) if task['status'] == 'working']))
        # A team gets no archived agent: the team sync takes its shared pages away from the other members.
        store = getattr(self, 'team_store', None)
        with self.lock:
            for agent in agents:
                agent['shared'] = bool(store and store.shared(agent['id']))
        return agents

    def agents_summary(self) -> dict:
        """coconut_read_agents: the agents and the teams of this Mac, for a People and agents page. The tool gives the
        facts; the guide (skills/coconut/references/people-page.md) says what the page shows. It reads records that no
        other tool reaches: the folder of each agent (the profiles table), the routines and the pages of every agent,
        and the models and the turns of the last 30 days in the usage record of every harness (usage_report)."""
        from . import runtimes
        from .coconut_chat import view as named
        from .profiles import ProfileError
        from .team_usage import USAGE_DAYS
        usage, agents = self.usage_report(USAGE_DAYS)['agents'], []
        with self._read_view() as view, view._read_transaction():
            bots = [bot for bot in view._all('bots') if not bot.get('_deleted')]
            agent_of = {bot['id']: bot.get('chat_of') or bot['id'] for bot in bots}
            # A one-time routine that ran stays in Hermes for some days. The app does not show it.
            routines = [routine for routine in view._all('routines')
                        if not routine.get('_deleted') and routine.get('state') != 'completed']
            for bot in (bot for bot in bots if not bot.get('chat_of')):
                try:
                    folder = str(view.profiles.existing_home(bot))
                except ProfileError:
                    folder = None
                # An agent whose usage store cannot be read now has no `days`: its turns are null, not 0.
                days = usage.get(bot['id'], {}).get('days', [])[-30:]
                tokens = {}
                for row in usage.get(bot['id'], {}).get('rows', ()):
                    if days and row['day'] >= days[0]['day']:
                        model = row['model'] or 'unknown model'
                        tokens[model] = tokens.get(model, 0) + row['tokens']
                idle = [len(days) - 1 - index for index, day in enumerate(days) if day['turns']]
                agents.append(dict(
                    name=named(view, bot, dict(bot))['name'], archived=bool(bot.get('archived')), folder=folder,
                    models=sorted(tokens, key=tokens.get, reverse=True), turns=sum(day['turns'] for day in days) if days else None,
                    last_turn_days=idle[-1] if idle else None,
                    routines=[dict(name=routine['name'], when=routine.get('cron') or routine.get('run_at'),
                                   paused=not routine.get('enabled', True))
                              for routine in routines if agent_of.get(routine['bot_id']) == bot['id']],
                    pages=[{key: page.get(key) for key in ('key', 'title', 'audience')}
                           for page in view._read_pages(bot['id'], {})['documents']]))
        # The teams as the Team screen shows them to the person: only the agents that a member shared with the team.
        rooms = self.team_rooms()['rooms'] if hasattr(self, 'team_store') else []
        teams = [dict(name=room['name'], people=[dict(name=member['name'], this_mac=member['this_mac'],
                                                      team_only=member['bot_only']) for member in room['members']],
                      agents=[dict(name=bot['name'], member=bot['member_name'], this_mac=bot['this_mac'],
                                   open=bot['open']) for bot in room['bots']])
                 for room in rooms if room['state'] == 'active']
        agents.sort(key=lambda agent: (agent['archived'], -(agent['turns'] or 0), agent['name'].casefold()))
        live = [agent for agent in agents if not agent['archived']]
        totals = dict(agents=len(live), routines=sum(len(agent['routines']) for agent in live),
                      pages=sum(len(agent['pages']) for agent in live),
                      people=len({person['name'] for team in teams for person in team['people']
                                  if not person['team_only']}),
                      team_agents=len({(agent['member'], agent['name']) for team in teams for agent in team['agents']
                                       if not agent['this_mac']}))
        return dict(harness=runtimes.current(self), days=30, totals=totals, agents=agents, teams=teams)

    def _start_hermes_entries(self) -> None:
        """Set Coconut's own entries in the Hermes home again, in the background, at each start.

        The entries are the skills folder in `skills.external_dirs` and the `coconut` gateway platform (skill_dirs.py,
        gateway_plugin.py), and the provider keys that the `.env` lacks (model_keys.py). Only these keys change. A
        failure is a warning: the service starts all the same.
        """
        python, source = getattr(self.provider, 'python', None), getattr(self.provider, 'hermes_root', None)
        if self.uses_hermes and python and source:
            import threading
            self.hermes_entries = threading.Thread(target=self._set_hermes_entries, args=(python, source),
                                                   name='coconut-hermes-entries', daemon=True)
            self.hermes_entries.start()

    def _set_hermes_entries(self, python, source) -> bool:
        from .hermes_runtime import NO_LAZY_INSTALLS
        environment = {key: os.environ[key] for key in ('PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'TMPDIR')
                       if key in os.environ}
        environment.update(NO_LAZY_INSTALLS, HERMES_HOME=str(self.hermes_home), HERMES_DISABLE_TELEMETRY='1',
                           # Earlier versions saved model keys here. The edit moves them into the Hermes profiles.
                           COCONUT_SAVED_MODEL_KEYS=str(self.root / 'credentials.json'))
        try:
            result = subprocess.run([str(python), '-I', '-B', str(Path(__file__).with_name('skill_dirs.py')), 'add',
                                     str(source), str(SKILLS), str(self.hermes_home)], env=environment,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=COMMAND_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as error:
            LOG.warning('Coconut could not set its entries in the Hermes profiles: %s', error)
            return False
        if result.returncode:
            LOG.warning('Coconut could not set all its entries in the Hermes profiles: %s',
                        (result.stdout + result.stderr)[-2000:])
            return False
        changed = [line for line in result.stdout.splitlines() if not line.endswith('unchanged')]
        if changed:
            LOG.info('Coconut set its entries in the Hermes profiles again: %s', '; '.join(changed))
        return True
