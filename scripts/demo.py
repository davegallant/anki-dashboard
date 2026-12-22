"""Record docs/demo.gif: seed a demo account on a throwaway sync server, run
the app, click through it in headless Chromium and stitch the screenshots.

    uv run --group demo python scripts/demo.py [out.gif]

Needs ffmpeg on PATH and `uv run --group demo playwright install chromium`.
The seed and the dates shown are fixed, so the GIF only changes when the UI does.
"""

from __future__ import annotations

import os
import random
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date, datetime
from pathlib import Path

from anki.collection import Collection
from cryptography.fernet import Fernet
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import syncserver  # noqa: E402

USER, PASSWORD = "dev", syncserver.USERS["dev"]
VIEW = {"width": 960, "height": 600}

# The day the GIF pretends it is: Stats and Browse print dates, which would differ on every run.
DEMO_DAY = date(2026, 4, 15)
SKIPPED = 24  # days ago without reviews, so the streak starts after it

JAPANESE = "Japanese Words & Idioms"
JAPANESE_CSS = """.card { font-family: "Noto Sans CJK JP", "Hiragino Sans", sans-serif; font-size: 22px; text-align: center; }
.word { font-size: 52px; margin: 12px 0; }
.reading { font-size: 26px; opacity: .7; margin: 12px 0; }"""

# deck -> (due, later, cards). The last `due` + `later` cards are in review, due today
# or over the next month; the ones before them are new and come up in this order.
# Cards are (front, back), or (word, reading, meaning) in the Japanese deck.
DECKS: dict[str, tuple[int, int, list[tuple[str, ...]]]] = {
    JAPANESE: (0, 15, [
        ("木漏れ日", "こもれび", "Sunlight filtering through the leaves"),
        ("積ん読", "つんどく", "Buying books and letting them pile up unread"),
        ("猫の手も借りたい", "ねこのてもかりたい", "“I’d even borrow a cat’s paws”: swamped with work"),
        ("口寂しい", "くちさびしい", "“Lonely mouth”: wanting a snack without being hungry"),
        ("花より団子", "はなよりだんご", "“Dumplings over flowers”: substance over style"),
        ("猿も木から落ちる", "さるもきからおちる", "“Even monkeys fall from trees”: anyone can slip up"),
        ("一期一会", "いちごいちえ", "“One time, one meeting”: treasure every encounter"),
        ("懐かしい", "なつかしい", "Fondly nostalgic; bringing back happy memories"),
        ("侘び寂び", "わびさび", "Beauty in the imperfect and the passing"),
        ("わくわく", "", "Excited; thrilled about what’s coming"),
        ("ぺこぺこ", "", "Starving; or bowing over and over"),
        # In review from here on.
        ("猫舌", "ねこじた", "“Cat tongue”: someone who can’t eat or drink things hot"),
        ("猫に小判", "ねこにこばん", "“Gold coins to a cat”: pearls before swine"),
        ("猫をかぶる", "ねこをかぶる", "“To wear a cat”: to play sweet and innocent"),
        ("別腹", "べつばら", "“Separate stomach”: there’s always room for dessert"),
        ("三日坊主", "みっかぼうず", "“Three-day monk”: someone who gives up quickly"),
        ("井の中の蛙", "いのなかのかわず", "“A frog in a well”: someone who knows little of the wider world"),
        ("七転び八起き", "ななころびやおき", "“Fall seven times, get up eight”: never give up"),
        ("雨降って地固まる", "あめふってじかたまる", "“Rain firms the ground”: hardship makes things stronger"),
        ("金継ぎ", "きんつぎ", "Mending broken pottery with lacquer and gold"),
        ("森林浴", "しんりんよく", "“Forest bathing”: unwinding among the trees"),
        ("渋い", "しぶい", "Astringent; or cool in an understated way"),
        ("お疲れ様", "おつかれさま", "“You must be tired”: thanks for your hard work"),
        ("もふもふ", "", "Soft and fluffy"),
        ("きらきら", "", "Sparkling, twinkling"),
        ("ごろごろ", "", "Lazing about; also thunder rumbling or a cat purring"),
    ]),
    "Spanish Vocabulary": (9, 17, [
        ("the dog", "el perro"), ("the house", "la casa"), ("to eat", "comer"), ("water", "el agua"),
        ("the book", "el libro"), ("to speak", "hablar"), ("the city", "la ciudad"), ("happy", "feliz"),
        ("the bread", "el pan"), ("to live", "vivir"), ("the friend", "el amigo"), ("blue", "azul"),
        ("the window", "la ventana"), ("to run", "correr"), ("the morning", "la mañana"),
        ("the night", "la noche"), ("to write", "escribir"), ("the street", "la calle"),
        ("the bridge", "el puente"), ("to sleep", "dormir"), ("the key", "la llave"), ("green", "verde"),
        ("the train", "el tren"), ("to open", "abrir"), ("the rain", "la lluvia"), ("cheap", "barato"),
        ("the kitchen", "la cocina"), ("to sing", "cantar"), ("the tree", "el árbol"), ("tired", "cansado"),
        ("the spoon", "la cuchara"), ("to swim", "nadar"), ("the shoe", "el zapato"), ("early", "temprano"),
    ]),
    "Science::Chemistry": (5, 6, [
        ("Symbol for gold", "Au"), ("Symbol for iron", "Fe"), ("Atomic number of carbon", "6"),
        ("H₂O", "Water"), ("NaCl", "Sodium chloride"), ("pH of pure water", "7"),
        ("Lightest element", "Hydrogen"), ("Symbol for potassium", "K"), ("Symbol for silver", "Ag"),
        ("Symbol for tin", "Sn"), ("Atomic number of oxygen", "8"), ("NH₃", "Ammonia"),
        ("Most abundant gas in air", "Nitrogen"), ("Symbol for lead", "Pb"),
    ]),
    "Science::Physics": (3, 4, [
        ("Speed of light", "≈ 3 × 10⁸ m/s"), ("Unit of force", "Newton"), ("F = ?", "m · a"),
        ("Unit of energy", "Joule"), ("g on Earth", "≈ 9.81 m/s²"), ("Unit of power", "Watt"),
        ("Unit of charge", "Coulomb"), ("V = ?", "I · R"), ("Unit of frequency", "Hertz"),
    ]),
    "Music Theory": (4, 5, [
        ("Notes in a major scale", "7"), ("Relative minor of C major", "A minor"),
        ("Interval C → G", "Perfect fifth"), ("Sharps in G major", "1 (F♯)"),
        ("Beats in a whole note (4/4)", "4"), ("Flats in F major", "1 (B♭)"),
        ("Interval C → E", "Major third"), ("Sharps in D major", "2 (F♯, C♯)"),
        ("Relative minor of G major", "E minor"), ("Lines in a staff", "5"), ("Interval C → F", "Perfect fourth"),
    ]),
}


