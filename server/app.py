"""Starlette app: sign-in, sync on open, the deck list, review, settings and their API."""

from __future__ import annotations

import asyncio
import html
import logging
import mimetypes
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

from anki.buildinfo import version as anki_version
from anki.errors import SearchError, SyncError, SyncErrorKind
from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .browse import browse_page, preview, row, search, status, unsuspend
from .bulk import ACTIONS as BULK_ACTIONS, count as bulk_count, run as bulk_run, undo as bulk_undo
from .limit import LoginLimit
from .profiles import ProfileStore
from .remind import loop as remind_loop
from .settings import Settings
from .syncserver import SyncServer
from .theme import HEAD as THEME_HEAD, TOGGLE
from .cardinfo import card_info
from .customstudy import start as start_study, study_tags
from . import deckadmin
from .decks import (MARKED, answer, bury, bury_note, card_sides, compare_typed, deck_list_html, next_card, other_decks, reset, set_due,
                    set_flag, set_marked, studied_today, suspend, suspend_note, undo)
from .importdeck import (Busy, DeckImportError, Jobs, add_deck, check_url, clear_temp, receive,
                         temp_path, validate)
from .manage import delete_deck, manage_page, more_today, set_hidden
from .note import Warn, draft as draft_note, edit as edit_note, read as read_note
from .options import make_preset, optimize, options_page, rename_preset, save as save_options
from .stats import stats_page
from .sync import SyncConflict, login, sync

log = logging.getLogger("anki_dashboard")
HERE = Path(__file__).parent
mimetypes.add_type("application/manifest+json", ".webmanifest")
LOGIN_HTML = (HERE / "templates" / "login.html").read_text(encoding="utf-8")
REVIEW_HTML = (HERE / "static" / "review.html").read_text(encoding="utf-8")
LOGIN_ERROR = '<p class="err">Wrong username or password</p>'
LOGIN_WAIT = '<p class="err">Too many attempts, try again in a few minutes</p>'


# Card media from the Anki media folder: a plain file name (any
# script, no path separators) with a media extension.
MEDIA_RE = re.compile(r"^[^/\\\x00]+\.(?:mp3|ogg|m4a|wav|woff2?|ttf|otf|jpe?g|png|gif|webp|svg|mp4|webm|js|css)$", re.I)
# Deck media is user content: never let it run scripts on this origin.
# Cached a day: deck fonts can be several megabytes.
MEDIA_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                 "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"}
# Signed media links last this long; each card fetch hands out a fresh one.
MEDIA_TOKEN_AGE = 12 * 3600
REVIEW_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# Top bar: back to the deck list on the left (on inner pages); Browse, Stats, Settings and who is signed in on the right.
NAV = ('<nav class="topbar"><span class="left">{back}</span>'
       '<span class="side"><a href="/browse" class="tab">🔎<span class="lbl"> Browse</span></a><a href="/stats" class="tab">📊<span class="lbl"> Stats</span></a><a href="/settings" class="tab">⚙️<span class="lbl"> Settings</span></a><span class="who">👤 {user}</span>' + TOGGLE +
       '<form method="post" action="/logout" style="margin:0"><button class="out">Sign out ↪</button></form>'
       '</span></nav>')
BACK = '<a href="/" class="tab">← Decks</a>'
SHELL = """<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
 <title>{title}</title><link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
 <link rel="stylesheet" href="/static/sync-widget.css">""" + THEME_HEAD.replace("{", "{{").replace("}", "}}") + """</head><body>{banner}{body}{shim}{footer}</body></html>"""
FOOTER = ('<footer style="text-align:center;font:12px sans-serif;opacity:.5;padding:16px 16px 24px">'
          '{}</footer>')
BANNER = '<div class="banner">{}</div>'


class PublicStatic(StaticFiles):
    """The app's own files, readable from the card frame's isolated origin (MathJax's fonts are CORS requests)."""

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Access-Control-Allow-Origin"] = "*"
        # Check for a new version every time, or a page can get the last release's styles and scripts.
        response.headers["Cache-Control"] = "no-cache"
        return response


