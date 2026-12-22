"""Limit password guesses: too many wrong ones block a username for a while."""

from __future__ import annotations

import time

MAX_TRIES = 5
WINDOW = 5 * 60  # seconds: tries this recent count, and a block lasts this long after the last one


class LoginLimit:
    """In memory, for the app's single worker; call it from the event loop only."""

    def __init__(self):
        self._tries: dict[str, list[float]] = {}

    def start(self, user: str) -> float | None:
        """Count a try before checking its password, so parallel guesses can't
        slip past the limit. None when the username is blocked."""
        now = time.monotonic()
        self._tries = {u: t for u, t in self._tries.items() if now - t[-1] < WINDOW}
        tries = self._tries.get(user, [])
        if len(tries) >= MAX_TRIES:
            return None
        self._tries[user] = [t for t in tries if now - t < WINDOW] + [now]
        return now

    def refund(self, user: str, started: float) -> None:
        """The try failed for another reason than a wrong password."""
        tries = self._tries.get(user, [])
        if started in tries:
            tries.remove(started)
        if not tries:
            self._tries.pop(user, None)

    def clear(self, user: str) -> None:
        self._tries.pop(user, None)
