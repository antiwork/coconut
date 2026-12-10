"""Bound the queue pause before one launchd-managed service restart."""

# An update stops the service. Turns that are still running would lose their tool results, and Coconuts fails such a task at the
# next start so that it never repeats an action. So the updater first asks the service to drain (see `TeamTurns._team_poll_drain`).
DRAIN_REQUEST_FILE = 'drain-request'
DRAINED_FILE = 'drained'


class ServiceRestart:

    def clear_service_drain(self):
        for name in (DRAIN_REQUEST_FILE, DRAINED_FILE):
            (self.root / name).unlink(missing_ok=True)
