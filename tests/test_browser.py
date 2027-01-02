# tests/test_browser.py
"""The pages in a real browser: `just test-browser`.

Skipped when there is no Chromium to run, unless ANKI_DASHBOARD_BROWSER_TESTS=1
(as in CI). ANKI_DASHBOARD_CHROMIUM picks a Chromium other than Playwright's own."""

import os
import re
import subprocess
import sys
import time
import urllib.request

import pytest
from anki.collection import Collection
from cryptography.fernet import Fernet

from tests import syncserver

REQUIRED = os.environ.get("ANKI_DASHBOARD_BROWSER_TESTS") == "1"
if REQUIRED:
    import playwright.sync_api as pw
else:
    pw = pytest.importorskip("playwright.sync_api")

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300"><rect width="400" height="300" fill="lightblue"/></svg>')


def _seed(path, media, endpoint):
    """One deck per test, so they don't share review progress."""
    col = Collection(str(path / "seed.anki2"))
    basic = col.models.by_name("Basic")

    def add(deck, front, back="back", model=basic):
        note = col.new_note(model)
        note["Front"], note["Back"] = front, back
        col.add_note(note, col.decks.id(deck))
    for i in range(14):
        add("Undo", f"undo{i:02}")
    for i in range(3):
        add("Menu", f"menu{i}")
        add("Counts", f"count{i}")
        add("Errors", f"error{i}")
    add("Browsing", "browsing")
    add("Sync finish", "one card")
    add("Math", r"Area \(\pi r^2\) \(\ce{H2O}\)", r"\[\frac13\]")
    spoken = col.models.copy(basic)
    spoken["tmpls"][0]["qfmt"] = "{{tts en_US:Front}} {{Front}}"
    col.models.update_dict(spoken)
    add("Speech", "hello [sound:x.mp3]", model=spoken)
    pairs = col.models.by_name("Basic (and reversed card)")
    for i in range(3):
        add("Siblings", f"front{i}", f"reverse{i}", pairs)
        add("Later", f"later{i}")
    add("Info <b>bold</b>", "info0")
    for i, tag in enumerate(("<i>odd</i>", "plain")):
        add("Extra", f"extra{i}")
        col.tags.bulk_add(col.find_notes(f"front:extra{i}"), tag)
    add("Typing", "typing", "word", col.models.by_name("Basic (type in the answer)"))
    add("Quiet", "quiet [sound:q.mp3]", "back [sound:a.mp3]")
    quiet, preset = col.decks.by_name("Quiet"), col.decks.add_config("Quiet")
    preset["autoplay"] = False
    col.decks.update_config(preset)
    quiet["conf"] = preset["id"]
    col.decks.save(quiet)
    for i in range(2):
        add("Editing", f"edit{i}<br>line two", "<b>bold</b> back")
    add("Editing", "edit2\n<br>raw", "taken")
    add("Editing typed", "edit typed", "word", col.models.by_name("Basic (type in the answer)"))
    for i in range(60):
        add("Bulk", f"bulk{i:02}")
        add("Bulk", f"bin{i:02}", "back", pairs) if i < 3 else None
    (media / "map.svg").write_text(SVG)
    (path / "map.svg").write_text(SVG)
    col._backend.add_image_occlusion_notetype()
    occlusion = col.models.by_name("Image Occlusion")
    col.decks.select(col.decks.id("Occlusion"))
    col._backend.add_image_occlusion_note(
        image_path=str(path / "map.svg"), header="", back_extra="", tags=[], notetype_id=occlusion["id"],
        occlusions="{{c1::image-occlusion:rect:left=.1:top=.1:width=.2:height=.2:oi=1}}"
                   "{{c2::image-occlusion:rect:left=.6:top=.6:width=.2:height=.2:oi=1}}")
    cards = col.find_cards('"note:Image Occlusion"')
    assert len(cards) == 2
    col.set_deck(cards, col.decks.id("Occlusion"))
    auth = col.sync_login("dev", "pw", endpoint)
    col.close_for_full_sync()
    col.full_upload_or_download(auth=auth, server_usn=None, upload=True)
    col.close()


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=os.environ.get("ANKI_DASHBOARD_CHROMIUM") or None)
        except pw.Error as e:
            if REQUIRED:
                raise
            pytest.skip(f"no Chromium to run: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture(scope="module")
def base(browser, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("browser")
    media = tmp / "media"
    media.mkdir()
    sync_proc, endpoint = syncserver.start(tmp / "syncbase")
    app = None
    try:
        _seed(tmp, media, endpoint)
        port = syncserver.free_port()
        app = subprocess.Popen([sys.executable, "-m", "server"], env={
            **os.environ, "ANKI_DASHBOARD_SECRET_KEY": Fernet.generate_key().decode(), "ANKI_DASHBOARD_SYNC_ENDPOINT": endpoint,
            "ANKI_DASHBOARD_DATA": str(tmp / "data"), "ANKI_DASHBOARD_PORT": str(port), "ANKI_DASHBOARD_MEDIA_DIR": str(media),
            "ANKI_DASHBOARD_SECURE_COOKIES": "0"})
        url = f"http://127.0.0.1:{port}"
        for _ in range(200):
            try:
                urllib.request.urlopen(url + "/healthz", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        yield url
    finally:
        for proc in (app, sync_proc):
            if proc:
                proc.terminate()
                proc.wait(10)


@pytest.fixture
def page(browser, base):
    context = browser.new_context(base_url=base, viewport={"width": 900, "height": 700})
    page = context.new_page()
    page.set_default_timeout(10_000)
    page.goto("/login")
    page.fill("input[name=username]", "dev")
    page.fill("input[name=password]", "pw")
    page.click("form button")
    page.wait_for_selector("a.deck")
    review_ids = set()

    def remember_review(request):
        if request.url.endswith("/api/decks/review/active"):
            review_ids.add(request.post_data_json["id"])

    page.on("request", remember_review)
    yield page
    for review_id in review_ids:
        page.request.post("/api/decks/review/end", data={"id": review_id})
    context.close()


def _open(page, deck):
    page.click(f"a.deck:has-text('{deck}')")
    page.wait_for_selector("#bar .show")


def _qa(page):
    return page.frame_locator("#card").locator("#qa")


def _shows(page, text):
    pw.expect(_qa(page)).to_contain_text(text)


def _answer(page, key="4"):
    page.keyboard.press("Space")
    page.wait_for_selector(f"#bar .r{key}")
    page.keyboard.press(key)
    page.wait_for_function("!document.querySelector('#bar .r1')")


def test_sync_widget_appears_once_and_is_pinned_on_signed_in_pages(page):
    page.goto("/")
    pw.expect(page.locator("#syncbox")).to_have_count(1)
    pw.expect(page.get_by_role("button", name="Sync now")).to_have_count(1)
    assert page.locator("#syncbox").evaluate("(el) => getComputedStyle(el).position") == "fixed"

    page.goto("/")
    _open(page, "Undo")
    pw.expect(page.locator("#syncbox")).to_have_count(1)
    pw.expect(page.get_by_role("button", name="Sync now")).to_have_count(1)
    widget = page.locator("#syncbox")
    assert widget.evaluate("(el) => getComputedStyle(el).position") == "fixed"
    widget_box = widget.bounding_box()
    assert widget_box["y"] + widget_box["height"] <= page.locator("#bar").bounding_box()["y"]


@pytest.mark.parametrize("path", ["/browse", "/stats", "/settings"])
def test_inner_pages_have_no_sync_widget(page, path):
    page.goto(path)
    pw.expect(page.locator("#syncbox")).to_have_count(0)


def test_sync_widget_runs_sync_from_regular_page(page):
    page.set_viewport_size({"width": 320, "height": 568})
    page.goto("/")
    current = int(page.locator("#syncbox").get_attribute("data-last-sync"))
    next_sync = current + 1
    page.route("**/api/sync", lambda route: route.fulfill(json={
        "status": "normal", "last_synced": next_sync,
    }))
    page.get_by_role("button", name="Sync now").click()
    pw.expect(page.locator("#sync-toast")).to_contain_text("Sync complete")
    pw.expect(page.locator("#sync-toast")).to_have_class("success")
    pw.expect(page.locator("#sync-status")).to_contain_text("Last synced")
    assert page.locator("#syncbox").get_attribute("data-last-sync") == str(next_sync)
    box = page.locator("#syncbox").bounding_box()
    toast = page.locator("#sync-toast").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 320
    assert toast["x"] >= 0 and toast["x"] + toast["width"] <= 320
    assert toast["y"] + toast["height"] < box["y"]


def test_review_does_not_auto_sync_after_eleven_answers(page):
    _open(page, "Undo")
    sync_requests = []
    page.route("**/api/sync", lambda route: (
        sync_requests.append(route.request.post_data_json),
        route.fulfill(json={"status": "normal", "last_synced": 1}),
    ))
    for _ in range(11):
        _answer(page)
    assert sync_requests == []
    pw.expect(page.locator("#undo")).to_be_enabled()


def test_review_manual_sync_clears_undo_and_reports_success(page):
    _open(page, "Undo")
    initial_timestamp = page.locator("body").get_attribute("data-last-sync")
    assert initial_timestamp and initial_timestamp.isdigit()
    sync_button = page.get_by_role("button", name="Sync now")
    pw.expect(sync_button).to_have_text("↻")
    assert sync_button.evaluate("(button) => getComputedStyle(button.parentElement).position") == "fixed"
    pw.expect(page.locator("#sync-status")).to_contain_text("Last synced")
    pw.expect(page.locator("#sync-status")).to_have_attribute(
        "title", re.compile("Syncing clears Undo history")
    )
    _answer(page)
    pw.expect(page.locator("#undo")).to_be_enabled()
    with page.expect_response("**/api/sync") as done:
        sync_button.click()
    assert done.value.json()["status"] in ("none", "normal", "uploaded", "downloaded")
    timestamp = done.value.json()["last_synced"]
    assert isinstance(timestamp, int)
    pw.expect(page.locator("#sync-status")).to_contain_text("Last synced")
    pw.expect(page.locator("#sync-toast")).to_have_text("Sync complete")
    pw.expect(page.locator("#sync-toast")).to_have_class("success")
    pw.expect(page.locator("#undo")).to_be_disabled()
    assert page.locator("body").get_attribute("data-last-sync") == initial_timestamp
    page.reload()
    page.wait_for_selector("#bar .show")
    pw.expect(page.locator("#sync-status")).to_contain_text("Last synced")
    assert page.locator("body").get_attribute("data-last-sync") == str(timestamp)


def test_review_sync_icon_is_compact_with_full_touch_target(page):
    _open(page, "Undo")
    button = page.get_by_role("button", name="Sync now")
    assert button.evaluate("(el) => getComputedStyle(el).fontSize") == "18px"
    box = button.bounding_box()
    assert box["width"] >= 44 and box["height"] >= 44


def test_finished_review_shows_sync_complete_on_return_to_decks(page):
    page.emulate_media(reduced_motion="no-preference")
    _open(page, "Sync finish")
    _answer(page)
    pw.expect(page.locator("#done")).to_be_visible()
    pw.expect(page.locator("#undo")).to_be_enabled()
    pw.expect(page.locator("#sync-toast")).to_be_hidden()

    page.get_by_role("link", name="← Decks").click()
    toast = page.locator("#sync-toast")
    pw.expect(toast).to_be_visible()
    pw.expect(toast).to_have_text("Sync complete")
    assert toast.evaluate("""el => {
      const [animation] = el.getAnimations();
      if (!animation) return false;
      animation.pause();
      const { duration } = animation.effect.getTiming();
      const [entering, visible, leaving] = [200, duration / 2, duration - 200].map(time => {
        animation.currentTime = time;
        return Number(getComputedStyle(el).opacity);
      });
      return entering > 0 && entering < 0.8 && visible === 1 && leaving > 0 && leaving < 0.8;
    }""")
    toast.evaluate("el => el.getAnimations()[0].finish()")
    pw.expect(toast).to_be_hidden()
    page.reload()
    pw.expect(toast).to_be_hidden()


@pytest.mark.parametrize(
    ("status", "message"),
    [("offline", "Offline"), ("conflict", "full sync")],
)
def test_review_manual_sync_reports_failure_without_success(page, status, message):
    _open(page, "Undo")
    page.route("**/api/sync", lambda route: route.fulfill(json={
        "status": status,
        "last_synced": int(page.locator("body").get_attribute("data-last-sync")),
    }))
    page.click("#sync")
    pw.expect(page.locator("#sync-toast")).to_contain_text(message)
    pw.expect(page.locator("#sync-toast")).to_have_class("error")
    pw.expect(page.locator("#sync-status")).to_contain_text("Last synced")


def test_review_manual_sync_disables_button_while_in_flight(page):
    _open(page, "Undo")
    page.add_init_script("""
      const realFetch = window.fetch.bind(window);
      window.fetch = (input, init) => {
        if (String(input) === "/api/sync") return new Promise(resolve => {
          window.__finishSync = () => resolve(new Response(
            JSON.stringify({status: "normal", last_synced: Number(document.body.dataset.lastSync)}),
            {headers: {"Content-Type": "application/json"}}
          ));
        });
        return realFetch(input, init);
      };
    """)
    page.reload()
    page.wait_for_selector("#bar .show")
    page.click("#sync")
    pw.expect(page.locator("#sync-status")).to_contain_text("Syncing")
    pw.expect(page.locator("#sync")).to_be_disabled()
    page.evaluate("window.__finishSync()")
    pw.expect(page.locator("#sync")).to_be_enabled()


def test_review_sync_button_activates_with_space_while_card_unrevealed(page):
    _open(page, "Undo")
    page.route("**/api/sync", lambda route: route.fulfill(json={
        "status": "normal",
        "last_synced": int(page.locator("body").get_attribute("data-last-sync")),
    }))
    sync_button = page.get_by_role("button", name="Sync now")
    sync_button.focus()
    with page.expect_response("**/api/sync"):
        page.keyboard.press("Space")
    pw.expect(page.locator("#sync-toast")).to_contain_text("Sync complete")


def test_review_pagehide_does_not_sync(page):
    page.add_init_script("""const sendBeacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = (url, body) => {
      sessionStorage.setItem("pagehide-beacon", String(url));
      return sendBeacon(url, body);
    };""")
    _open(page, "Undo")
    syncs = []
    page.on("request", lambda request: syncs.append(request) if request.url.endswith("/api/sync") else None)
    page.reload()
    page.wait_for_selector("#bar .show")
    assert page.evaluate('sessionStorage.getItem("pagehide-beacon")') == "/api/decks/review/end"
    assert not syncs


def test_review_releases_sync_on_cache_entry_and_renews_on_restore(page):
    with page.expect_response("**/api/decks/review/active") as heartbeat:
        _open(page, "Undo")
    first = heartbeat.value.request.post_data_json
    pw.expect(page.locator("#bar .show")).to_be_visible()
    page.evaluate("""navigator.sendBeacon = () => false""")
    with page.expect_response("**/api/decks/review/end") as ended:
        page.evaluate("""dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }))""")
    assert ended.value.ok
    assert page.request.post("/api/sync").json()["status"] == "none"

    with page.expect_response("**/api/decks/review/active") as heartbeat:
        page.evaluate("""dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }))""")
    assert heartbeat.value.request.post_data_json["id"] != first["id"]
    assert heartbeat.value.ok
    assert page.request.post("/api/sync").json()["status"] == "deferred"


def test_dashboard_retries_deferred_sync_and_clears_banner(page):
    page.add_init_script("""if (location.pathname.startsWith("/study/deck/")) {
      navigator.sendBeacon = url => {
        sessionStorage.setItem("reviewEndUrl", url);
        return true;
      };
    }""")
    with page.expect_response("**/api/decks/review/active") as heartbeat:
        _open(page, "Undo")
    review = heartbeat.value.request.post_data_json
    try:
        with page.expect_response("**/api/sync") as retry:
            page.goto("/")
        assert retry.value.json()["status"] == "deferred"
        pw.expect(page.locator(".banner")).to_have_text("Sync paused while review is open.")
        assert page.evaluate("sessionStorage.reviewEndUrl") == "/api/decks/review/end"
    finally:
        assert page.request.post("/api/decks/review/end", data=review).ok
    pw.expect(page.locator(".banner")).to_have_count(0, timeout=10000)


def test_dashboard_replaces_pause_banner_when_sync_reports_conflict(page):
    review = {"id": "other-review"}
    assert page.request.post("/api/decks/review/active", data=review).ok
    page.route("**/api/sync", lambda route: route.fulfill(json={"status": "conflict"}))
    try:
        page.goto("/")
        pw.expect(page.locator("#sync-toast")).to_contain_text("full sync")
        pw.expect(page.get_by_text("Sync paused while review is open.")).to_have_count(0)
    finally:
        assert page.request.post("/api/decks/review/end", data=review).ok


def test_a_rating_key_counts_before_the_card_has_flipped(page):
    _open(page, "Counts")
    _shows(page, "count0")
    _qa(page).click()
    page.keyboard.press("Space")
    page.wait_for_selector("#bar .r3")
    _shows(page, "back")
    # A slow frame is still on the front while the page already offers the ratings.
    page.evaluate("""document.getElementById("card").contentWindow.postMessage(
        { kind: "show", html: "slow", front: true, cls: "card" }, "*")""")
    _shows(page, "slow")
    page.keyboard.press("4")
    _shows(page, "count1")
    page.click("#undo")
    _shows(page, "count0")


def test_bury_suspend_and_flag(page):
    _open(page, "Menu")
    _shows(page, "menu0")
    page.click("#menu summary")
    page.click("#flags button:nth-child(4)")
    pw.expect(page.locator("#flag")).to_be_visible()
    page.keyboard.press("-")
    _shows(page, "menu1")
    pw.expect(page.locator("#flag")).to_be_hidden()
    page.click("#menu summary")
    page.click("[data-action=suspend]")
    _shows(page, "menu2")
    for text in ("menu1", "menu0"):
        page.click("#undo")
        _shows(page, text)
    pw.expect(page.locator("#flag")).to_be_visible()


def _menu(page, action):
    page.click("#menu summary")
    page.click(f"[data-action={action}]")
    pw.expect(page.locator("#menu .items")).to_be_hidden()


def test_set_a_whole_note_aside(page):
    _open(page, "Siblings")
    _shows(page, "front0")
    page.keyboard.press("=")
    _shows(page, "front1")  # not the reverse of the first note
    _qa(page).click()
    page.keyboard.press("!")  # from inside the card too
    _shows(page, "front2")
    for text in ("front1", "front0"):
        page.click("#undo")
        _shows(page, text)
    _menu(page, "suspend-note")
    _shows(page, "front1")
    _menu(page, "bury-note")
    _shows(page, "front2")
    for text in ("front1", "front0"):
        page.click("#undo")
        _shows(page, text)


def test_mark_a_note(page):
    _open(page, "Siblings")
    _shows(page, "front0")
    star = page.locator("#marked")
    pw.expect(star).to_be_hidden()
    page.keyboard.press("Space")
    page.wait_for_selector("#bar .r3")
    page.keyboard.press("*")
    pw.expect(star).to_be_visible()
    pw.expect(page.locator("#bar .r3")).to_be_visible()  # the card stays, answer showing
    page.reload()
    pw.expect(star).to_be_visible()
    page.click("#menu summary")
    pw.expect(page.locator("[data-action=mark]")).to_contain_text("Unmark note")
    page.click("[data-action=mark]")
    pw.expect(star).to_be_hidden()
    page.click("#undo")
    pw.expect(star).to_be_visible()
    _qa(page).click()
    page.keyboard.press("*")
    pw.expect(star).to_be_hidden()


def test_set_due_date_and_reset(page):
    _open(page, "Later")
    _shows(page, "later0")
    due, reset = page.locator("#duebox"), page.locator("#resetbox")
    _menu(page, "due")
    page.fill("#duebox input", "soon")
    page.keyboard.press("Enter")
    pw.expect(due.locator(".err")).to_have_text("Enter days as 5 or 5-7.")
    page.keyboard.press("Escape")
    pw.expect(due).to_be_hidden()
    _shows(page, "later0")
    _menu(page, "due")
    pw.expect(due.locator(".err")).to_have_text("")  # last time's problem is gone
    page.fill("#duebox input", "5")
    page.keyboard.press("Enter")
    _shows(page, "later1")
    pw.expect(due).to_be_hidden()
    _menu(page, "reset")
    page.keyboard.press("=")  # keys don't reach the card behind a dialog
    pw.expect(reset).to_be_visible()
    reset.get_by_role("button", name="Cancel").click()
    pw.expect(reset).to_be_hidden()
    _shows(page, "later1")
    page.keyboard.press("Space")  # the keys are the card's again, not the menu's
    page.wait_for_selector("#bar .r4")
    pw.expect(page.locator("#menu .items")).to_be_hidden()
    _menu(page, "reset")
    page.keyboard.press("4")
    pw.expect(reset).to_be_visible()
    reset.get_by_role("button", name="Reset").click()
    page.wait_for_selector("#bar .show")
    pw.expect(reset).to_be_hidden()
    page.click("#undo")
    page.wait_for_selector("#bar .show")
    page.click("#undo")
    _shows(page, "later0")


def test_card_info(page):
    page.set_viewport_size({"width": 390, "height": 700})
    _open(page, "Info")
    _shows(page, "info0")
    info = page.locator("#infobox")
    page.keyboard.press("Space")
    page.wait_for_selector("#bar .r1")
    page.keyboard.press("i")
    pw.expect(info).to_be_visible()
    pw.expect(info).to_contain_text("Info <b>bold</b>")  # as text, not markup
    pw.expect(info.get_by_text("No reviews yet")).to_be_visible()
    box = info.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    page.keyboard.press("1")
    page.keyboard.press("Escape")
    pw.expect(info).to_be_hidden()
    pw.expect(page.locator("#bar .r1")).to_be_visible()  # still on the answer
    page.keyboard.press("1")
    page.wait_for_selector("#bar .show")
    _qa(page).click()
    page.keyboard.press("i")
    pw.expect(info.locator("tbody tr")).to_have_count(1)  # this card's, not the last one's
    pw.expect(info.locator("tbody")).to_contain_text("Again")
    pw.expect(info.get_by_text("No reviews yet")).to_be_hidden()
    assert info.evaluate("e => e.scrollWidth <= e.clientWidth")
    assert info.locator("td").evaluate_all("""cells => cells.slice(1).every((c) => {
      const r = document.createRange(); r.selectNodeContents(c); return r.getClientRects().length <= 1; })""")  # no split words
    info.get_by_role("button", name="Close").click()
    pw.expect(info).to_be_hidden()
    page.route("**/info", lambda r: r.abort(), times=1)
    _menu(page, "info")
    pw.expect(info).to_contain_text("Something went wrong. Try again.")
    pw.expect(info.locator("tbody tr")).to_have_count(0)


def test_custom_study(page):
    page.set_viewport_size({"width": 390, "height": 700})
    _open(page, "Extra")
    for i in range(2):
        _shows(page, f"extra{i}")
        _answer(page)
    box = page.locator("#studybox")
    page.click("#custom")
    pw.expect(box).to_be_visible()
    size = box.bounding_box()
    assert size["x"] >= 0 and size["x"] + size["width"] <= 390 and size["y"] + size["height"] <= 700
    amount, tags = box.locator("[name=amount]"), box.locator("#studytags")
    pw.expect(amount).to_have_value("1")
    pw.expect(tags).to_be_hidden()
    start = box.get_by_role("button", name="Start")
    start.click()
    pw.expect(box.locator(".err")).to_have_text("No cards matched the criteria you provided.")
    box.get_by_label("Cram").check()
    pw.expect(box.locator(".err")).to_have_text("")
    pw.expect(amount).to_have_value("100")
    pw.expect(tags.locator("label")).to_have_text(["<i>odd</i>", "plain"])  # as text, not markup
    box.get_by_label("Forgotten").check()
    pw.expect(box).to_contain_text("Days to look back")
    pw.expect(amount).to_have_value("1")
    pw.expect(tags).to_be_hidden()
    box.get_by_label("Cram").check()
    tags.get_by_label("plain").check()
    start.click()
    page.wait_for_selector("h1:has-text('Custom Study Session')")
    _shows(page, "extra1")
    _answer(page)
    pw.expect(page.locator("#done")).to_be_visible()
    pw.expect(page.locator("#custom")).to_be_hidden()
    page.goto("/")
    pw.expect(page.locator("a.deck", has_text="Custom Study Session")).to_have_count(0)


def test_typing_a_due_date_replaces_the_last_one(page):
    _open(page, "Later")
    page.wait_for_selector("#bar .show")
    days = page.locator("#duebox input")
    for typed in ("5", "7"):  # the second time, on the next card
        _menu(page, "due")
        pw.expect(days).to_have_value("1")
        page.keyboard.type(typed)
        pw.expect(days).to_have_value(typed)
        with page.expect_request("**/api/cards/action") as sent:
            page.keyboard.press("Enter")
        assert sent.value.post_data_json["days"] == typed
        pw.expect(page.locator("#duebox")).to_be_hidden()
        page.wait_for_selector("#bar .show")
    for _ in range(2):
        page.click("#undo")
        page.wait_for_function("!document.querySelector('#undo').matches(':focus')")
        page.wait_for_selector("#bar .show")


def test_a_failed_set_due_date_keeps_the_dialog(page):
    _open(page, "Later")
    page.route("**/api/cards/action", lambda r: r.abort(), times=1)
    _menu(page, "due")
    page.fill("#duebox input", "5")
    page.keyboard.press("Enter")
    pw.expect(page.locator("#duebox .err")).to_have_text("Something went wrong. Try again.")
    pw.expect(page.locator("#duebox button[type=submit]")).to_be_enabled()


def test_card_keys_can_be_typed_in_an_answer(page):
    _open(page, "Typing")
    box = _qa(page).locator("#typeans")
    pw.expect(box).to_be_focused()
    page.keyboard.type("=!*i@-rb")
    pw.expect(box).to_have_value("=!*i@-rb")
    _shows(page, "typing")
    pw.expect(page.locator("#marked")).to_be_hidden()


def test_review_menu_fits_a_small_phone(page):
    page.set_viewport_size({"width": 390, "height": 480})
    _open(page, "Later")
    page.click("#menu summary")
    box = page.locator("#menu .items").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["y"] + box["height"] <= 480
    page.click("[data-action=due]")  # scrolls to it
    box = page.locator("#duebox").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390


def test_browse_the_deck_in_a_new_tab(page):
    _open(page, "Browsing")
    page.keyboard.press("Space")
    page.wait_for_selector("#bar .r3")

    def browses(act):
        with page.context.expect_page() as tab:
            act()
        pw.expect(tab.value.locator(".cards button")).to_have_count(1)
        pw.expect(tab.value.locator("select[name=deck] option:checked")).to_have_text("Browsing")
        tab.value.close()
    page.click("#menu summary")
    browses(lambda: page.click("#menu a"))
    pw.expect(page.locator("#menu .items")).to_be_hidden()
    browses(lambda: page.keyboard.press("b"))
    _qa(page).click()
    browses(lambda: page.keyboard.press("b"))  # from inside the card too
    pw.expect(page.locator("#bar .r3")).to_be_visible()  # the session stays where it was
    page.keyboard.press("4")
    pw.expect(page.locator("#done")).to_be_visible()
    page.click("#menu summary")
    browses(lambda: page.click("#menu a"))


def test_the_current_count_is_underlined_and_undo_works_when_done(page):
    _open(page, "Counts")
    current = page.locator(".counts [aria-current]")
    pw.expect(current).to_have_id("new")
    for _ in range(3):
        _answer(page, "1")
    pw.expect(current).to_have_id("learn")
    for _ in range(3):
        _answer(page)
    pw.expect(page.locator("#done")).to_be_visible()
    pw.expect(current).to_have_count(0)
    page.click("#undo")
    page.wait_for_selector("#bar .show")


def test_a_failed_answer_does_not_freeze_the_page(page):
    _open(page, "Errors")
    _shows(page, "error0")
    page.route("**/api/decks/answer", lambda r: r.fulfill(status=500), times=1)
    _answer(page)  # not saved: the same card comes up again
    page.wait_for_selector("#bar .show")
    _shows(page, "error0")
    _answer(page)
    _shows(page, "error1")
    # Nothing gets through: a button to try again once the server is back.
    page.wait_for_selector("#bar .show")
    page.route("**/api/decks/**", lambda r: r.abort())
    _answer(page)
    pw.expect(page.locator("#bar")).to_contain_text("Something went wrong")
    page.unroute("**/api/decks/**")
    page.click("#bar button")
    page.wait_for_selector("#bar .show")
    _shows(page, "error1")


def test_formulas_render_without_other_servers(page, base):
    elsewhere = []
    page.on("request", lambda r: elsewhere.append(r.url) if re.match("https?:", r.url) and not r.url.startswith(base) else None)
    _open(page, "Math")
    formulas = _qa(page).locator("mjx-container")
    pw.expect(formulas).to_have_count(2)
    page.keyboard.press("Space")
    pw.expect(formulas).to_have_count(3)
    pw.expect(_qa(page).locator("mjx-merror")).to_have_count(0)
    assert "\\(" not in _qa(page).inner_text() and elsewhere == []


def test_speech_then_sound(page):
    # Headless Chromium has no voices, so record what would be said.
    page.add_init_script("""window.said = [];
      speechSynthesis.speak = (u) => { said.push([u.text, u.lang]); setTimeout(() => u.onend(), 10); };""")
    sounds = []
    page.on("request", lambda r: sounds.append(r.url) if "/media/" in r.url and r.url.endswith("x.mp3") else None)
    _open(page, "Speech")
    page.wait_for_function("said.length === 1")
    assert page.evaluate("said") == [["hello", "en-US"]]
    page.wait_for_timeout(300)
    assert sounds  # the file plays once the speech ends
    sounds.clear()
    _qa(page).locator(".anki-play").nth(0).click()
    page.wait_for_function("said.length === 2")
    _qa(page).locator(".anki-play").nth(1).click()
    page.wait_for_timeout(300)
    assert page.evaluate("said.length") == 2 and sounds


def test_autoplay_off_waits_for_replay(page):
    sounds = []
    page.on("request", lambda r: sounds.append(r.url.rsplit("/", 1)[1]) if r.url.endswith(".mp3") else None)
    _open(page, "Quiet")
    _shows(page, "quiet")
    page.wait_for_timeout(300)
    assert sounds == []
    with page.expect_request("**/q.mp3"):
        page.keyboard.press("r")
    sounds.clear()
    page.keyboard.press("Space")
    page.wait_for_selector("#bar .r3")
    page.wait_for_timeout(300)
    assert sounds == []
    with page.expect_request("**/a.mp3"):
        page.keyboard.press("r")


PIXELS = """() => { const c = document.querySelector("canvas"), x = c.getContext("2d");
  return [[.2, .2], [.7, .7], [.45, .45]].map(([a, b]) => [...x.getImageData(a * c.width, b * c.height, 1, 1).data].join()); }"""


def test_image_occlusion_masks(page):
    _open(page, "Occlusion")
    frame = page.frames[1]
    box = _qa(page).locator("#image-occlusion-container")
    pw.expect(box).to_be_visible()  # hidden until the masks are drawn
    active, inactive, clear = "255,142,142,255", "255,235,162,255", "0,0,0,0"
    assert frame.evaluate(PIXELS) == [active, inactive, clear]
    page.keyboard.press("Space")
    page.wait_for_selector("#bar .r3")
    pw.expect(_qa(page).locator("#toggle")).to_be_visible()
    pw.expect(box).to_be_visible()
    assert frame.evaluate(PIXELS) == [clear, inactive, clear]
    _qa(page).locator("#toggle").click()
    assert frame.evaluate(PIXELS) == [clear, clear, clear]


def test_browse_preview_and_suspend(page):
    page.goto("/browse?q=undo13")
    page.click(".cards button")
    _shows(page, "undo13")
    page.keyboard.press("Space")
    _shows(page, "back")
    with page.expect_response("**/api/sync") as completed:
        page.click("#suspend")
    pw.expect(page.locator(".cards .status")).to_have_text("Suspended")
    last_synced = completed.value.json()["last_synced"]
    assert last_synced
    page.keyboard.press("Escape")
    pw.expect(page.locator("#preview")).to_be_hidden()


def _field(page, name):
    return page.locator("#editbox").get_by_label(name, exact=True)


def _draft(page):
    return page.frame_locator("#editbox iframe").locator("#qa")


def _save(page):
    page.click("#editbox [type=submit]")
    pw.expect(page.locator("#editbox")).to_be_hidden()


def test_edit_a_note_while_reviewing(page):
    page.click("a.deck >> text=/^Editing$/")
    _shows(page, "edit0")
    page.keyboard.press("Space")
    page.wait_for_selector("#bar .r3")
    _qa(page).click()
    page.keyboard.press("e")  # from inside the card too
    box = page.locator("#editbox")
    pw.expect(_field(page, "Front")).to_have_value("edit0\nline two")
    pw.expect(_field(page, "Front")).to_be_focused()
    pw.expect(_field(page, "Back")).to_have_value("<b>bold</b> back")
    pw.expect(_draft(page)).to_contain_text("bold back")
    _field(page, "Back").fill("<i>new</i>\nback 1234 er")  # card keys only type here
    pw.expect(_draft(page).locator("i")).to_have_text("new")
    pw.expect(_field(page, "Back")).to_be_focused()
    _shows(page, "bold back")  # nothing is saved yet
    page.click("#editbox .side")
    pw.expect(_draft(page)).not_to_contain_text("new")
    _field(page, "Tags").fill("marked verb")
    _field(page, "Tags").press("Control+Enter")
    pw.expect(box.locator(".err")).to_contain_text("Couldn't check for changes from another device")
    _shows(page, "bold back")  # the first submit cannot save without the check
    _field(page, "Tags").press("Control+Enter")
    pw.expect(box).to_be_hidden()
    _shows(page, "back 1234 er")
    pw.expect(page.locator("#bar .r3")).to_be_visible()  # the card stays, answer showing
    pw.expect(page.locator("#marked")).to_be_visible()
    note = page.evaluate("""async () => {
        const cid = (await (await fetch(`/api/decks/${document.body.dataset.did}/next`)).json()).card.cid;
        return (await fetch(`/api/cards/${cid}/note`)).json(); }""")
    assert note == {"fields": [{"name": "Front", "html": "edit0<br>line two"},
                               {"name": "Back", "html": "<i>new</i><br>back 1234 er"}], "tags": "marked verb"}
    page.click("#undo")
    _shows(page, "edit0")
    pw.expect(page.locator("#marked")).to_be_hidden()
    page.keyboard.press("Space")
    _shows(page, "bold back")


def test_a_field_with_its_own_line_breaks_stays_as_it_is(page):
    page.goto("/browse?q=edit2")
    page.click(".cards button")
    page.click("#edit")
    pw.expect(_field(page, "Front")).to_have_value("edit2\n<br>raw")
    pw.expect(page.locator("#editbox .raw")).to_have_count(1)
    _field(page, "Front").fill("edit2\n<br>raw more")
    _save(page)
    pw.expect(page.locator(".cards .q")).to_contain_text("raw more")
    page.click("#edit")
    pw.expect(_field(page, "Front")).to_have_value("edit2\n<br>raw more")


def test_edit_a_note_from_browse(page):
    page.goto("/browse?q=edit1")
    page.click(".cards button")
    _shows(page, "edit1")
    page.keyboard.press("Space")
    _shows(page, "bold back")
    page.keyboard.press("e")
    _field(page, "Front").fill("edit1 <u>better</u>")
    _field(page, "Back").press("Space")  # types, rather than flipping the card
    sent = []
    page.on("request", lambda r: sent.append(r.url.rsplit("/", 1)[1]) if r.method == "POST" else None)
    _save(page)
    assert sent[sent.index("sync"):][:2] == ["sync", "note"]  # a change made on another device is seen first
    _shows(page, "edit1 better")
    _shows(page, "bold back")  # still on the answer
    pw.expect(page.locator(".cards .q")).to_have_text("edit1 better")
    pw.expect(page.locator("#edit")).to_have_text("Edit")
    page.reload()
    pw.expect(page.locator(".cards .q")).to_have_text("edit1 better")


def test_edit_warns_and_can_save_anyway(page):
    page.goto("/browse?q=edit1")
    page.click(".cards button")
    _shows(page, "edit1")
    page.keyboard.press("e")
    submit, err = page.locator("#editbox [type=submit]"), page.locator("#editbox .err")
    _field(page, "Front").fill("")
    submit.click()
    pw.expect(err).to_have_text("The first field is empty.")
    pw.expect(submit).to_have_text("Save anyway")
    _field(page, "Front").fill("edit1 mine")  # a new change is checked again
    pw.expect(err).to_have_text("")
    pw.expect(submit).to_have_text("Save")
    page.evaluate("""async () => {
        const cid = document.querySelector(".cards button").dataset.cid, url = `/api/cards/${cid}/note`;
        const note = await (await fetch(url)).json();
        await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ fields: { Front: [note.fields[0].html, "edit1 phone"] }, tags: null, accept: "" }) }); }""")
    submit.click()
    pw.expect(err).to_contain_text("Front changed somewhere else")
    pw.expect(_field(page, "Front")).to_have_value("edit1 mine")
    submit.click()
    pw.expect(page.locator("#editbox")).to_be_hidden()
    pw.expect(page.locator(".cards .q")).to_have_text("edit1 mine")


def test_a_failed_save_keeps_the_edit(page):
    page.goto("/browse?q=edit1")
    page.click(".cards button")
    _shows(page, "edit1")
    page.keyboard.press("e")
    _field(page, "Back").fill("typed with care")
    page.route("**/api/cards/*/note", lambda r: r.abort())
    page.click("#editbox [type=submit]")
    pw.expect(page.locator("#editbox .err")).to_have_text("Couldn't save. Try again.")
    pw.expect(_field(page, "Back")).to_have_value("typed with care")
    page.unroute("**/api/cards/*/note")
    _save(page)
    page.keyboard.press("Space")
    _shows(page, "typed with care")


def test_closing_the_editor_asks_before_losing_changes(page):
    page.goto("/browse?q=edit1")
    page.click(".cards button")
    _shows(page, "edit1")
    box, asked = page.locator("#editbox"), []
    page.keyboard.press("e")
    pw.expect(_field(page, "Front")).to_be_focused()
    page.keyboard.press("Escape")  # nothing changed: just closes
    pw.expect(box).to_be_hidden()
    pw.expect(page.locator("#preview")).to_be_visible()
    page.keyboard.press("e")
    _field(page, "Back").fill("oops")
    answers = [False, False, True]

    def dialog(d):
        asked.append(d.message)
        d.accept() if answers.pop(0) else d.dismiss()
    page.on("dialog", dialog)
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    pw.expect(box).to_be_visible()
    pw.expect(_field(page, "Back")).to_have_value("oops")
    page.click("#editbox [data-close]")
    pw.expect(box).to_be_hidden()
    assert asked == ["Discard your changes?"] * 3
    page.keyboard.press("e")
    pw.expect(_field(page, "Back")).not_to_have_value("oops")


def test_editing_a_typed_answer_card(page):
    page.click("a.deck >> text=Editing typed")
    _shows(page, "edit typed")
    page.frame_locator("#card").locator("#typeans").fill("wort")
    page.frame_locator("#card").locator("#typeans").press("Enter")
    pw.expect(_qa(page).locator(".typeBad").first).to_be_visible()
    page.click("#menu summary")
    page.click("[data-action=edit]")
    page.click("#editbox .side")
    pw.expect(_draft(page).locator("#typeans")).to_be_visible()
    _field(page, "Back").press_sequentially("wort", delay=60)  # the preview's own box doesn't take the focus
    _field(page, "Back").fill("wort")
    page.click("#editbox [type=submit]")
    pw.expect(page.locator("#editbox .err")).to_contain_text("Couldn't check for changes from another device")
    _save(page)
    pw.expect(_qa(page).locator("#typeans")).to_have_text("wort")  # compared with what was typed before
    pw.expect(_qa(page).locator(".typeBad")).to_have_count(0)


def test_the_editor_fits_a_small_phone(page):
    page.set_viewport_size({"width": 390, "height": 700})
    page.goto("/browse?q=edit1")
    page.click(".cards button")
    assert page.evaluate("document.querySelector('#preview .tools').scrollWidth") <= 390
    page.click("#edit")
    pw.expect(_draft(page)).to_contain_text("edit1")
    for part in ("#editbox", "#editbox iframe", "#editbox [type=submit]"):
        box = page.locator(part).bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["y"] >= 0 and box["y"] + box["height"] <= 700, part
    assert page.locator("#editbox iframe").bounding_box()["height"] > 120


def _pick(page, *texts):
    for text in texts:
        page.click(f".cards button:has-text('{text}')")


def _said(page, text):
    pw.expect(page.locator("#bulk [role=status]")).to_have_text(text)


def _suspended(page):
    return page.locator(".cards .status:text-is('Suspended')")


def test_bulk_suspend_and_undo(page):
    page.goto("/browse?q=bulk0")
    pw.expect(page.locator(".pick").first).to_be_hidden()
    page.click("#select")
    pw.expect(page.locator("[data-do=suspend]")).to_be_disabled()
    _pick(page, "bulk01", "bulk02")
    pw.expect(page.locator("#preview")).to_be_hidden()  # a tap ticks, rather than opening the card
    page.locator(".pick").nth(4).check()
    pw.expect(page.locator(".picked strong")).to_have_text("3 selected")
    _pick(page, "bulk02")
    pw.expect(page.locator(".picked strong")).to_have_text("2 selected")
    page.click(".cards button:has-text('bulk06')", modifiers=["Shift"])  # from bulk02: the range follows its state
    pw.expect(page.locator(".picked strong")).to_have_text("1 selected")
    page.click(".cards button:has-text('bulk04')")
    page.click(".cards button:has-text('bulk07')", modifiers=["Shift"])
    pw.expect(page.locator(".picked strong")).to_have_text("5 selected")
    page.click("[data-do=suspend]")
    _said(page, "Suspended 5 cards.")
    pw.expect(_suspended(page)).to_have_count(5)
    pw.expect(page.locator(".picked strong")).to_have_text("5 selected")  # ready for another action
    page.click("[data-undo]")
    _said(page, "Undone.")
    pw.expect(_suspended(page)).to_have_count(0)
    pw.expect(page.locator("[data-undo]")).to_be_hidden()
    page.keyboard.press("Escape")
    pw.expect(page.locator(".pick").first).to_be_hidden()
    _pick(page, "bulk01")
    pw.expect(page.locator("#preview")).to_be_visible()


def test_bulk_select_all_covers_every_page(page):
    page.goto("/browse?q=bulk&deck=")
    page.click("#select")
    _pick(page, "bulk00")
    page.click(".pager a:has-text('Next')")
    pw.expect(page.locator(".pager")).to_contain_text("Page 2 of 2")
    pw.expect(page.locator(".picked strong")).to_have_text("1 selected")  # kept across pages
    assert "page=2" in page.url
    page.click("[data-all]")
    pw.expect(page.locator(".picked strong")).to_have_text("60 selected")
    pw.expect(page.locator(".pick:checked")).to_have_count(10)
    page.click("[data-ask=tag]")
    page.fill("#bulkbox [name=tags]", "many")
    page.keyboard.press("Enter")
    _said(page, "Tagged 60 notes.")
    page.click("[data-all]")  # everything is ticked: takes it all off
    pw.expect(page.locator(".picked strong")).to_have_text("0 selected")
    page.goto("/browse?q=tag:many")
    pw.expect(page.locator("#count")).to_have_text("60 cards")


def test_bulk_flag_move_and_cards_that_leave_the_search(page):
    page.goto("/browse?q=deck:Bulk bulk1")
    page.click("#select")
    _pick(page, "bulk10", "bulk11", "bulk12")
    page.click("[data-ask=flag]")
    page.select_option("#bulkbox [name=flag]", "3")
    page.click("#bulkbox [type=submit]")
    _said(page, "Flagged 3 cards.")
    pw.expect(page.locator(".cards .f3")).to_have_count(3)
    _pick(page, "bulk12")
    page.click("[data-ask=move]")
    page.select_option("#bulkbox [name=target]", label="Browsing")
    page.click("#bulkbox [type=submit]")
    _said(page, "Moved 2 cards to Browsing.")
    pw.expect(page.locator("#count")).to_have_text("8 cards")
    pw.expect(page.locator(".picked strong")).to_have_text("0 selected")  # nothing out of sight stays ticked
    page.click("[data-undo]")
    pw.expect(page.locator("#count")).to_have_text("10 cards")


def test_bulk_delete_asks_first(page):
    page.goto("/browse?q=bin")
    page.click("#select")
    page.click(".cards button >> nth=0")
    page.click("[data-ask=delete]")
    pw.expect(page.locator("#toll")).to_have_text("This deletes 1 note and its 2 cards, with their review history.")
    pw.expect(page.locator("#bulkbox [data-close]")).to_be_focused()
    page.keyboard.press("Escape")
    pw.expect(page.locator("#bulkbox")).to_be_hidden()
    pw.expect(page.locator(".pick").first).to_be_visible()  # Escape closed only the dialog
    pw.expect(page.locator("#count")).to_have_text("6 cards")
    page.click("[data-ask=delete]")
    page.click("#bulkbox [type=submit]")
    _said(page, "Deleted 1 note and its 2 cards.")
    pw.expect(page.locator("#count")).to_have_text("4 cards")
    page.click("[data-undo]")
    pw.expect(page.locator("#count")).to_have_text("6 cards")


def test_bulk_problems_show(page):
    page.goto("/browse?q=bulk3")
    page.click("#select")
    _pick(page, "bulk30")
    page.click("[data-ask=tag]")
    page.click("#bulkbox [type=submit]")
    pw.expect(page.locator("#bulkbox .err")).to_have_text("Type at least one tag.")
    page.fill("#bulkbox [name=tags]", "odd")
    page.route("**/api/cards/bulk", lambda r: r.abort())
    page.click("#bulkbox [type=submit]")
    pw.expect(page.locator("#bulkbox .err")).to_have_text("Something went wrong. Try again.")
    page.click("#bulkbox [data-close]")
    page.click("[data-do=suspend]")
    _said(page, "Something went wrong. Try again.")
    pw.expect(page.locator("[data-undo]")).to_be_hidden()
    page.unroute("**/api/cards/bulk")
    page.click("[data-do=suspend]")
    _said(page, "Suspended 1 card.")
    page.evaluate("fetch('/api/sync', { method: 'POST' })")  # e.g. the deck list in another tab
    page.wait_for_timeout(500)
    page.click("[data-undo]")
    pw.expect(page.locator("#bulk [role=status]")).to_contain_text("can't be undone")
    pw.expect(_suspended(page)).to_have_count(1)


def test_bulk_changes_sync_when_the_page_is_left(page):
    page.goto("/browse?q=bulk4")
    page.click("#select")
    _pick(page, "bulk40")
    with page.expect_response("**/api/cards/bulk") as done:
        page.click("[data-do=suspend]")
    token = done.value.json()["undo"]
    _said(page, "Suspended 1 card.")
    page.goto("/stats")
    page.wait_for_timeout(500)
    # Playwright doesn't report the beacon, but a sync ends Anki's undo history.
    assert page.request.post("/api/cards/bulk/undo", data={"undo": token}).status == 409


def test_bulk_bar_fits_a_small_phone(page):
    page.set_viewport_size({"width": 390, "height": 700})
    page.goto("/browse?q=bulk5")
    page.click("#select")
    _pick(page, "bulk50")
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    bar = page.locator("#bulk").bounding_box()
    assert bar["y"] + bar["height"] <= 701 and bar["height"] < 260
    page.locator(".cards li").last.scroll_into_view_if_needed()
    page.evaluate("scrollTo(0, document.body.scrollHeight)")
    last, bar = page.locator(".cards li").last.bounding_box(), page.locator("#bulk").bounding_box()
    assert last["y"] + last["height"] <= bar["y"] + 1  # the bar doesn't cover the last card


def test_stats_filters_and_phone_layout(page):
    page.set_viewport_size({"width": 390, "height": 700})
    for path in ("/", "/stats", "/browse", "/settings"):
        page.goto(path)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), path
    page.goto("/stats")
    page.click("text=Year")
    page.wait_for_url("**range=year")
    page.hover(".bars i:nth-child(1)")
    pw.expect(page.locator("#tip")).to_be_visible()


def test_fold_subdecks_on_the_deck_list(page):
    page.goto("/settings")
    page.fill("input[name=name][placeholder='New deck']", "Folder::Inside")
    page.click("button:has-text('Create')")
    pw.expect(page.locator(".msg")).to_have_text("Made Folder::Inside.")
    page.goto("/browse?q=undo12")
    page.click("#select")
    page.click(".cards button")
    page.click("[data-ask=move]")
    page.select_option("#bulkbox [name=target]", label="Folder › Inside")
    page.click("#bulkbox [type=submit]")
    _said(page, "Moved 1 card to Folder › Inside.")
    page.goto("/")
    inside, arrow = page.locator("a.deck:has-text('Inside')"), page.locator(".fold")
    if arrow.get_attribute("aria-expanded") == "false":
        arrow.click()
    pw.expect(inside).to_be_visible()
    with page.expect_response("**/api/decks/fold"):
        arrow.click()
    pw.expect(inside).to_be_hidden()
    page.reload()
    pw.expect(arrow).to_have_attribute("aria-expanded", "false")
    pw.expect(inside).to_be_hidden()
    arrow.click()
    pw.expect(inside).to_be_visible()


def test_rename_and_export_from_settings(page):
    page.set_viewport_size({"width": 390, "height": 700})
    page.goto("/settings")
    row = page.locator(".settings .row", has=page.locator(".name", has_text="Speech"))
    pw.expect(row.locator(".panel")).to_be_hidden()
    row.locator(".more").click()
    pw.expect(row.locator("input[name=name]")).to_have_value("Speech")
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    with page.expect_download() as download:
        row.locator("button:has-text('Export')").click()
    assert download.value.suggested_filename == "Speech.apkg"
    row.locator("input[name=name]").fill("Talking")
    row.locator("button:has-text('Rename')").click()
    pw.expect(page.locator(".msg")).to_have_text("Renamed to Talking.")


def test_optimize_and_presets(page):
    page.goto("/settings")
    page.locator(".row", has_text="Later").get_by_role("link", name="Options").click()
    page.check("[name=fsrs]")
    page.click("#optimize")
    pw.expect(page.locator("#optimized")).to_contain_text("no reviews to learn from")
    fitted = ", ".join(["0.5000"] * 21)
    page.route("**/optimize", lambda r: r.fulfill(json={"params": fitted, "message": "Fitted to 9 reviews."}))
    page.click("#optimize")
    pw.expect(page.locator("#optimized")).to_have_text("Fitted to 9 reviews.")
    pw.expect(page.locator("[name=fsrs_params]")).to_have_value(fitted)
    pw.expect(page.get_by_role("button", name="Save")).to_be_enabled()
    page.unroute("**/optimize")
    page.uncheck("[name=fsrs]")
    pw.expect(page.locator("#optimize")).to_be_hidden()
    page.on("dialog", lambda d: d.accept())  # the changes above aren't saved
    page.fill(".presets [name=name]", "Easy going")
    page.click(".presets button:has-text('New')")
    pw.expect(page.locator(".msg")).to_have_text("Made Easy going.")
    pw.expect(page.locator("#preset option:checked")).to_contain_text("Easy going")
    page.get_by_role("button", name="Save").click()
    pw.expect(page.locator(".msg")).to_have_text("Saved.")
    pw.expect(page.locator("#preset option:checked")).to_contain_text("Easy going (used by 1 deck)")


def test_deck_options(page):
    page.goto("/settings")
    page.locator(".row", has_text="Errors").get_by_role("link", name="Options").click()
    save = page.get_by_role("button", name="Save")
    assert save.is_disabled()
    # Only the open tab's box shows, and only the open scheduler's fields.
    assert page.locator("[name=new_preset]").is_visible() and not page.locator("[name=new_deck]").is_visible()
    page.get_by_text("This deck", exact=True).first.click()
    page.fill("[name=new_deck]", "2")
    assert page.locator("[name=graduating_interval_good]").is_visible()
    page.check("[name=fsrs]")
    assert not page.locator("[name=graduating_interval_good]").is_visible()
    page.select_option("select[name=review_order]:visible", label="Ascending retrievability")
    page.select_option("[name=new_card_sort_order]", label="Random")
    page.select_option("[name=new_card_gather_priority]", label="Random cards")  # already random: falls back
    assert page.locator("[name=new_card_sort_order]").input_value() == "0"
    page.select_option("[name=new_card_gather_priority]", label="Deck")
    save.click()
    page.wait_for_selector(".msg")
    assert page.locator("[name=new_deck]").input_value() == "2" and page.locator("[name=fsrs]").is_checked()
    assert page.locator("select[name=review_order]:visible").input_value() == "7" and save.is_disabled()
    page.uncheck("[name=fsrs]")  # the other tests expect Anki's defaults
    save.click()
    page.wait_for_function("!document.querySelector('[name=fsrs]').checked && document.querySelector('.msg')")