def japanese_notetype(col: Collection) -> dict:
    """Word on the front; reading (unless the word is all kana) and meaning on the back."""
    nt = col.models.new("Japanese")
    for name in ("Word", "Reading", "Meaning"):
        col.models.add_field(nt, col.models.new_field(name))
    card = col.models.new_template("Card 1")
    card["qfmt"] = '<div class="word" lang="ja">{{Word}}</div>'
    card["afmt"] = ('{{FrontSide}}<hr id="answer">{{#Reading}}<div class="reading" lang="ja">{{Reading}}</div>{{/Reading}}'
                    "<div>{{Meaning}}</div>")
    col.models.add_template(nt, card)
    nt["css"] = JAPANESE_CSS
    col.models.add_dict(nt)
    return col.models.by_name("Japanese")


def seed_reviews(col: Collection, rng: random.Random) -> None:
    """Six weeks of reviews and today's first dozen, for the Stats page."""
    cards = col.db.all("select id, ivl from cards where queue = 2 order by id")
    for ago in range(42):
        if ago == SKIPPED:
            continue
        start = (col.sched.day_cutoff - (ago + 1) * 86400) * 1000 + 60_000  # a minute into that Anki day
        for i in range(12 + int(rng.random() * 26) if ago else 12):
            cid, ivl = cards[int(rng.random() * len(cards))]
            ease = 1 if rng.random() < 0.09 else 2 if rng.random() < 0.1 else 3
            col.db.execute("insert into revlog values (?, ?, 0, ?, ?, ?, 2500, 10000, 1)",
                           start + i * 10_000, cid, ease, ivl, ivl)


