from __future__ import annotations

import os
import time as _time
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    sync_endpoint: str
    data: Path
    secret_key: str
    secure_cookies: bool
    media_dir: Path | None = None  # Anki media folder for card media when an account has none synced (local dev)
    version: str = "dev"  # git commit the image was built from, shown in the page footer
    # Daily Gotify reminders (server/remind.py); off unless url, token and users are set.
    gotify_url: str = ""
    gotify_token: str = ""
    remind_users: tuple[str, ...] = ()
    remind_at: tuple[time, ...] = (time(18, 0),)
    tz: ZoneInfo = ZoneInfo("UTC")
    public_url: str = ""  # opened when the notification is tapped
    import_max_mb: int = 500  # largest deck file (.apkg) the Decks page accepts

    @property
    def import_max_bytes(self) -> int:
        return self.import_max_mb * 2**20

    @property
    def reminders(self) -> bool:
        return bool(self.gotify_url and self.gotify_token and self.remind_users)

    @classmethod
    def from_env(cls) -> "Settings":
        key = os.environ.get("ANKI_DASHBOARD_SECRET_KEY")
        if not key:
            raise SystemExit("ANKI_DASHBOARD_SECRET_KEY is required (python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')")
        return cls(
            sync_endpoint=os.environ.get("ANKI_DASHBOARD_SYNC_ENDPOINT", "http://127.0.0.1:27701/"),
            data=Path(os.environ.get("ANKI_DASHBOARD_DATA", ".data")),
            secret_key=key,
            secure_cookies=os.environ.get("ANKI_DASHBOARD_SECURE_COOKIES") == "1",
            media_dir=Path(os.environ["ANKI_DASHBOARD_MEDIA_DIR"]) if os.environ.get("ANKI_DASHBOARD_MEDIA_DIR") else None,
            version=os.environ.get("ANKI_DASHBOARD_VERSION") or "dev",
            gotify_url=os.environ.get("ANKI_DASHBOARD_GOTIFY_URL", ""),
            gotify_token=os.environ.get("ANKI_DASHBOARD_GOTIFY_TOKEN", ""),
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
