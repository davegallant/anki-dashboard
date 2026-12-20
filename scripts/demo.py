"""Record docs/demo.gif: seed a demo account on a throwaway sync server, run
the app, click through it in headless Chromium and stitch the screenshots.

    uv run --group demo python scripts/demo.py [out.gif]

Needs ffmpeg on PATH and `uv run --group demo playwright install chromium`.
The seed is fixed, so the GIF only changes when the UI does.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from anki.collection import Collection
from cryptography.fernet import Fernet
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import syncserver  # noqa: E402

USER, PASSWORD = "dev", syncserver.USERS["dev"]
VIEW = {"width": 960, "height": 600}

# deck -> (front, back) pairs; the first `due` of each become review cards due today.
DECKS: dict[str, tuple[int, list[tuple[str, str]]]] = {
    "World Capitals": (0, [
        ("France", "Paris"), ("Japan", "Tokyo"), ("Canada", "Ottawa"), ("Australia", "Canberra"),
        ("Brazil", "Brasília"), ("Kenya", "Nairobi"), ("Norway", "Oslo"), ("Peru", "Lima"),
        ("Egypt", "Cairo"), ("Vietnam", "Hanoi"), ("Chile", "Santiago"), ("Portugal", "Lisbon"),
        ("Morocco", "Rabat"), ("Ireland", "Dublin"), ("Mongolia", "Ulaanbaatar"), ("Turkey", "Ankara"),
    ]),
    "Spanish Vocabulary": (9, [
        ("the dog", "el perro"), ("the house", "la casa"), ("to eat", "comer"), ("water", "el agua"),
        ("the book", "el libro"), ("to speak", "hablar"), ("the city", "la ciudad"), ("happy", "feliz"),
        ("the bread", "el pan"), ("to live", "vivir"), ("the friend", "el amigo"), ("blue", "azul"),
        ("the window", "la ventana"), ("to run", "correr"), ("the morning", "la mañana"),
        ("the night", "la noche"), ("to write", "escribir"), ("the street", "la calle"),
    ]),
    "Science::Chemistry": (5, [
        ("Symbol for gold", "Au"), ("Symbol for iron", "Fe"), ("Atomic number of carbon", "6"),
        ("H₂O", "Water"), ("NaCl", "Sodium chloride"), ("pH of pure water", "7"),
        ("Lightest element", "Hydrogen"), ("Symbol for potassium", "K"),
    ]),
    "Science::Physics": (3, [
        ("Speed of light", "≈ 3 × 10⁸ m/s"), ("Unit of force", "Newton"), ("F = ?", "m · a"),
        ("Unit of energy", "Joule"), ("g on Earth", "≈ 9.81 m/s²"),
    ]),
    "Music Theory": (4, [
        ("Notes in a major scale", "7"), ("Relative minor of C major", "A minor"),
        ("Interval C → G", "Perfect fifth"), ("Sharps in G major", "1 (F♯)"),
        ("Beats in a whole note (4/4)", "4"), ("Flats in F major", "1 (B♭)"),
    ]),
}


def seed(path: Path, endpoint: str) -> None:
    col = Collection(str(path / "seed.anki2"))
    basic = col.models.by_name("Basic")
    for deck, (due, pairs) in DECKS.items():
        did = col.decks.id(deck)
        for i, (front, back) in enumerate(pairs):
            note = col.new_note(basic)
            note["Front"], note["Back"] = front, back
            col.add_note(note, did)
            if i < due:
                card = note.cards()[0]
                card.type = card.queue = 2  # review
                card.ivl, card.factor = 3 + i, 2500
                card.due = col.sched.today
                col.update_card(card, skip_undo_entry=True)
    # Fixed card ids: Anki seeds interval fuzz with them, so the buttons read the same every run.
    for n, cid in enumerate(col.db.list("select id from cards order by id")):
        col.db.execute("update cards set id = ? where id = ?", 1_600_000_000_000 + n, cid)
    auth = col.sync_login(USER, PASSWORD, endpoint)
    col.close_for_full_sync()
    col.full_upload_or_download(auth=auth, server_usn=None, upload=True)
    col.close()


def wait_up(url: str) -> None:
    for _ in range(200):
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"{url} did not come up")


def record(base: str, frames: Path) -> list[tuple[Path, float]]:
    shots: list[tuple[Path, float]] = []

    def shot(page: Page, seconds: float) -> None:
        page.wait_for_timeout(250)  # let the card iframe paint
        f = frames / f"{len(shots):02}.png"
        page.screenshot(path=str(f))
        shots.append((f, seconds))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport=VIEW, color_scheme="light")
        page.goto(base + "/login")
        page.fill("input[name=username]", USER)
        page.fill("input[name=password]", PASSWORD)
        page.evaluate("document.activeElement.blur()")
        shot(page, 1.5)
        page.click("form button")
        page.wait_for_selector("a.deck")
        shot(page, 2.5)

        page.click("a.deck:has-text('World Capitals')")
        for _ in range(3):
            page.wait_for_selector("#bar button.show")
            shot(page, 1.2)
            page.keyboard.press("Space")
            page.wait_for_selector("#bar button.r3")
            shot(page, 1.6)
            page.keyboard.press("3")
            page.wait_for_function("!document.querySelector('#bar button.r3')")

        page.click("a.tab:has-text('Decks')")
        page.wait_for_selector("a.deck")
        shot(page, 2)

        page.click("a.tab:has-text('Settings')")
        page.wait_for_load_state("networkidle")
        shot(page, 2.5)

        page.click("a.tab:has-text('Decks')")
        page.wait_for_selector("a.deck")
        page.click(".theme button[value=dark]")
        shot(page, 2)
        page.click("a.deck:has-text('World Capitals')")
        page.wait_for_selector("#bar button.show")
        page.keyboard.press("Space")
        page.wait_for_selector("#bar button.r3")
        shot(page, 2.5)
        browser.close()
    return shots


def gif(shots: list[tuple[Path, float]], out: Path) -> None:
    concat = shots[0][0].parent / "frames.txt"
    lines = [f"file '{f}'\nduration {d}" for f, d in shots]
    concat.write_text("\n".join(lines) + f"\nfile '{shots[-1][0]}'\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
        "-vf", "split[a][b];[a]palettegen=max_colors=128:stats_mode=full[p];[b][p]paletteuse=dither=none",
        "-fps_mode", "vfr", "-loop", "0", str(out)], check=True)


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "demo.gif"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        sync_proc, endpoint = syncserver.start(tmp / "syncbase")
        app = None
        try:
            seed(tmp, endpoint)
            port = syncserver.free_port()
            env = {**os.environ, "ANKI_DASHBOARD_SECRET_KEY": Fernet.generate_key().decode(),
                   "ANKI_DASHBOARD_SYNC_ENDPOINT": endpoint, "ANKI_DASHBOARD_DATA": str(tmp / "data"),
                   "ANKI_DASHBOARD_PORT": str(port), "ANKI_DASHBOARD_VERSION": "demo"}
            env.pop("ANKI_DASHBOARD_MEDIA_DIR", None)
            app = subprocess.Popen([sys.executable, "-m", "server"], cwd=ROOT, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            base = f"http://127.0.0.1:{port}"
            wait_up(base + "/healthz")
            frames = tmp / "frames"
            frames.mkdir()
            gif(record(base, frames), out)
        finally:
            for proc in (app, sync_proc):
                if proc:
                    proc.terminate()
                    proc.wait(10)
    print(f"wrote {out} ({out.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
