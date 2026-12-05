"""The app's Shiny server on a free port of the loopback interface, in a thread of this process.

The socket is bound before the server starts (port 0: the system picks a free port), so that no
other program can take the port between choosing it and serving on it.  The server answers only
requests addressed to it by its loopback name and port (:class:`LocalOnly`), so that a web page
open in a browser cannot reach it through another host name (DNS rebinding) and a page of another
origin cannot open its websocket.
"""

from __future__ import annotations

import socket
import sys
import threading
import time
import urllib.error
import urllib.request

import uvicorn

HOST = "127.0.0.1"


class LocalOnly:
    """ASGI middleware: pass on only requests to this server's loopback address, and count the open
    websockets (one per page of the app).

    ``port`` is the server's port.  A request whose ``Host`` header is not ``127.0.0.1:<port>`` or
    ``localhost:<port>``, or a websocket whose ``Origin`` is another, is refused (HTTP 403).
    """

    def __init__(self, app, port: int):
        self.app = app
        self.hosts = {f"{HOST}:{port}", f"localhost:{port}"}
        self.origins = {f"http://{h}" for h in self.hosts}
        self.pages = 0                      # open websockets
        self.ever_connected = False
        self.last_change = time.monotonic()
        self._lock = threading.Lock()

    def _allowed(self, scope) -> bool:
        headers = dict(scope.get("headers") or [])
        host = headers.get(b"host", b"").decode("latin-1")
        origin = headers.get(b"origin")
        return host in self.hosts and (origin is None or origin.decode("latin-1") in self.origins)

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind in ("http", "websocket") and not self._allowed(scope):
            if kind == "http":
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                await send({"type": "http.response.body", "body": b"popsims: this server answers its own pages only"})
            else:
                await receive()                                     # websocket.connect
                await send({"type": "websocket.close", "code": 1008})
            return
        if kind != "websocket":
            await self.app(scope, receive, send)
            return
        self._count(+1)
        try:
            await self.app(scope, receive, send)
        finally:
            self._count(-1)

    def _count(self, step: int) -> None:
        with self._lock:
            self.pages += step
            self.ever_connected = self.ever_connected or step > 0
            self.last_change = time.monotonic()

    def closed_for(self) -> float | None:
        """Seconds since the last page of the app was closed (None while a page is open, or before
        the first page connected)."""
        with self._lock:
            if self.pages > 0 or not self.ever_connected:
                return None
            return time.monotonic() - self.last_change


class AppServer:
    """The Shiny app ``app`` (an ASGI application) served on ``127.0.0.1:port`` in a thread.

    Parameters
    ----------
    app : the app (the Shiny App of app/app.py); port : 0 for a free port
    """

    def __init__(self, app, *, port: int = 0):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform != "win32":
            # Lets a fixed port be used again at once after the program ends (on Windows this
            # option would let another program share the port, so it is not set there).
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((HOST, int(port)))
        self.port = int(self.sock.getsockname()[1])
        self.guard = LocalOnly(app, self.port)
        # log_config=None: the program's own logging (the launcher's); uvicorn's default formatter
        # asks the console about colours, and a windowed program on Windows has no console.
        config = uvicorn.Config(self.guard, log_config=None, access_log=False, lifespan="on",
                                timeout_graceful_shutdown=3)
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self._run, name="popsims-server", daemon=True)
        self.error: BaseException | None = None

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port}/"

    def _run(self) -> None:
        try:
            self.server.run(sockets=[self.sock])
        except BaseException as exc:            # kept for wait_ready and stop, which raise it
            self.error = exc
            raise

    def start(self) -> AppServer:
        self.thread.start()
        return self

    def wait_ready(self, timeout: float = 60.0) -> float:
        """Wait until the page answers HTTP 200; returns the seconds waited.

        Raises
        ------
        RuntimeError if the server stopped; TimeoutError if it did not answer in ``timeout`` seconds.
        """
        start = time.perf_counter()
        last = "no answer"
        while time.perf_counter() - start < timeout:
            if not self.thread.is_alive():
                raise RuntimeError(f"the app's server stopped before it answered: {self.error!r}")
            try:
                with urllib.request.urlopen(self.url, timeout=2) as response:
                    if response.status == 200:
                        return time.perf_counter() - start
                    last = f"HTTP {response.status}"
            except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
                last = repr(exc)
            time.sleep(0.05)
        raise TimeoutError(f"the app's server did not answer {self.url} in {timeout:.0f} s ({last})")

    def stop(self, timeout: float = 10.0) -> None:
        """Stop the server (open pages are disconnected) and wait for its thread."""
        self.server.should_exit = True
        self.thread.join(timeout)
        if self.thread.is_alive():
            self.server.force_exit = True
            self.thread.join(timeout)
        if self.thread.is_alive():
            raise RuntimeError(f"the app's server did not stop in {2 * timeout:.0f} s")
        self.sock.close()