class CardNotFound(Exception):
    pass


def create_app(settings: Settings) -> Starlette:
    store = ProfileStore(settings)
    footer = FOOTER.format(f"{html.escape(settings.version)} · Anki {anki_version}")
    sync_server = SyncServer(settings) if settings.sync_users else None

    def sync_widget(user: str, sync_complete: bool = False) -> str:
        last_sync = store.last_synced(user) or ""
        show_toast = " data-show-on-load" if sync_complete else ""
        return (f'<div id="syncbox" data-last-sync="{last_sync}">'
                '<button id="sync" type="button" aria-label="Sync now" '
                'title="Sync now; syncing clears Undo">↻</button>'
                '<span id="sync-status" role="status" aria-live="polite" '
                'title="Syncing clears Undo history."></span></div>'
                f'<div id="sync-toast" role="status" aria-live="polite" aria-atomic="true"{show_toast} hidden></div>'
                '<script src="/static/sync-widget.js"></script>')

    def app_footer(user: str, sync_complete: bool = False) -> str:
        return footer + sync_widget(user, sync_complete)

    def media_root(user: str | None) -> Path | None:
        """The signed-in profile's synced media, else ANKI_DASHBOARD_MEDIA_DIR (local dev)."""
        if user:
            own = store.media_dir(user)
            if own.is_dir() and any(own.iterdir()):
                return own
        return settings.media_dir

    media_tokens = URLSafeTimedSerializer(settings.secret_key, salt="media")
    media_links: dict[str, tuple[float, str]] = {}

    def media_base(user: str) -> str:
        """A media folder link for the card frame: deck scripts run there in an
        isolated origin that doesn't send the sign-in cookie, so the link signs itself.
        The same link is handed out for half its life, so the frame and cache keep it."""
        minted, link = media_links.get(user, (0.0, ""))
        if time.time() - minted > MEDIA_TOKEN_AGE / 2:
            minted, link = time.time(), f"/media/t/{media_tokens.dumps(user)}/"
            media_links[user] = (minted, link)
        return link

    def media_response(user: str | None, name: str, headers: dict) -> Response:
        root = media_root(user)
        path = root / name if root and MEDIA_RE.match(name) and name not in (".", "..") else None
        if not path or not path.is_file():
            return PlainTextResponse("not found", status_code=404)
        return FileResponse(path, headers=headers)

    def synced(user: str) -> str:
        """Sync on page load; the banner to show when it can't."""
        try:
            status = sync(store, settings, user)
            if status == "deferred":
                return '<div class="banner" id="sync-deferred">Sync paused while review is open.</div>'
        except SyncConflict:
            return BANNER.format("This account needs a full sync from desktop Anki. Studying still works here.")
        except Exception as e:  # sync server unreachable, ...
            if isinstance(e, SyncError) and e.kind == SyncErrorKind.AUTH:
                log.info("the sync server refused %s's stored sign-in", user)
                return BANNER.format("Not syncing: the sync server no longer accepts this sign-in. "
                                     "Sign out and sign in again. Studying still works here.")
            log.exception("sync failed for %s", user)
            return BANNER.format("Offline: progress will sync later.")
        return ""

    def deck_home(user: str) -> tuple[str, str]:
        """(banner, body): every deck."""
        banner = synced(user)
        with store.open_col(user) as col:
            decks = other_decks(col)
            studied = studied_today(col)
        if not decks:
            return banner, ('<p style="font-size:20px;padding:24px;text-align:center">No decks in this account yet. '
                            '<a href="/settings">Add a deck</a></p>')
        return banner, deck_list_html(decks, studied)

    async def home(request: Request):
        user = request.session.get("user")
        if not user or not store.exists(user):
            return RedirectResponse("/login", status_code=302)
        banner, body = await run_in_threadpool(deck_home, user)
        nav = NAV.format(back="", user=html.escape(user))
        sync_complete = not banner and request.query_params.get("review") == "finished"
        return HTMLResponse(SHELL.format(lang="en", title="Anki Dashboard", banner=banner + nav, body=body, shim="",
                                         footer=app_footer(user, sync_complete)))

    login_limit = LoginLimit()

    async def login_page(request: Request):
        # Post/redirect/get: Back and Refresh never resubmit the password form.
        if request.method == "GET":
            user = request.session.get("user")
            if user and store.exists(user):
                return RedirectResponse("/", status_code=303)
            page = LOGIN_HTML.replace("{footer}", footer)
            error = request.query_params.get("error")
            page = page.replace("{error}", LOGIN_WAIT if error == "wait" else LOGIN_ERROR if error else "")
            page = page.replace("</head>", THEME_HEAD + "</head>")
            return HTMLResponse(page, headers={"Cache-Control": "no-store"})
        form = await request.form()
        user = str(form.get("username", "")).strip()
        password = str(form.get("password", ""))
        started = login_limit.start(user)
        if started is None:
            log.info("sign-in blocked for %r: too many attempts", user)
            return RedirectResponse("/login?error=wait", status_code=303)
        try:
            await run_in_threadpool(login, store, settings, user, password)
        except Exception as e:
            if not (isinstance(e, SyncError) and e.kind == SyncErrorKind.AUTH):
                login_limit.refund(user, started)  # e.g. the sync server is down
            log.info("failed sign-in for %r: %s", user, e)
            return RedirectResponse("/login?error=1", status_code=303)
        login_limit.clear(user)
        request.session["user"] = user
        return RedirectResponse("/", status_code=303)

    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    async def healthz(request: Request):
        if sync_server and not sync_server.ok:
            return PlainTextResponse("the built-in sync server keeps stopping", status_code=503)
        return PlainTextResponse("ok")

    def signed_in(request: Request) -> str | None:
        user = request.session.get("user")
        return user if user and store.exists(user) else None

    async def media_file(request: Request):
        if not signed_in(request):
            return PlainTextResponse("signed out", status_code=401)
        return media_response(signed_in(request), request.path_params["name"], MEDIA_HEADERS)

    async def signed_media_file(request: Request):
        try:
            user = media_tokens.loads(request.path_params["token"], max_age=MEDIA_TOKEN_AGE)
        except BadSignature:
            return PlainTextResponse("signed out", status_code=401)
        if not isinstance(user, str) or not store.exists(user):
            return PlainTextResponse("signed out", status_code=401)
        # Fonts from the card frame's isolated origin are CORS requests; the link is its own credential.
        return media_response(user, request.path_params["name"],
                              {**MEDIA_HEADERS, "Access-Control-Allow-Origin": "*"})

    def api(fn):
        """JSON endpoint for a signed-in profile; fn(col, body, request) runs in a
        worker thread with the profile's collection open."""
        async def endpoint(request: Request):
            user = signed_in(request)
            if not user:
                return JSONResponse({"error": "signed out"}, status_code=401)
            body = await request.json() if request.method == "POST" else {}
            review_id = request.headers.get("X-Review-Id", "")

            def run():
                with store.open_col(user) as col:
                    if REVIEW_ID_RE.fullmatch(review_id):
                        store.review_heartbeat(user, review_id)
                    return fn(col, body, request)
            try:
                out = await run_in_threadpool(run)
                return out if isinstance(out, Response) else JSONResponse(out)
            except CardNotFound:
                return JSONResponse({"error": "no such card"}, status_code=404)
        return endpoint

    def card_or_404(col, cid):
        try:
            return col.get_card(int(cid))
        except Exception as e:  # anki raises NotFoundError
            raise CardNotFound(cid) from e

    async def study_deck(request: Request):
        user = signed_in(request)
        if not user:
            return RedirectResponse("/login", status_code=302)
        did = request.path_params["did"]

        def name():
            with store.open_col(user) as col:
                try:
                    deck = col.decks.get(did, default=False)
                except Exception:
                    deck = None
                return deck["name"] if deck else None
        title = await run_in_threadpool(name)
        if title is None:
            return RedirectResponse("/", status_code=302)
        last_sync = store.last_synced(user) or ""
        return HTMLResponse(REVIEW_HTML.replace("{did}", str(did)).replace("{title}", html.escape(title))
                            .replace("{last_sync}", str(last_sync))
                            .replace("</head>", THEME_HEAD + "</head>"))

    def api_deck_next(col, body, request):
        return {**next_card(col, request.path_params["did"]), "media": media_base(signed_in(request))}

    def api_deck_review_active(col, body, request):
        review_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(review_id, str) or not REVIEW_ID_RE.fullmatch(review_id):
            return JSONResponse({"error": "bad review id"}, status_code=400)
        store.review_heartbeat(signed_in(request), review_id)
        return {"ok": True}

    async def api_deck_review_end(request: Request):
        user = signed_in(request)
        if not user:
            return JSONResponse({"error": "signed out"}, status_code=401)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "bad review id"}, status_code=400)
        review_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(review_id, str) or not REVIEW_ID_RE.fullmatch(review_id):
            return JSONResponse({"error": "bad review id"}, status_code=400)

        def end_review():
            with store.open_col(user):
                store.review_end(user, review_id)
        await run_in_threadpool(end_review)
        return JSONResponse({"ok": True})

    def api_deck_answer(col, body, request):
        rating, cid = body.get("rating"), body.get("cid")
        if rating not in (1, 2, 3, 4) or not isinstance(cid, int):
            return JSONResponse({"error": "bad answer"}, status_code=400)
        card_or_404(col, cid)
        answer(col, cid, rating, int(body.get("ms", 0)))
        return {"ok": True}

    def api_card_action(col, body, request):
        cid, action, flag = body.get("cid"), body.get("action"), body.get("flag")
        simple = {"bury": bury, "suspend": suspend, "unsuspend": unsuspend, "bury-note": bury_note,
                  "suspend-note": suspend_note, "reset": reset}
        if type(cid) is not int or action not in (*simple, "flag", "due", "mark"):
            return JSONResponse({"error": "bad action"}, status_code=400)
        if action == "flag" and (type(flag) is not int or not 0 <= flag <= 7):
            return JSONResponse({"error": "bad flag"}, status_code=400)
        if action == "due" and not isinstance(body.get("days"), str):
            return JSONResponse({"error": "bad days"}, status_code=400)
        if action == "mark" and not isinstance(body.get("on"), bool):
            return JSONResponse({"error": "bad mark"}, status_code=400)
        card_or_404(col, cid)
        if action in simple:
            simple[action](col, cid)
        elif action == "due":
            try:
                set_due(col, cid, body["days"])
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
        elif action == "mark":
            set_marked(col, cid, body["on"])
        else:
            set_flag(col, cid, flag)
        return {"ok": True, "status": status(col, col.get_card(cid))}

    def api_card(col, body, request):
        cid = request.path_params["cid"]
        card_or_404(col, cid)
        return {**preview(col, cid), "media": media_base(signed_in(request))}

    def api_card_info(col, body, request):
        cid = request.path_params["cid"]
        card_or_404(col, cid)
        return card_info(col, cid)

    def strings(value, length=None) -> bool:
        return (isinstance(value, list) and len(value) == (length or len(value))
                and all(isinstance(v, str) for v in value))

    def api_card_note(col, body, request):
        """The note's fields and tags, or save changed ones."""
        cid = request.path_params["cid"]
        card = card_or_404(col, cid)
        if request.method == "GET":
            return read_note(col, cid)
        fields, tags, accept = body.get("fields"), body.get("tags"), body.get("accept")
        if (not isinstance(fields, dict) or not all(strings(v, 2) for v in fields.values())
                or not (tags is None or strings(tags, 2)) or not isinstance(accept, str)):
            return JSONResponse({"error": "bad note"}, status_code=400)
        try:
            edit_note(col, cid, fields, tags, accept)
        except Warn as e:
            return JSONResponse({"warning": str(e)}, status_code=409)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        note = col.get_note(card.nid)
        return {"cid": cid, **card_sides(col, col.get_card(cid)), "marked": note.has_tag(MARKED),
                "rows": [row(col, c) for c in note.card_ids()]}

    def api_card_draft(col, body, request):
        """The card as it would look with these fields, for the editor's preview."""
        cid, fields = request.path_params["cid"], body.get("fields")
        if not isinstance(fields, dict) or not strings(list(fields.values())):
            return JSONResponse({"error": "bad note"}, status_code=400)
        card_or_404(col, cid)
        try:
            return {**draft_note(col, cid, fields), "media": media_base(signed_in(request))}
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    def api_browse_cards(col, body, request):
        """Every card a search finds, for Browse's "Select all"."""
        deck = request.query_params.get("deck", "")
        try:
            return {"cids": search(col, request.query_params.get("q", ""), int(deck) if deck.isdecimal() else None)}
        except SearchError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    def api_bulk(col, body, request):
        cids, action, value = body.get("cids"), body.get("action"), body.get("value")
        kinds = {"flag": int, "move": int, "tag": str, "untag": str}
        if (not isinstance(cids, list) or not cids or not all(type(c) is int for c in cids)
                or action not in (*BULK_ACTIONS, "count") or type(value) is not kinds.get(action, type(value))
                or (action == "flag" and not 0 <= value <= 7)):
            return JSONResponse({"error": "bad action"}, status_code=400)
        if action == "count":
            return bulk_count(col, cids)
        try:
            return bulk_run(col, cids, action, value)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    def api_bulk_undo(col, body, request):
        if not isinstance(body.get("undo"), str):
            return JSONResponse({"error": "bad undo"}, status_code=400)
        try:
            bulk_undo(col, body["undo"])
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return {"ok": True}

    def api_deck_undo(col, body, request):
        return {"undone": undo(col)}

    def api_deck_typed(col, body, request):
        cid, typed = body.get("cid"), body.get("typed", "")
        if not isinstance(cid, int) or not isinstance(typed, str):
            return JSONResponse({"error": "bad answer"}, status_code=400)
        card_or_404(col, cid)
        return {"html": compare_typed(col, cid, typed[:2000])}

    def api_deck_fold(col, body, request):
        did, folded = body.get("did"), body.get("folded")
        if type(did) is not int or not isinstance(folded, bool):
            return JSONResponse({"error": "bad deck"}, status_code=400)
        try:
            deckadmin.fold(col, did, folded)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=404)
        return {"ok": True}

    def api_deck_more(col, body, request):
        did, amount = body.get("did"), body.get("amount", 10)
        if type(did) is not int or type(amount) is not int or not 1 <= amount <= 9999:
            return JSONResponse({"error": "bad deck or amount"}, status_code=400)
        try:
            return {"limit": more_today(col, did, amount)}
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=404)

    def api_deck_study(col, body, request):
        """Custom study: the deck's tags to choose from, or start a session."""
        did = request.path_params["did"]
        if not col.decks.get(did, default=False):
            return JSONResponse({"error": "That deck is gone."}, status_code=404)
        if request.method == "GET":
            return {"tags": study_tags(col, did)}
        kind, amount, tags = body.get("kind"), body.get("amount"), body.get("tags")
        if (not isinstance(kind, str) or type(amount) is not int or not isinstance(tags, list)
                or not all(isinstance(t, str) for t in tags)):
            return JSONResponse({"error": "bad custom study"}, status_code=400)
        try:
            return {"did": start_study(col, did, kind, amount, tags)}
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    def inner_page(user: str, title: str, body: str) -> str:
        return SHELL.format(lang="en", title=f"Anki Dashboard · {title}", banner=NAV.format(back=BACK, user=html.escape(user)),
                            body=body, shim="", footer=app_footer(user))

    def settings_html(user: str, body: str) -> str:
        return inner_page(user, "Settings", body)

    async def stats(request: Request):
        user = signed_in(request)
        if not user:
            return RedirectResponse("/login", status_code=302)
        deck, span = request.query_params.get("deck", ""), request.query_params.get("range", "")

        def render():
            with store.open_col(user) as col:
                return stats_page(col, int(deck) if deck.isdecimal() else None, span)
        return HTMLResponse(inner_page(user, "Stats", await run_in_threadpool(render)))

    async def browse(request: Request):
        user = signed_in(request)
        if not user:
            return RedirectResponse("/login", status_code=302)
        args = request.query_params
        deck, page = args.get("deck", ""), args.get("page", "")

        def render():
            with store.open_col(user) as col:
                return browse_page(col, args.get("q", ""), int(deck) if deck.isdecimal() else None,
                                   int(page) if page.isdecimal() else 1)
        return HTMLResponse(inner_page(user, "Browse", await run_in_threadpool(render)))

    async def settings_page(request: Request):
        user = signed_in(request)
        if not user:
            return RedirectResponse("/login", status_code=302)
        if request.method == "GET":
            def render():
                with store.open_col(user) as col:
                    return manage_page(col, msg=request.query_params.get("msg", "")[:200])
            return HTMLResponse(settings_html(user, await run_in_threadpool(render)))
        form = await request.form()
        action = str(form.get("action", ""))
        try:
            did = int(form.get("did", "0"))
        except ValueError:
            did = 0

        def act():
            with store.open_col(user) as col:
                if action in ("hide", "show") and did:
                    set_hidden(col, did, action == "hide")
                    done = "Hidden." if action == "hide" else "Shown again."
                elif action == "delete" and did:
                    try:
                        delete_deck(col, did)
                    except ValueError as e:
                        return 400, manage_page(col, error=str(e))
                    done = "Deleted."
                elif action in ("create", "rename", "rebuild", "empty"):
                    name = str(form.get("name", ""))[:200]
                    try:
                        if action == "create":
                            done = f"Made {deckadmin.create(col, name)}."
                        elif action == "rename":
                            done = f"Renamed to {deckadmin.rename(col, did, name)}."
                        elif action == "rebuild":
                            n = deckadmin.rebuild(col, did)
                            done = f"Rebuilt with {n:,} card{'' if n == 1 else 's'}." if n else "Rebuilt, but no cards match its search now."
                        else:
                            deckadmin.empty(col, did)
                            done = "Emptied."
                    except ValueError as e:
                        return 400, manage_page(col, error=str(e))
                else:
                    return 400, manage_page(col, error="Unknown action.")
            try:
                sync(store, settings, user)
            except Exception:  # offline or conflict: the change syncs later
                log.exception("sync after %s failed for %s", action, user)
            return 303, done
        status, out = await run_in_threadpool(act)
        if status == 303:
            from urllib.parse import quote
            return RedirectResponse(f"/settings?msg={quote(out)}" if out else "/settings", status_code=303)
        return HTMLResponse(settings_html(user, out), status_code=status)

    async def deck_export(request: Request):
        user = signed_in(request)
        if not user:
            return RedirectResponse("/login", status_code=302)
        did, path = request.path_params["did"], temp_path(settings, user)

        def run():
            with store.open_col(user) as col:
                try:
                    deckadmin.export(col, did, path, request.query_params.get("progress") == "1")
                    return 200, deckadmin.file_name(col, did)
                except ValueError as e:
                    return 404, manage_page(col, error=str(e))
        try:
            status, out = await run_in_threadpool(run)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        if status != 200:
            return HTMLResponse(settings_html(user, out), status_code=status)
        return FileResponse(path, filename=out, media_type="application/octet-stream", headers={"Cache-Control": "no-store"},
                            background=BackgroundTask(path.unlink, missing_ok=True))

    async def deck_options(request: Request):
        user = signed_in(request)
        if not user:
            return RedirectResponse("/login", status_code=302)
        did = request.path_params["did"]
        form = dict(await request.form()) if request.method == "POST" else None
        args = request.query_params

        def run():
            with store.open_col(user) as col:
                if form is None:
                    preset = args.get("preset", "")
                    try:
                        return 200, options_page(col, did, int(preset) if preset.isdecimal() else None, msg=args.get("msg", "")[:200])
                    except ValueError as e:
                        return 404, manage_page(col, error=str(e))
                try:
                    save_options(col, did, form)
                except ValueError as e:
                    try:
                        return 400, options_page(col, did, error=str(e))
                    except ValueError:  # the deck itself is gone
                        return 404, manage_page(col, error=str(e))
            try:
                sync(store, settings, user)
            except Exception:  # offline or conflict: the change syncs later
                log.exception("sync after deck options failed for %s", user)
            return 303, ""
        status, out = await run_in_threadpool(run)
        if status == 303:
            return RedirectResponse(f"/settings/deck/{did}?msg=Saved.", status_code=303)
        return HTMLResponse(inner_page(user, "Deck options", out), status_code=status)

    def api_optimize(col, body, request):
        preset, params = body.get("preset"), body.get("params")
        if type(preset) is not int or not isinstance(params, str):
            return JSONResponse({"error": "bad preset"}, status_code=400)
        try:
            return optimize(col, request.path_params["did"], preset, params)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    async def deck_preset(request: Request):
        """Make, copy or rename a preset from a deck's options page."""
        user = signed_in(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        did, form = request.path_params["did"], await request.form()
        action, name, preset = (str(form.get(k, "")) for k in ("action", "name", "preset"))
        shown = int(preset) if preset.isdecimal() else 0

        def run():
            with store.open_col(user) as col:
                try:
                    if action in ("new", "copy"):
                        to = make_preset(col, name[:100], shown if action == "copy" else None)
                        done = f"Made {' '.join(name.split())}."
                    elif action == "rename":
                        rename_preset(col, shown, name[:100])
                        to, done = shown, f"Renamed to {' '.join(name.split())}."
                    else:
                        raise ValueError("Unknown action.")
                except ValueError as e:
                    try:
                        return 400, options_page(col, did, error=str(e))
                    except ValueError:  # the deck itself is gone
                        return 404, manage_page(col, error=str(e))
            try:
                sync(store, settings, user)
            except Exception:  # offline or conflict: the change syncs later
                log.exception("sync after preset change failed for %s", user)
            return 303, urlencode({"preset": to, "msg": done})
        status, out = await run_in_threadpool(run)
        if status == 303:
            return RedirectResponse(f"/settings/deck/{did}?{out}", status_code=303)
        return HTMLResponse(inner_page(user, "Deck options", out), status_code=status)

    jobs = Jobs()
    clear_temp(settings)

    async def deck_import(request: Request):
        user = signed_in(request)
        if not user:
            return JSONResponse({"error": "signed out"}, status_code=401)
        if request.method == "GET":
            job = jobs.get(user)
            return JSONResponse(job.as_dict() if job else {"stage": None})
        if jobs.running(user):
            return JSONResponse({"error": str(Busy())}, status_code=409)
        path = temp_path(settings, user)
        url = None
        try:
            if request.headers.get("content-type", "").startswith("application/octet-stream"):
                await receive(request.stream(), path, settings.import_max_bytes)
                await run_in_threadpool(validate, path)
            else:
                async with request.form() as form:
                    url = str(form.get("url", "")).strip()
                if not url:
                    raise DeckImportError("Paste a link or pick a file.")
                await run_in_threadpool(check_url, url)
            jobs.start(user, lambda job: add_deck(store, settings, user, job, path, url))
        except (DeckImportError, Busy) as e:
            path.unlink(missing_ok=True)
            return JSONResponse({"error": str(e)}, status_code=409 if isinstance(e, Busy) else 400)
        except BaseException:
            path.unlink(missing_ok=True)  # e.g. the browser went away mid-upload
            raise
        return JSONResponse({"ok": True}, status_code=202)

    async def api_sync(request: Request):
        user = signed_in(request)
        if not user:
            return JSONResponse({"error": "signed out"}, status_code=401)
        body = {}
        if request.headers.get("content-type", "").startswith("application/json"):
            try:
                body = await request.json()
            except Exception:
                pass
        review_id = body.get("review") if isinstance(body, dict) and body.get("force") is True else None
        if not isinstance(review_id, str) or not REVIEW_ID_RE.fullmatch(review_id):
            review_id = None
        try:
            status = await run_in_threadpool(sync, store, settings, user, review_id)
            return JSONResponse({"status": status, "last_synced": store.last_synced(user)})
        except SyncConflict:
            return JSONResponse({"status": "conflict", "last_synced": store.last_synced(user)})
        except Exception:
            log.exception("sync failed for %s", user)
            return JSONResponse({"status": "offline", "last_synced": store.last_synced(user)})

    @asynccontextmanager
    async def lifespan(app):
        if sync_server:
            await sync_server.start()
        task = asyncio.create_task(remind_loop(store, settings)) if settings.reminders else None
        yield
        if task:
            task.cancel()
        store.close_all()
        if sync_server:
            await sync_server.stop()

    app = Starlette(
        lifespan=lifespan,
        routes=[
            Route("/", home),
            Route("/course/{key}", lambda r: RedirectResponse("/", status_code=301)),  # old dashboards
            Route("/login", login_page, methods=["GET", "POST"]),
            Route("/logout", logout, methods=["POST"]),
            Route("/healthz", healthz),
            *(sync_server.routes() if sync_server else ()),
            Route("/favicon.ico", lambda r: RedirectResponse("/static/favicon.svg", status_code=301)),
            Route("/stats", stats),
            Route("/browse", browse),
            Route("/settings", settings_page, methods=["GET", "POST"]),
            Route("/settings/deck/{did:int}", deck_options, methods=["GET", "POST"]),
            Route("/settings/deck/{did:int}/export", deck_export),
            Route("/settings/deck/{did:int}/optimize", api(api_optimize), methods=["POST"]),
            Route("/settings/deck/{did:int}/preset", deck_preset, methods=["POST"]),
            Route("/settings/import", deck_import, methods=["GET", "POST"]),
            Route("/decks", lambda r: RedirectResponse("/settings", status_code=301)),  # its old address
            Route("/study/deck/{did:int}", study_deck),
            Route("/api/decks/{did:int}/next", api(api_deck_next)),
            Route("/api/decks/{did:int}/study", api(api_deck_study), methods=["GET", "POST"]),
            Route("/api/decks/answer", api(api_deck_answer), methods=["POST"]),
            Route("/api/decks/review/active", api(api_deck_review_active), methods=["POST"]),
            Route("/api/decks/review/end", api_deck_review_end, methods=["POST"]),
            Route("/api/browse/cards", api(api_browse_cards)),
            Route("/api/cards/bulk", api(api_bulk), methods=["POST"]),
            Route("/api/cards/bulk/undo", api(api_bulk_undo), methods=["POST"]),
            Route("/api/cards/{cid:int}", api(api_card)),
            Route("/api/cards/{cid:int}/info", api(api_card_info)),
            Route("/api/cards/{cid:int}/note", api(api_card_note), methods=["GET", "POST"]),
            Route("/api/cards/{cid:int}/draft", api(api_card_draft), methods=["POST"]),
            Route("/api/cards/action", api(api_card_action), methods=["POST"]),
            Route("/api/decks/undo", api(api_deck_undo), methods=["POST"]),
            Route("/api/decks/typed", api(api_deck_typed), methods=["POST"]),
            Route("/api/decks/fold", api(api_deck_fold), methods=["POST"]),
            Route("/api/decks/more", api(api_deck_more), methods=["POST"]),
            Route("/api/sync", api_sync, methods=["POST"]),
            Route("/media/{name}", media_file),
            Route("/media/t/{token}/{name}", signed_media_file),
            Mount("/static", PublicStatic(directory=HERE / "static"), name="static"),
        ],
        middleware=[Middleware(SessionMiddleware, secret_key=settings.secret_key, session_cookie="anki_dashboard",
                               max_age=180 * 86400, same_site="lax", https_only=settings.secure_cookies)],
    )
    app.state.store = store
    app.state.sync_server = sync_server
    return app
