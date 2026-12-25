import logging
import os

import uvicorn

from .app import create_app
from .settings import Settings, use_timezone

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per device sync request otherwise
settings = Settings.from_env()
use_timezone(settings.tz)
uvicorn.run(create_app(settings), host="0.0.0.0", port=int(os.environ.get("ANKI_DASHBOARD_PORT", "8000")), workers=1)
