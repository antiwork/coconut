"""The provider of a service that runs its agents on mote, without Hermes.

`--provider mote` starts the service with it, on the Python of the Mac: the service needs no Hermes install, no Hermes
gateway and no Hermes Python. It is the provider of a Mac without Hermes (server.main).

What it gives the service:

- The folder of each agent: the profile folder of its row (profiles.HermesProfiles), which holds SOUL.md, the memory,
  the skills, the routines (`calendar/`) and the blocker files (`blockers/`). The mote home of the agent is in that
  folder (mote_runtime.home_of).
- The turns: each turn goes to the bridge of the mote home of its agent, which the runner of this service takes
  (gateway_chat._run_in_gateway, runner.py). No turn can run on Hermes, so a turn that only Hermes can take fails with
  NO_HERMES.
- The models: the default is the model of config.json of the settings home (MoteCatalog), and the list is its `models`.
  mote reads its key from the file of the harness (runtimes.env_file) or from the environment of the service.
- The routines: the calendar files of the profile folders, which Coconut's clock runs (calendar_routines.py).
- The settings that only Hermes has (approval modes, fallback models, helpers of a task, MCP servers, budgets) are
  empty, and a change of one is refused with NOT_ON_MOTE.

It has no Kanban board (`native_board`) and no native outcomes: an agent on mote does the work in its turn, and what it
cannot finish is a blocker file (blockers.py).
"""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from uuid import UUID

from .providers import FixtureProvider

NAME = 'mote'
NO_HERMES = ('This service runs its agents on mote and has no Hermes, so it cannot run this turn. '
             'Ask in the chat of the agent instead.')
NOT_ON_MOTE = 'This setting belongs to Hermes. A service on mote does not have it.'
MODEL_FIELDS = ('model', 'provider', 'reasoning_effort')
# mote takes these efforts (`effort` of config.json).
EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max']
SOURCE = 'mote config.json'


class MoteCatalogError(ValueError):
    pass


