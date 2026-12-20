import os
import subprocess
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# A fresh process: Anki's backend caches the local time zone on first use,
# so this must run before anything else touches Anki, as server/__main__ does.
SCRIPT = """
import sys
from zoneinfo import ZoneInfo
from server.settings import use_timezone
use_timezone(ZoneInfo("America/Toronto"))
from anki.collection import Collection
col = Collection(sys.argv[1])
print(col.sched.day_cutoff)
col.close()
"""


def test_anki_day_follows_the_configured_time_zone(tmp_path):
    """Anki rolls the day over at 4 AM in the process's local time zone, so
    a UTC container would start tomorrow hours before the user's desktop."""
    now = datetime.now(ZoneInfo("America/Toronto"))
    cutoff = now.replace(hour=4, minute=0, second=0, microsecond=0)
    if cutoff <= now:
        cutoff += timedelta(days=1)
    out = subprocess.run([sys.executable, "-c", SCRIPT, str(tmp_path / "c.anki2")], check=True,
                         capture_output=True, text=True, env={**os.environ, "TZ": "UTC"}, cwd=os.getcwd())
    assert int(out.stdout.strip()) == int(cutoff.timestamp())
