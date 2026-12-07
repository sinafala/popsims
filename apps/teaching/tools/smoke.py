"""Smoke test of the running app: visit every tab and sub-tab in headless Chrome, run SPEHS once,
and record each output's fingerprint (a hash of its image or its text) and any Shiny output
errors. Two apps that should behave the same (say, before and after a refactor) give the same
fingerprints, because the app is seeded.

    ~/.venvs/ccpm-teach/bin/python apps/teaching/tools/smoke.py APP_DIR OUT.json [--port 8855]
    ~/.venvs/ccpm-teach/bin/python apps/teaching/tools/smoke.py --site SITE_DIR OUT.json

APP_DIR is the folder holding app.py, run with `shiny run`. With --site, SITE_DIR is a Shinylive
export (`make site`), served as static files; the app then runs in the browser (Pyodide) inside
an iframe. Images can differ between the two (the browser has its own library versions), so
compare fingerprints within one mode. Needs Google Chrome (headless, driven over the DevTools
protocol). Exit status 1 if any output shows an error, 2 if the app does not start.
"""
import argparse
import asyncio
import hashlib
import json
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# The app's document. A Shinylive export runs the app in the page's one top-level iframe
# (main() switches DOC for --site); the app's own plots use iframes too, inside the app.
DOC = "document"
SITE_DOC = ("(document.querySelector('iframe') ? "
            "document.querySelector('iframe').contentDocument : document)")

# Every output's fingerprint: images by their bytes, everything else by its text.
COLLECT = """(() => {
  const D = DOC;
  const out = {};
  D.querySelectorAll('.shiny-bound-output').forEach(e => {
    if (!e.id || e.offsetParent === null) return;
    const img = e.querySelector('img');
    out[e.id] = img ? 'img:' + img.src.length + ':' + img.src.slice(-200) : 'txt:' + e.innerText;
  });
  const errors = [...D.querySelectorAll('.shiny-output-error')]
    .filter(e => e.offsetParent !== null).map(e => (e.id || '?') + ': ' + e.innerText.slice(0, 200));
  // surface panels (surfaces.py) are drawn by Plotly from pushed data, not Shiny outputs
  D.querySelectorAll('.surface-panel').forEach(e => {
    if (e.offsetParent === null) return;
    if (!e.data) { errors.push(e.id + ': surface panel not drawn'); return; }
    if (e.innerText.includes('WebGL is not supported')) { errors.push(e.id + ': no WebGL'); return; }
    const s = JSON.stringify(e.data);
    out[e.id] = 'surface:' + s.length + ':' + s.slice(-200);
  });
  return {out, errors};
})()"""

TABS = (
    "Fertility", "Mortality", "Migration",
    ["Results", ["Population size", "Growth rate", "Sex ratio", "Dependency",
                 "Rates", "Age pyramid", "Population (3D)", "Age shares (3D)",
                 "Sex ratio by age", "Export"]],
    ["Observation", ["Lexis diagram", "Coverage", "Death rates", "Fertility rates",
                     "One person", "Rounds"]],
    ["SPEHS", ["Overview", "Structure", "Partnerships", "HIV", "Lexis diagram", "Rates",
               "One person", "Networks", "Rounds", "Export"]],
    ["Scenarios", ["By year", "Surfaces"]],
    "About",
)


# tabs whose results need a Run first: (the button, the status line that starts "Done")
RUN_BUTTONS = {"SPEHS": ("ps_run", "ps_status"), "Scenarios": ("sc_run", "sc_status")}


def free_port(port):
    """`port` if it and the browser's port (`port` + 1000) are free, else the next such pair.
    Another program may hold the default (2026-12-04: another session's preview server held
    8765; the app could not start there, and the test read that other site)."""
    import socket
    for p in range(port, port + 100):
        ok = True
        for q in (p, p + 1000):
            with socket.socket() as s:
                try:
                    s.bind(("127.0.0.1", q))
                except OSError:
                    ok = False
        if ok:
            if p != port:
                print(f"port {port} is taken: using {p}", flush=True)
            return p
    raise SystemExit(f"no free port from {port}")


