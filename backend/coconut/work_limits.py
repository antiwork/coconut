"""The limits of parallel work.

- Per agent: none. A conversation runs one turn at a time, and the person stops any turn from its chat
  (POST /v1/tasks/<id>/cancel).
- Helpers per task: `delegation.max_concurrent_children` of the default Hermes profile, which every chat shares (parallel_work).
"""


def validate_limit(value):
    """Check a limit of helpers per task: a whole number from 1 to 64, or None for Automatic."""
    if value is not None and (type(value) is not int or not 1 <= value <= 64):
        raise ValueError('Choose between 1 and 64, or use Automatic.')