def _read(path: Path) -> dict:
    from .profiles import ProfileError, read_regular
    try:
        value = json.loads(read_regular(path, 'config.json', limit=65536, kind='The mote config'))
    except (OSError, ValueError, ProfileError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def _text(value) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def rows(config: dict) -> list[dict]:
    """The models of a mote config: its default and each entry of `models`, one row for each model and provider."""
    provider = _text(config.get('provider')) or 'anthropic'
    found, seen = [], set()
    entries = [dict(model=config.get('model'))] + [value for value in (config.get('models') or {}).values()
                                                   if isinstance(value, dict)]
    for entry in entries:
        model = _text(entry.get('model'))
        slug = _text(entry.get('provider')) or provider
        if model is None or (slug, model) in seen:
            continue
        seen.add((slug, model))
        found.append({'id': model, 'name': model, 'provider': slug,
                      'base_url': _text(entry.get('base_url')) or _text(config.get('base_url')),
                      'reasoning_efforts': list(EFFORTS), 'default_reasoning_effort': _text(config.get('effort')),
                      'configured': True, 'source': 'mote'})
    return found


class MoteCatalog:
    """The models and the profile folders of a service on mote. It reads files only, so each read is cheap."""

    on_change = None
    profile_rows = None

    def __init__(self, data_dir, home=None):
        self.data_dir = Path(data_dir)
        # The folder of the shared settings: the home of the default profile (use_hermes_home sets it).
        self.home = Path(home) if home else self.data_dir / 'hermes'

    def use_hermes_home(self, home) -> None:
        self.home = Path(home)

    def _settings(self) -> Path:
        from .mote_runtime import home_of
        return home_of(self.home) / 'config.json'

    def _profile_home(self, bot_id, *, write=False):
        if not isinstance(bot_id, str) or str(UUID(bot_id)) != bot_id:
            raise MoteCatalogError('The profile ID of the agent is invalid.')
        from .profiles import HermesProfiles, ProfileError
        profiles = HermesProfiles(self.data_dir, self.profile_rows)
        try:
            return profiles.existing_home({'id': bot_id}) if write else profiles.home({'id': bot_id})
        except ProfileError as error:
            raise MoteCatalogError(str(error)) from None

    def get(self, refresh=False, background=True) -> dict:
        config = _read(self._settings())
        models = rows(config)
        default = models[0] if _text(config.get('model')) and models else None
        return {'default': {'model': default['id'] if default else '', 'provider': default['provider'] if default else '',
                            'base_url': default['base_url'] if default else None,
                            'reasoning_effort': _text(config.get('effort')), 'configured': bool(default),
                            'supported': True},
                'models': models, 'model_source': SOURCE, 'default_source': SOURCE, 'effort_source': SOURCE,
                'available': bool(default), 'default_configured': bool(default), 'loading': False,
                **({} if default else {'error': f'mote has no model yet. Set `model` in {self._settings()}.'})}

    def refresh_if_old(self, after) -> None:
        pass

    def get_for_validation(self) -> dict:
        catalog = self.get()
        if catalog.get('error'):
            raise MoteCatalogError(catalog['error'])
        return catalog

    def get_default(self) -> dict:
        return self.get()['default']

    def resolve(self, selection, catalog=None) -> dict:
        catalog = self.get_for_validation() if catalog is None else catalog
        if selection is None:
            return deepcopy(catalog['default'])
        if not isinstance(selection, dict) or not _text(selection.get('model')):
            raise MoteCatalogError('Select a model from the list of mote.')
        row = next((item for item in catalog['models'] if item['id'] == selection['model']
                    and item['provider'] == (selection.get('provider') or item['provider'])), None)
        if row is None:
            raise MoteCatalogError('This model is not in the list of mote. Add it to `models` of its config.json.')
        effort = selection.get('reasoning_effort')
        if effort is not None and effort not in row['reasoning_efforts']:
            raise MoteCatalogError('mote does not take this effort.')
        return {'model': row['id'], 'provider': row['provider'], 'base_url': row['base_url'],
                'reasoning_effort': effort if effort is not None else row['default_reasoning_effort']}

    def set_default(self, selection) -> dict:
        chosen = self.resolve(selection)
        path = self._settings()
        config = _read(path)
        if not config:
            raise MoteCatalogError(f'{path} cannot be read, so the model stays as it is.')
        config['model'] = chosen['model']
        if chosen.get('reasoning_effort'):
            config['effort'] = chosen['reasoning_effort']
        from .runner import write_file
        write_file(path, json.dumps(config, indent=2) + '\n')
        if self.on_change:
            self.on_change()
        return self.get()

    def migrate_legacy_default(self, model, base_url=None) -> None:
        pass

    def read_profiles(self, bot_ids) -> dict:
        """The model of each agent: `model` of config.json of its mote home, an override when it is not the default."""
        from .mote_runtime import home_model
        default = self.get()['default']
        result = {}
        for bot_id in bot_ids:
            try:
                model = home_model(self._profile_home(bot_id))
            except (MoteCatalogError, OSError):
                model = None
            if model is None:
                result[bot_id] = {'model_override': None}
                continue
            own = {key: model.get(key) for key in MODEL_FIELDS}
            same = own['model'] == default['model'] and own['provider'] == default['provider']
            result[bot_id] = {'model_override': None if same else own, 'effective_model': dict(own, base_url=None)}
        return result

    def read_profile(self, bot_id) -> dict:
        return self.read_profiles([bot_id])[bot_id]


class MoteProvider(FixtureProvider):
    """The settings, the models, the profile folders and the routines of a service on mote."""

    name = NAME
    supports_native_outcomes = False
    # A message of the person is a turn of the conversation of the agent (Service._chat_sessions).
    chat_sessions = True
    native_board = False
    # A running turn on mote takes the person's new message itself (Runner.steer).
    steers_live = True
    # The Python that runs the scripts of the service, such as the `coconut` command of an agent.
    python = sys.executable
    hermes_root = None

    def __init__(self, data_dir, *, home=None):
        super().__init__(data_dir)
        self.catalog = MoteCatalog(self.data_dir, home)

    @property
    def ready(self):
        return bool(self.model_catalog().get('default_configured'))

    @property
    def model(self):
        return self.model_catalog()['default'].get('model') or ''

    @property
    def base_url(self):
        return self.model_catalog()['default'].get('base_url')

    def model_catalog(self):
        return self.catalog.get()

    def refresh_model_catalog(self, after):
        pass

    def validation_model_catalog(self):
        return self.catalog.get_for_validation()

    def resolve_model(self, bot, catalog=None):
        if bot.get('model_override') is not None and bot.get('_native_effective_model'):
            return dict(bot['_native_effective_model'])
        return self.catalog.resolve(bot.get('model_override'), catalog=catalog)

    def set_model_default(self, selection):
        return self.catalog.set_default(selection)

    def subscribe_model_catalog(self, callback):
        self.catalog.on_change = callback

    def migrate_model_default(self, model, base_url):
        pass

    def configure(self, *, model, base_url=None):
        self.set_model_default({'model': model, 'provider': None, 'reasoning_effort': None})

    def _profile(self, bot_id) -> dict:
        home = Path(self.catalog._profile_home(bot_id))
        try:
            soul = (home / 'SOUL.md').read_text() if (home / 'SOUL.md').is_file() else ''
        except OSError:
            soul = ''
        # An agent on mote has full access to its Mac account: mote asks for no approval.
        return dict(name=home.name, role='', instructions=soul, approval_override=None, effective_approval='off',
                    worker_limit=None)

    def native_settings(self, operation='read', bots=(), **payload):
        if operation in ('routines_read', 'snapshot_read'):
            result = {'routines': self.with_calendar([], bots)}
            if operation == 'snapshot_read':
                result.update(self.native_settings('read', bots))
            return result
        if operation == 'read':
            return {'profiles': {bot['id']: self._profile(bot['id']) for bot in bots},
                    'fallback': {'models': []},
                    'approvals': {'default': 'off', 'modes': [dict(
                        id='off', label='Full access', description='mote asks for no approval.')]},
                    'parallel_work': {'limit': None}, 'mcp_servers': []}
        raise RuntimeError(NOT_ON_MOTE)

    def with_calendar(self, routines, bots):
        from .calendar_routines import merge
        return merge(routines, list(bots), lambda bot: self.catalog._profile_home(bot['id']))

    def native_routines(self, bots):
        return {'routines': self.with_calendar([], bots)}

    def maintain_sessions(self, bot, conversations, outcomes, retention_days, *, allow_vacuum=False):
        # mote keeps the files of its sessions itself, and Coconut prunes nothing in a mote home.
        return {}

    def observe_bot(self, bot):
        return self.observe_bots([bot])[bot['id']]

    def forget_profile_settings(self, bots):
        pass

    def observe_state(self, bots):
        settings = self.native_settings('snapshot_read', bots)
        return self.observe_bots(bots, settings=settings['profiles']), settings

    def observe_bots(self, bots, *, settings=None):
        native = self.catalog.read_profiles([bot['id'] for bot in bots])
        result = {}
        for bot in bots:
            observed = dict(bot)
            values = native.get(bot['id'], {})
            observed['model_override'] = values.get('model_override')
            if values.get('effective_model'):
                observed['_native_effective_model'] = values['effective_model']
            observed.update(approval_override=None, effective_approval='off', worker_limit=None)
            result[bot['id']] = observed
        return result

    def profile_settings(self, bots):
        return {bot['id']: self._profile(bot['id']) for bot in bots}

    def environment(self, bot_id):
        """The environment and the folder of a process of the agent that is not a turn, such as a work source."""
        UUID(bot_id)
        root = self.data_dir / 'bots' / bot_id
        for name in ('workspace', 'browser', 'tmp'):
            (root / name).mkdir(parents=True, exist_ok=True, mode=0o700)
        from .runtimes import base_env
        env = base_env()
        from .github_connection import bot_environment, token_path
        env['COCONUT_GITHUB_TOKEN_FILE'] = str(token_path(self.data_dir))
        env = bot_environment(env, token_path(self.data_dir))
        env.update(COCONUT_DATA_DIR=str(self.data_dir), COCONUT_BOT_ID=bot_id, COCONUT_BOT_DIR=str(root),
                   TMPDIR=str(root / 'tmp'), PYTHONUNBUFFERED='1', COCONUT_BROWSER_PROFILE=str(root / 'browser'),
                   COCONUT_GOOGLE_HOME=str(self.data_dir / 'connections' / 'google' / 'home'))
        return env, root / 'workspace'

    def start_task(self, task, bot, history, emit):
        raise RuntimeError(NO_HERMES)

    def resume_task(self, task, bot, history, decision, emit):
        raise RuntimeError(NO_HERMES)

    def answer_context(self, task, bot, history, question, emit):
        raise RuntimeError(NO_HERMES)

    def cancel_task(self, task_id):
        pass


def agents_home(data_dir) -> Path:
    """The folder of the agents of this Mac: COCONUT_AGENTS_HOME, else ~/.hermes when it exists, so the agents that a
    person had on Hermes keep their folders (the default profile in it, the others in `profiles/`), else
    `<data>/agents`."""
    chosen = os.environ.get('COCONUT_AGENTS_HOME')
    if chosen:
        return Path(chosen).expanduser().absolute()
    old = Path.home() / '.hermes'
    if old.is_dir():
        return old
    home = Path(data_dir).expanduser().absolute() / 'agents'
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    return home


CHOICE = 'provider'


def chosen(data_dir) -> str:
    """The provider of a service that the app started for Hermes: `mote` or `hermes`.

    The file `provider` of the data folder decides when it holds one of the two names (main writes it). Without the
    file, a Mac that has no Hermes install runs on mote when mote can take the turns (runtimes.unready), so that Mac
    needs no Hermes. A Mac with a Hermes install stays on Hermes until the file says mote."""
    root = Path(data_dir).expanduser().absolute()
    try:
        choice = (root / CHOICE).read_text().strip()
    except OSError:
        choice = ''
    if choice in (NAME, 'hermes'):
        return choice
    try:
        from . import hermes_runtime
        from .runtimes import unready
        if hermes_runtime.locate() is None and unready(root, NAME) is None:
            return NAME
    except Exception:
        pass
    return 'hermes'


def main(arguments=None) -> int:
    """`python -m coconut.mote_provider <data folder> [mote|hermes]`: show or write the choice of the provider. The
    service reads it at its next start."""
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments or len(arguments) > 2 or (len(arguments) == 2 and arguments[1] not in (NAME, 'hermes')):
        print('Usage: python -m coconut.mote_provider <data folder> [mote|hermes]')
        return 2
    path = Path(arguments[0]).expanduser().absolute() / CHOICE
    if len(arguments) == 2:
        from .runner import write_file
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_file(path, arguments[1] + '\n')
        print(f'The service of {path.parent} runs on {arguments[1]} from its next start.')
        return 0
    try:
        print(path.read_text().strip() or 'not chosen')
    except OSError:
        print('not chosen')
    return 0


def on_mote(service) -> bool:
    """Whether the service has no Hermes: its provider is this one."""
    return getattr(getattr(service, 'provider', None), 'name', None) == NAME


if __name__ == '__main__':
    raise SystemExit(main())