class CDP:
    def __init__(self, ws):
        self.ws, self.i = ws, 0

    async def call(self, method, **params):
        self.i += 1
        mid = self.i
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg["result"]

    async def js(self, expr):
        r = await self.call("Runtime.evaluate", expression=expr, returnByValue=True,
                            awaitPromise=True)
        return r["result"].get("value")


async def idle(c, extra=1.0, timeout=120):
    """Waits until nothing is recalculating. Returns None, or on a timeout what was still busy
    (an intermittent stall of the test harness was seen twice on 3 December; this names it)."""
    t0 = time.time()
    await asyncio.sleep(0.5)
    while time.time() - t0 < timeout:
        busy = await c.js(f"{DOC}.documentElement.classList.contains('shiny-busy') || "
                          f"[...{DOC}.querySelectorAll('.recalculating')]"
                          ".some(e => e.offsetParent !== null)")
        if not busy:
            await asyncio.sleep(extra)
            return None
        await asyncio.sleep(0.3)
    return await c.js(f"'busy=' + {DOC}.documentElement.classList.contains('shiny-busy') + "
                      f"'; recalculating: ' + [...{DOC}.querySelectorAll('.recalculating')]"
                      ".filter(e => e.offsetParent !== null).map(e => e.id).join(', ')")


def click(text):
    """JavaScript that clicks the visible tab link labelled `text` (labels such as "Export"
    recur in several tabsets)."""
    return (f"(() => {{ const a = [...{DOC}.querySelectorAll('a.nav-link')]"
            f".find(a => a.textContent.trim() === {json.dumps(text)} && a.offsetParent !== null);"
            " if (!a) return false; a.click(); return true; })()")


async def drive(url, port):
    targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list"))
    page = next(t for t in targets if t["type"] == "page")
    result = {"outputs": {}, "errors": [], "missing_tabs": []}
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=2**28) as ws:
        c = CDP(ws)
        await c.call("Page.enable")
        await c.call("Runtime.enable")
        await c.call("Emulation.setDeviceMetricsOverride", width=1440, height=1000,
                     deviceScaleFactor=1, mobile=False)
        await c.call("Page.navigate", url=url)
        t0 = time.time()     # a browser build first loads Pyodide and the app (up to minutes)
        while time.time() - t0 < 300 and not await c.js(f"!!{DOC}.querySelector('a.nav-link')"):
            await asyncio.sleep(1)
        await idle(c, extra=2)

        async def visit(label):
            t = time.time()
            if not await c.js(click(label)):
                result["missing_tabs"].append(label)
                print(f"  {label}: not found", flush=True)
                return False
            stuck = await idle(c)
            print(f"  {label}: {time.time() - t:.1f} s", flush=True)
            if stuck:
                result["errors"].append(f"[{label}] stalled for 120 s: {stuck}")
            got = await c.js(COLLECT.replace("DOC", DOC, 1))
            result["outputs"].update(got["out"])
            result["errors"] += [f"[{label}] {e}" for e in got["errors"]]
            return True

        for tab in TABS:
            if isinstance(tab, str):
                await visit(tab)
                continue
            top, subs = tab
            if not await visit(top):
                continue
            if top in RUN_BUTTONS:
                button, status = RUN_BUTTONS[top]
                await c.js(f"{DOC}.getElementById('{button}').click()")
                for _ in range(1200):
                    txt = await c.js(f"({DOC}.getElementById('{status}')||{{}}).innerText||''")
                    if txt.startswith("Done"):
                        break
                    await asyncio.sleep(0.5)
                await idle(c, extra=2)
            for sub in subs:
                await visit(sub)
    return result