def seed(path: Path, endpoint: str) -> date:
    """Upload the demo collection; returns the day Anki says it is."""
    col = Collection(str(path / "seed.anki2"))
    rng = random.Random(1)
    basic, japanese = col.models.by_name("Basic"), japanese_notetype(col)
    for deck, (due, later, cards) in DECKS.items():
        did = col.decks.id(deck)
        for i, fields in enumerate(cards):
            note = col.new_note(japanese if deck == JAPANESE else basic)
            note.fields = list(fields)
            col.add_note(note, did)
            n = i - (len(cards) - due - later)  # place among the cards in review
            if n >= 0:
                card = note.cards()[0]
                card.type = card.queue = 2  # review
                wait = 0 if n < due else 1 + int(29 * rng.random() ** 1.4)
                card.ivl, card.factor = max(wait, 3 + int(rng.random() * 40)), 2500
                card.due = col.sched.today + wait
                col.update_card(card, skip_undo_entry=True)
    # Fixed card ids: Anki seeds interval fuzz with them, so the buttons read the same every run.
    for n, cid in enumerate(col.db.list("select id from cards order by id")):
        col.db.execute("update cards set id = ? where id = ?", 1_600_000_000_000 + n, cid)
    seed_reviews(col, rng)
    today = datetime.fromtimestamp(col.sched.day_cutoff - 86400).date()
    auth = col.sync_login(USER, PASSWORD, endpoint)
    col.close_for_full_sync()
    col.full_upload_or_download(auth=auth, server_usn=None, upload=True)
    col.close()
    return today


def wait_up(url: str) -> None:
    for _ in range(200):
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"{url} did not come up")


# Move every date on the page ("Dec 21" or "Dec 21, 2026") by a number of days.
SHIFT_DATES = r"""days => {
  const walk = document.createTreeWalker(document.querySelector("main"), NodeFilter.SHOW_TEXT);
  const date = /\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{1,2})(?:, (\d{4}))?\b/g;
  while (walk.nextNode()) {
    walk.currentNode.data = walk.currentNode.data.replace(date, (_, month, day, year) => {
      const now = new Date(), d = new Date(`${month} ${day}, ${year || now.getFullYear()} 12:00`);
      if (!year && Math.abs(d - now) > 183 * 864e5) d.setFullYear(d.getFullYear() + (d < now ? 1 : -1));  // nearest one
      d.setDate(d.getDate() + days);
      return d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(year && { year: "numeric" }) });
    });
  }
}"""


def record(base: str, frames: Path, today: date) -> list[tuple[Path, float]]:
    shots: list[tuple[Path, float]] = []

    def shot(page: Page, seconds: float) -> None:
        page.wait_for_timeout(250)  # let the card iframe paint
        f = frames / f"{len(shots):02}.png"
        page.screenshot(path=str(f))
        shots.append((f, seconds))

    def pin_dates(page: Page) -> None:
        page.evaluate(SHIFT_DATES, (DEMO_DAY - today).days)

    with sync_playwright() as p:
        # Repainting only part of a tile leaves antialiasing that differs from run to run.
        browser = p.chromium.launch(args=["--disable-partial-raster"])
        page = browser.new_page(viewport=VIEW, color_scheme="light")
        page.goto(base + "/login")
        page.fill("input[name=username]", USER)
        page.fill("input[name=password]", PASSWORD)
        page.evaluate("document.activeElement.blur()")
        shot(page, 1.5)
        page.click("form button")
        page.wait_for_selector("a.deck")
        shot(page, 2.5)

        page.click("a.deck:has-text('Japanese')")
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

        page.click("a.tab:has-text('Browse')")
        page.fill("input[name=q]", "猫")
        page.click(".filters button")
        page.wait_for_url("**/browse?q=*")
        pin_dates(page)
        shot(page, 2)
        page.click(".cards button:has-text('猫舌')")
        page.wait_for_selector("#preview:not([hidden])")
        page.click("#side")
        page.mouse.move(0, 0)
        shot(page, 2.5)

        page.click("a.tab:has-text('Stats')")
        page.wait_for_selector(".stats .tiles")
        pin_dates(page)
        shot(page, 3)
        page.evaluate("scrollTo(0, document.body.scrollHeight)")
        shot(page, 2.5)
        page.evaluate("scrollTo(0, 0)")

        page.click("a.tab:has-text('Settings')")
        page.wait_for_load_state("networkidle")
        shot(page, 2.5)

        page.click("a.tab:has-text('Decks')")
        page.wait_for_selector("a.deck")
        page.click(".theme button[value=dark]")
        shot(page, 2)
        page.click("a.deck:has-text('Japanese')")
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
            today = seed(tmp, endpoint)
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
            gif(record(base, frames, today), out)
        finally:
            for proc in (app, sync_proc):
                if proc:
                    proc.terminate()
                    proc.wait(10)
    print(f"wrote {out} ({out.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
