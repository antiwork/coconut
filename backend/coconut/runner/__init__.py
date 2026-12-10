"""The runner of Coconut: it runs the turns of the agents of this Mac in one harness. It is off until a setting names one.

The setting is the file `<data>/harness`, which holds one name of NAMES, as the file `team-phones` is the setting of
the phones. `python -m coconut.runner use <name>` writes it. Without the file nothing starts, and an outside adapter
runs the agents as before.

While the file names a harness, the service starts the runner as a child process (RunnerChild, started by
server.main as it starts the relay sidecar) and stops it at its own stop. The runner is one more adapter of the gateway
bridge (gateway_bridge.py): it polls the bridge for the home of each agent whose chat is connected, and runs each turn in
one process of the harness (__main__.py). It marks its polls with `bundled`, so the bridge gives it no turn of a home
whose outside adapter is connected.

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
PID_FILE = 'runner.pid'
RESTART_SECONDS = 5
# The runner gets this long to stop the processes of its turns, then it is killed.
CLOSE_SECONDS = 10


def chosen(data_dir) -> str | None:
    """The harness that the setting names, or None: no file, or a file with another word."""
    try:
        name = (Path(data_dir).expanduser() / SETTING).read_text().strip()
    except (OSError, UnicodeDecodeError):
        return None
    return name if name in MODULES else None


def choose(data_dir, name: str) -> None:
    """Write the setting. The service reads it at its next start."""
    if name not in MODULES:
        raise ValueError('Choose one of: ' + ', '.join(NAMES) + '.')
    root = Path(data_dir).expanduser()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    (root / SETTING).write_text(name + '\n')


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
    return f'-m coconut.runner run --data-dir {root}' in words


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
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, (backend, os.environ.get('PYTHONPATH')))))
        while not self.stopping.is_set():
            with open(logs / 'runner.log', 'ab') as output:
                try:
                    self.process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=output,
                                                    stderr=output, cwd=self.root, env=env)
                except OSError:
                    log.exception('coconut.runner: the runner did not start.')
                    self.process = None
            if self.process is not None:
                (self.root / 'runner' / PID_FILE).write_text(str(self.process.pid))
                if self.stopping.is_set():
                    # close() came between the check and the start.
                    self.process.terminate()
                code = self.process.wait()
                if not self.stopping.is_set():
                    log.warning('coconut.runner: the runner stopped with %s. It starts again.', code)
            self.stopping.wait(RESTART_SECONDS)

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
