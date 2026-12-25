from __future__ import annotations

import os
import time as _time
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

from .syncserver import free_port, parse_users


@dataclass(frozen=True)
class Settings:
    sync_endpoint: str
    data: Path
    secret_key: str
    secure_cookies: bool
    media_dir: Path | None = None  # Anki media folder for card media when an account has none synced (local dev)
    version: str = "dev"  # git commit the image was built from, shown in the page footer
    # Daily reminders (server/remind.py); off unless users and Apprise addresses are set.
    notify_urls: str = ""
    remind_users: tuple[str, ...] = ()
    remind_at: tuple[time, ...] = (time(18, 0),)
    tz: ZoneInfo = ZoneInfo("UTC")
    public_url: str = ""  # added to reminders
    sync_users: tuple[str, ...] = ()  # user:password accounts of the built-in sync server; empty means it's off
    import_max_mb: int = 500  # largest deck file (.apkg) the Decks page accepts

    @property
    def import_max_bytes(self) -> int:
        return self.import_max_mb * 2**20

    @property
    def reminders(self) -> bool:
        return bool(self.remind_users and self.notify_urls)

    @classmethod
    def from_env(cls) -> "Settings":
        key = os.environ.get("ANKI_DASHBOARD_SECRET_KEY")
        if not key:
            raise SystemExit("ANKI_DASHBOARD_SECRET_KEY is required (python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')")
        endpoint = os.environ.get("ANKI_DASHBOARD_SYNC_ENDPOINT")
        try:
            users = parse_users(os.environ.get("ANKI_DASHBOARD_SYNC_USERS", ""))
        except ValueError as e:
            raise SystemExit(f"ANKI_DASHBOARD_SYNC_USERS: {e}") from None
        if users and endpoint:
            raise SystemExit("Set ANKI_DASHBOARD_SYNC_USERS for the built-in sync server or ANKI_DASHBOARD_SYNC_ENDPOINT for your own, not both")
        if users:
            endpoint = f"http://127.0.0.1:{free_port()}/"
        return cls(
            sync_endpoint=endpoint or "http://127.0.0.1:27701/",
            sync_users=users,
            data=Path(os.environ.get("ANKI_DASHBOARD_DATA", ".data")),
            secret_key=key,
            secure_cookies=os.environ.get("ANKI_DASHBOARD_SECURE_COOKIES") == "1",
            media_dir=Path(os.environ["ANKI_DASHBOARD_MEDIA_DIR"]) if os.environ.get("ANKI_DASHBOARD_MEDIA_DIR") else None,
            version=os.environ.get("ANKI_DASHBOARD_VERSION") or "dev",
            notify_urls=os.environ.get("ANKI_DASHBOARD_NOTIFY_URLS", "").strip(),
            remind_users=tuple(u for u in os.environ.get("ANKI_DASHBOARD_REMIND_USERS", "").split(",") if u),
            remind_at=tuple(time.fromisoformat(t.strip()) for t in os.environ.get("ANKI_DASHBOARD_REMIND_AT", "18:00").split(",")),
            tz=ZoneInfo(os.environ.get("ANKI_DASHBOARD_TZ", "UTC")),
            public_url=os.environ.get("ANKI_DASHBOARD_PUBLIC_URL", ""),
            import_max_mb=int(os.environ.get("ANKI_DASHBOARD_IMPORT_MAX_MB", "500")),
        )


def use_timezone(tz: ZoneInfo) -> None:
    """Run the process in `tz`. Anki rolls the day over at 4 AM in the local
    time zone (and stores it in the collection), so a UTC container would
    start tomorrow's reviews and new-card limits hours early."""
    os.environ["TZ"] = tz.key
    _time.tzset()