# The site's static server: http.server's, with a listen queue of 256, not 5. Pyodide fetches
# its packages all at once, and with a queue of 5 some fetches fail ("Failed to fetch") and the
# page never loads (two of four loads failed; five of five loaded with 256).
SITE_SERVER = """
import http.server, sys
class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 256
Server(("127.0.0.1", int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()
"""


def stop(chrome, server):
    """Stop Chrome and the app, and wait for both, so the next run can use the same ports. The
    app gets an interrupt first (as Ctrl-C), so that it exits normally and cleans up after
    itself (its exit hooks do not run on a plain terminate)."""
    chrome.terminate()
    if server.poll() is None:
        server.send_signal(signal.SIGINT)
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.terminate()
    for proc in (chrome, server):
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def chrome_side_folders():
    """Chrome's own folders in the system temp folder (`com.google.Chrome.XXXXXX`, which it
    makes whatever the profile folder and does not remove)."""
    return set(Path(tempfile.gettempdir()).glob("com.google.Chrome.*"))


def remove_chrome_side_folders(before):
    """Delete the folders Chrome made during this run (those not there `before`)."""
    for d in chrome_side_folders() - before:
        shutil.rmtree(d, ignore_errors=True)


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("app_dir", help="the folder with app.py, or with --site a Shinylive export")
    a.add_argument("out")
    a.add_argument("--port", type=int, default=8855)
    a.add_argument("--site", action="store_true", help="APP_DIR is a Shinylive export")
    args = a.parse_args()
    args.port = free_port(args.port)
    global DOC
    DOC = SITE_DOC if args.site else "document"
    app_dir = Path(args.app_dir).resolve()
    shiny = Path(sys.executable).parent / "shiny"
    side_before = chrome_side_folders()
    profile = tempfile.mkdtemp(prefix="smoke-chrome-")
    # the server's log goes to a file: a pipe nobody reads fills up and stalls the server
    log = open(Path(profile) / "server.log", "w")
    cmd = ([sys.executable, "-c", SITE_SERVER, str(args.port)]
           if args.site else [str(shiny), "run", "app.py", "--port", str(args.port)])
    server = subprocess.Popen(cmd, cwd=app_dir, stdout=log, stderr=log)
    cdp_port = args.port + 1000
    # software WebGL (SwiftShader), so the 3D surfaces can draw in headless Chrome
    chrome = subprocess.Popen([CHROME, "--headless=new", "--use-angle=swiftshader",
                               "--enable-unsafe-swiftshader",
                               f"--remote-debugging-port={cdp_port}", f"--user-data-dir={profile}",
                               "--window-size=1440,1000", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        url = f"http://127.0.0.1:{args.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=1)
                urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/list", timeout=1)
                break
            except Exception:
                if server.poll() is not None:
                    break
                time.sleep(0.3)
        if server.poll() is not None:      # the app failed to start: say why and stop
            log.flush()
            print("the app did not start:\n" + "\n".join(
                (Path(profile) / "server.log").read_text().splitlines()[-15:]))
            sys.exit(2)
        t0 = time.time()
        result = asyncio.run(drive(url, cdp_port))
        result["seconds"] = round(time.time() - t0, 1)
    finally:
        stop(chrome, server)
        log.close()
        # a Chrome profile is about 240 MB: never leave one behind
        shutil.rmtree(profile, ignore_errors=True)
        remove_chrome_side_folders(side_before)
    result["outputs"] = {k: hashlib.sha256(v.encode()).hexdigest()[:16]
                         for k, v in sorted(result["outputs"].items())}
    Path(args.out).write_text(json.dumps(result, indent=1))
    print(f"{len(result['outputs'])} outputs, {len(result['errors'])} errors, "
          f"missing tabs {result['missing_tabs']}, {result['seconds']} s")
    for e in result["errors"]:
        print("ERROR", e)
    sys.exit(1 if result["errors"] or result["missing_tabs"] else 0)


if __name__ == "__main__":
    main()
