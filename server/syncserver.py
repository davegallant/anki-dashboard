"""The optional built-in sync server: Anki's official one, run beside the app and reached through its port."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import socket
import sys
from tempfile import SpooledTemporaryFile
from urllib.parse import urlsplit

import httpx
from starlette.background import BackgroundTask
from starlette.datastructures import UploadFile
from starlette.requests import ClientDisconnect, Request
from starlette.responses import PlainTextResponse, Response, StreamingResponse
from starlette.routing import Route

from .limit import LoginLimit

log = logging.getLogger("anki_dashboard")
COMMAND = (sys.executable, "-m", "anki.syncserver")
RETRY = 1.0  # seconds before the first restart; doubles up to 30 while it keeps failing
STEADY = 10  # seconds it has to run for a start to count as a good one
NAME_RE = re.compile(r"[A-Za-z0-9_.@-]{1,64}")  # as in profiles.py: it names a folder
HASH_RE = re.compile(r"\$pbkdf2-sha256\$i=\d+(,l=\d+)?\$[A-Za-z0-9+/]{11,64}\$[A-Za-z0-9+/]{16,86}")
# Headers about one connection, not the request; cookies are the website's own.
DROP = {"host", "connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade",
        "proxy-authorization", "proxy-authenticate", "cookie"}


class TooLarge(Exception):
    pass


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def is_hash(password: str) -> bool:
    return password.startswith("$pbkdf2")


def parse_users(text: str) -> tuple[str, ...]:
    """ANKI_DASHBOARD_SYNC_USERS: user:password pairs separated by spaces. Errors never repeat a password."""
    users = tuple(text.split())
    names = []
    for n, user in enumerate(users, 1):
        name, _, password = user.partition(":")
        if not NAME_RE.fullmatch(name) or name in (".", "..") or not password:
            raise ValueError(f"entry {n} is not user:password (names use letters, digits and _ . @ -)")
        if name in names:
            raise ValueError(f"{name} is listed twice")
        # The server would accept a malformed hash, then crash at the first sign-in.
        if is_hash(password) and not HASH_RE.fullmatch(password):
            raise ValueError(f"the password hash for {name} is malformed; if a shell or Compose file read it, "
                             "quote it or write each $ as $$")
        names.append(name)
    if len({is_hash(u.partition(":")[2]) for u in users}) > 1:
        raise ValueError("use a password hash for every account or for none")
    return users


def server_env(settings) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ANKI_DASHBOARD_", "SYNC_")) and k != "PASSWORDS_HASHED"}
    env.setdefault("RUST_LOG", "anki=warn")  # the app already logs each request
    env |= {"SYNC_BASE": str(settings.data / "sync"), "SYNC_HOST": "127.0.0.1",
            "SYNC_PORT": str(urlsplit(settings.sync_endpoint).port)}
    env |= {f"SYNC_USER{n}": user for n, user in enumerate(settings.sync_users, 1)}
    if is_hash(settings.sync_users[0].partition(":")[2]):
        env["PASSWORDS_HASHED"] = "1"
    return env


class SyncServer:
    def __init__(self, settings):
        self.settings = settings
        self.proc: asyncio.subprocess.Process | None = None
        self.failures = 0  # quick exits in a row
        self._task: asyncio.Task | None = None
        self._limit = LoginLimit()
        self._max = int(os.environ.get("MAX_SYNC_PAYLOAD_MEGS", "100")) * 2**20  # the sync server's own limit and default

    @property
    def ok(self) -> bool:
        return self.failures < 3

    async def start(self) -> None:
        """Start it, and wait until it answers or keeps failing."""
        # No environment proxies: this only ever talks to 127.0.0.1. No read timeout: large uploads take a while.
        self._http = httpx.AsyncClient(base_url=self.settings.sync_endpoint, trust_env=False,
                                       timeout=httpx.Timeout(None, connect=5))
        (self.settings.data / "sync").mkdir(parents=True, exist_ok=True)
        self._task = asyncio.create_task(self._keep_running())
        for _ in range(200):
            try:
                await self._http.get("health", timeout=1)
                log.info("built-in sync server ready for %s", ", ".join(u.partition(":")[0] for u in self.settings.sync_users))
                return
            except httpx.HTTPError:
                if not self.ok:
                    return
                await asyncio.sleep(0.05)

    async def stop(self) -> None:
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        await self._http.aclose()

    async def _keep_running(self) -> None:
        try:
            while True:
                self.proc = await asyncio.create_subprocess_exec(*COMMAND, env=server_env(self.settings))
                try:
                    await asyncio.wait_for(self.proc.wait(), STEADY)
                except TimeoutError:
                    self.failures = 0
                    await self.proc.wait()
                self.failures += 1
                delay = min(RETRY * 2 ** min(self.failures - 1, 5), 30)
                log.error("the built-in sync server stopped (exit %s); restarting in %g s", self.proc.returncode, delay)
                await asyncio.sleep(delay)
        finally:
            if self.proc and self.proc.returncode is None:
                self.proc.terminate()
                try:
                    await asyncio.wait_for(self.proc.wait(), 10)
                except TimeoutError:
                    self.proc.kill()
                    await self.proc.wait()

    def routes(self) -> list[Route]:
        return [Route(f"/{part}/{{call}}", self._forward, methods=["GET", "POST"]) for part in ("sync", "msync")]

    async def _forward(self, request: Request) -> Response:
        call = request.path_params["call"]
        if not call.isalnum():
            return PlainTextResponse("not found", status_code=404)
        # hostKey swaps a password for a key. Its username is packed in the body, so all devices share one count.
        guess = self._limit.start("") if request.url.path == "/sync/hostKey" else 0.0
        if guess is None:
            log.info("device sign-in blocked: too many attempts")
            return PlainTextResponse("Too many attempts, try again in a few minutes", status_code=429)
        try:
            back = await self._send(request)
        except TooLarge:
            if guess:
                self._limit.refund("", guess)
            log.warning("sync request %s refused: over %d MB", call, self._max // 2**20)
            return PlainTextResponse("upload too large", status_code=413)
        except (httpx.HTTPError, ClientDisconnect, OSError) as e:  # OSError: no room for the temporary file
            if guess:
                self._limit.refund("", guess)
            log.warning("sync request %s failed: %r", call, e)
            return PlainTextResponse("sync server unavailable", status_code=502)
        if guess and back.status_code == 200:
            self._limit.clear("")
        elif guess and back.status_code != 403:
            self._limit.refund("", guess)
        response = StreamingResponse(back.aiter_raw(), status_code=back.status_code, background=BackgroundTask(back.aclose))
        response.raw_headers = [(k.lower(), v) for k, v in back.headers.raw if k.decode().lower() not in DROP]
        return response

    async def _send(self, request: Request) -> httpx.Response:
        """Pass a request on, reading its body first so that it goes out with a Content-Length.

        Anki sends chunked bodies, and the sync server answers once it has the data, without waiting for the
        end-of-body marker. If that marker arrives late, the connection is reset in the middle of the answer."""
        headers = [(k, v) for k, v in request.headers.items() if k not in DROP and k != "content-length"]
        with SpooledTemporaryFile(max_size=2**20) as file:  # in memory up to 1 MB, then on disk
            body = UploadFile(file, size=0)  # does the disk work in a thread
            if request.method == "POST":
                async for chunk in request.stream():
                    if body.size + len(chunk) > self._max:
                        raise TooLarge
                    await body.write(chunk)
                await body.seek(0)
                headers.append(("content-length", str(body.size)))

            async def chunks():
                while chunk := await body.read(2**18):
                    yield chunk

            out = self._http.build_request(
                request.method, request.url.path.lstrip("/"), params=request.query_params, headers=headers,
                content=chunks() if request.method == "POST" else None)
            return await self._http.send(out, stream=True)
