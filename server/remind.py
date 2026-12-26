"""Daily reminders, through Apprise: reviews waiting for chosen accounts.

At each time in ANKI_DASHBOARD_REMIND_AT (in ANKI_DASHBOARD_TZ), every account in ANKI_DASHBOARD_REMIND_USERS
that has signed in here is synced, and one message per account lists each
top-level deck with cards due, as Anki's deck list counts them. Nothing is
sent when nothing is due.
"""

from __future__ import annotations

import asyncio
import logging
import re
import string
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

from starlette.concurrency import run_in_threadpool

from .decks import other_decks
from .profiles import ProfileStore
from .settings import Settings
from .sync import sync

log = logging.getLogger("anki_dashboard.remind")

_MARKDOWN = re.compile(f"[{re.escape(string.punctuation)}]")


@dataclass
class Deck:
    """What one top-level deck has waiting today."""
    name: str
    due: int  # reviews and learning cards
    new: int


def waiting(store: ProfileStore, settings: Settings, user: str) -> list[Deck]:
    try:
        sync(store, settings, user)
    except Exception:  # offline or a conflict: report from the local copy
        log.exception("reminder sync failed for %s", user)
    with store.open_col(user) as col:
        return [Deck(d["name"], d["review"] + d["learn"], d["new"]) for d in other_decks(col) if d["depth"] == 0]


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _greeting(user: str, now: datetime) -> str:
    part = "morning" if now.hour < 12 else "afternoon" if now.hour < 17 else "evening"
    return f"Good {part}, {user[:1].upper() + user[1:]}!"


def message(user: str, decks: list[Deck], now: datetime) -> tuple[str, str] | None:
    """(title, body), or None when nothing is due."""
    busy = [d for d in decks if d.due]
    if not busy:
        return None
    title = f"Anki: {_n(sum(d.due for d in busy), 'card')} due"
    lines = [f"{d.name}: {d.due} due" + (f", {d.new} new" if d.new else "") for d in busy]
    return title, "\n".join([_greeting(user, now), *lines])


def _apprise(settings: Settings):
    """The services in ANKI_DASHBOARD_NOTIFY_URLS, and whether every address was understood."""
    import apprise  # slow to load, so only when used
    services = apprise.Apprise()
    return services, services.add(settings.notify_urls)


def _send_gotify(service, title: str, body: str, link: str) -> bool:
    """Post to a Gotify address with a link that can be clicked, and that a tap on the notification opens.

    Apprise's own Gotify service can't set where a tap goes, and Gotify makes links only of Markdown.
    """
    import requests  # Apprise's HTTP client, so certificates and proxies work the same
    text = _MARKDOWN.sub(r"\\\g<0>", body).replace("\n", "  \n")  # two spaces: keep the line break
    port = f":{service.port}" if service.port else ""
    try:
        r = requests.post(
            f"{service.schema}://{service.host}{port}{service.fullpath}message",
            json={
                "title": title,
                "message": f"{text}\n\n<{link}>",
                "priority": service.priority,
                "extras": {
                    "client::display": {"contentType": "text/markdown"},
                    "client::notification": {"click": {"url": link}},
                },
            },
            headers={"User-Agent": service.app_id, "X-Gotify-Key": service.token},
            verify=service.verify_certificate, timeout=service.request_timeout, allow_redirects=service.redirects,
        )
    except requests.RequestException as e:  # only its type: the text could hold the token
        log.warning("couldn't reach Gotify at %s: %s", service.host, type(e).__name__)
        return False
    if not r.ok:
        log.warning("Gotify at %s refused the message: %d", service.host, r.status_code)
    return r.ok


def send(settings: Settings, title: str, body: str) -> None:
    services, _ = _apprise(settings)
    sent = []
    if link := settings.public_url:
        from apprise.plugins.gotify import NotifyGotify
        every = list(services)
        sent = [_send_gotify(s, title, body, link) for s in every if isinstance(s, NotifyGotify)]
        services.clear()
        services.add([s for s in every if not isinstance(s, NotifyGotify)])
        body += f"\n\n{link}"
    if len(services) or not sent:
        sent.append(services.notify(title=title, body=body, body_format="text"))
    if not all(sent):
        # The log lines above say which one; the addresses hold passwords, so they stay out of ours.
        raise RuntimeError("not every service in ANKI_DASHBOARD_NOTIFY_URLS took the message")


def remind(store: ProfileStore, settings: Settings) -> None:
    for user in settings.remind_users:
        if not store.exists(user):
            log.info("no reminder for %s: never signed in here", user)
            continue
        try:
            msg = message(user, waiting(store, settings, user), datetime.now(settings.tz))
            if msg:
                send(settings, *msg)
        except Exception:
            log.exception("reminder failed for %s", user)


def next_run(now: datetime, times: tuple[time, ...]) -> datetime:
    """The first reminder time after `now` (aware, in the reminder zone)."""
    today = now.date()
    return min(dt for day in (today, today + timedelta(days=1)) for t in times
               if (dt := datetime.combine(day, t, now.tzinfo)) > now)


async def loop(store: ProfileStore, settings: Settings) -> None:
    log.info("reminders for %s at %s %s", ", ".join(settings.remind_users),
             ", ".join(t.strftime("%H:%M") for t in settings.remind_at), settings.tz)
    services, understood = await run_in_threadpool(_apprise, settings)
    if not understood:
        log.error("ANKI_DASHBOARD_NOTIFY_URLS has an address Apprise doesn't understand; %d will be used", len(services))
    at = datetime.now(settings.tz)
    while True:
        # From the last target, not the clock, so an early wake-up can't send twice.
        at = next_run(at, settings.remind_at)
        wait = at.astimezone(timezone.utc) - datetime.now(timezone.utc)  # UTC: right across DST changes
        await asyncio.sleep(max(0, wait.total_seconds()))
        await run_in_threadpool(remind, store, settings)
