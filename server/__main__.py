import logging
import os

import uvicorn

from .app import create_app
from .settings import Settings

logging.basicConfig(level=logging.INFO)
uvicorn.run(create_app(Settings.from_env()), host="0.0.0.0", port=int(os.environ.get("ANKI_DASHBOARD_PORT", "8000")), workers=1)
