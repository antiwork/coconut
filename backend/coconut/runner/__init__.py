"""The runner of Coconuts: it runs the turns of the agents of this Mac in one harness. It is on, with mote, by default.

The setting is the file `<data>/harness`, as the file `team-phones` is the setting of the phones. It holds one name of
NAMES, or OFF. `python -m coconut.runner use <name>` writes it. Without the file the harness is DEFAULT.

Unless the setting is OFF, the service starts the runner as a child process (RunnerChild, started by server.main as
it starts the relay sidecar) and stops it at its own stop. The runner is one more adapter of the gateway bridge
(gateway_bridge.py): it polls the bridge for the home of each agent whose chat is connected, and runs each turn in one
process of the harness (__main__.py). It marks its polls with `bundled`.

A Mac that has an outside adapter keeps it: the bridge keeps a record of each home for which an outside adapter ever
polled (gateway_bridge.Homes), and gives the runner no turn of such a home, with no limit of time. After a start of the
service the runner also gets no turn of a home for gateway_bridge.GRACE_SECONDS, so an outside adapter polls first.
Only `use <name> --take-over` with a harness, the step of a person, empties that record: without `--take-over` the
command refuses there (__main__.outside_refusal).

This file holds what the service needs: the setting and the child. It imports no module of a harness. Each harness is
one module behind one interface (base.Harness): mote.py and claude_code.py.
"""
from __future__ import annotations

import importlib
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

SETTING = 'harness'
# The module of each harness. A new harness is one module and one line here. The first one is the harness of a new Mac.
MODULES = {'mote': 'mote', 'claude-code': 'claude_code'}
NAMES = tuple(MODULES)
DEFAULT = 'mote'
OFF = 'off'
PID_FILE = 'runner.pid'
# The variable that gives the runner the process ID of its service.
SERVICE = 'COCONUT_RUNNER_SERVICE'
RESTART_SECONDS = 5
# A runner that ends in under HEALTHY_SECONDS starts again after twice the wait of the time before, up to this.
RESTART_MOST = 300
HEALTHY_SECONDS = 60
# A log of the runner over this size becomes runner.log.1, and the older one goes.
LOG_BYTES = 5_000_000
# The runner gets this long to stop the processes of its turns, then it is killed.
CLOSE_SECONDS = 10


def setting(data_dir) -> tuple[str, bool]:
    """The setting, and whether a file set it: a name of NAMES or OFF. Without a file it is DEFAULT. A file that cannot
    be read, or that holds another word, is OFF: a setting that Coconuts does not understand starts nothing."""
    path = Path(data_dir).expanduser() / SETTING
    try:
        name = path.read_text().strip()
    except FileNotFoundError:
        return DEFAULT, False
    except (OSError, UnicodeDecodeError):
        return OFF, True
    return (name if name in MODULES else OFF), True


def chosen(data_dir) -> str | None:
    """The harness of the runner of this data folder, or None when the runner is off."""
    name = setting(data_dir)[0]
    return None if name == OFF else name


def choose(data_dir, name: str) -> list[str]:
    """Write the setting. The service reads it at its next start. A harness, not OFF, is also the step of a person
    that moves this Mac to the runner: the record of the outside adapters is emptied (gateway_bridge.Homes.claim).
    Return the homes that had an outside adapter."""
    if name not in (*NAMES, OFF):
        raise ValueError('Choose one of: ' + ', '.join((*NAMES, OFF)) + '.')
    root = Path(data_dir).expanduser()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    (root / SETTING).write_text(name + '\n')
    if name == OFF:
        return []
    from ..gateway_bridge import Homes
    return Homes.claim(root)


def harness(name: str, data_dir):
    """The harness `name` for a data folder (base.Harness). Only the runner calls this, never the service."""
    return importlib.import_module(f'.{MODULES[name]}', __package__).HARNESS(Path(data_dir).expanduser())


def _ours(pid: int, root: Path) -> bool:
    """Whether the process is a runner of this data folder, by its arguments (RunnerChild.start)."""
    try:
        words = subprocess.run(['ps', '-ww', '-o', 'args=', '-p', str(pid)], capture_output=True, text=True,
                               timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    # The whole end of the arguments: a data folder whose path only starts with this one is another runner.
    return words.endswith(f' -m coconut.runner run --data-dir {root}')


def stop_left(root) -> None:
    """Stop the runner that an earlier service of this data folder started and left running, also with the setting
    off. A runner also ends by itself when its service is gone (__main__.Runner.run)."""
    root = Path(root)
    path = root / 'runner' / PID_FILE
    try:
        pid = int(path.read_text())
    except (OSError, ValueError):
        return
    if _ours(pid, root):
        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(CLOSE_SECONDS * 10):
                time.sleep(0.1)
                os.kill(pid, 0)
            if _ours(pid, root):
                os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            log.warning('coconut.runner: the runner %d of an earlier service did not stop.', pid)
    path.unlink(missing_ok=True)


class RunnerChild:
    """The runner child of one service. A runner that exits starts again after RESTART_SECONDS."""

    def __init__(self, root, name: str):
        self.root, self.name = Path(root), name
        self.stopping = threading.Event()
        self.process: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        logs = self.root / 'logs'
        logs.mkdir(mode=0o700, exist_ok=True)
        (self.root / 'runner').mkdir(mode=0o700, exist_ok=True)
        arguments = [sys.executable, '-m', 'coconut.runner', 'run', '--data-dir', str(self.root)]
        self.thread = threading.Thread(target=self._run, args=(arguments, logs), name='agent-runner', daemon=True)
        self.thread.start()

    def _run(self, arguments: list[str], logs: Path) -> None:
        # The child finds the package of this service, from each working folder.
        backend = str(Path(__file__).resolve().parents[2])
        # SERVICE names this process: a runner whose parent is another process ends (__main__.Runner.run).
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, (backend, os.environ.get('PYTHONPATH')))),
                   **{SERVICE: str(os.getpid())})
        wait = RESTART_SECONDS / 2
        while not self.stopping.is_set():
            began = time.monotonic()
            try:
                if (logs / 'runner.log').stat().st_size > LOG_BYTES:
                    os.replace(logs / 'runner.log', logs / 'runner.log.1')
            except OSError:
                pass
            with open(logs / 'runner.log', 'ab') as output:
                try:
                    self.process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=output,
                                                    stderr=output, cwd=self.root, env=env)
                except OSError:
                    log.exception('coconut.runner: the runner did not start.')
                    self.process = None
            if self.process is not None:
                try:
                    (self.root / 'runner' / PID_FILE).write_text(str(self.process.pid))
                except OSError:
                    # The runner still runs, and it ends by itself when this service is gone.
                    log.exception('coconut.runner: the process ID of the runner was not written.')
                if self.stopping.is_set():
                    # close() came between the check and the start.
                    self.process.terminate()
                code = self.process.wait()
                if not self.stopping.is_set():
                    log.warning('coconut.runner: the runner stopped with %s. It starts again.', code)
            # A runner that cannot run, for example after a fault in its code, does not start each 5 seconds for good.
            wait = RESTART_SECONDS if time.monotonic() - began > HEALTHY_SECONDS else min(wait * 2, RESTART_MOST)
            self.stopping.wait(wait)

    def close(self) -> None:
        self.stopping.set()
        process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=CLOSE_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
        (self.root / 'runner' / PID_FILE).unlink(missing_ok=True)
        if self.thread is not None:
            self.thread.join(timeout=2)
