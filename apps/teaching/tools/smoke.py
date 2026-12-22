"""Smoke test of the running app: visit every section, page and view in headless Chrome, run
SPEHS once, record each output's fingerprint (a hash of its image or its text) and any Shiny
output errors (a plot shown stretched is one), and download the SPEHS record's database (it must be a DuckDB file). Two apps
that should behave the same (say, before and after a refactor) give the same fingerprints,
because the app is seeded.

    ~/.venvs/ccpm-teach/bin/python apps/teaching/tools/smoke.py APP_DIR OUT.json [--port 8855]
    ~/.venvs/ccpm-teach/bin/python apps/teaching/tools/smoke.py --site SITE_DIR OUT.json
    … --page 'One run'  visits one page only
    … --shots DIR      also saves a picture of every page and view, for looking at the app

APP_DIR is the folder holding app.py, run with `shiny run`. With --site, SITE_DIR is a Shinylive
export (`make site`), served as static files; the app then runs in the browser (Pyodide) inside
an iframe. Images can differ between the two (the browser has its own library versions), so
compare fingerprints within one mode. Needs Google Chrome (headless, driven over the DevTools
protocol). Exit status 1 if any output shows an error, 2 if the app does not start.
"""
import argparse
import asyncio
import base64
import hashlib
import json
import re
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

# Whether an element is on screen (JavaScript, a function of the element). An output drawn
# with `display: contents` (ui.output_ui and ui.output_text in a filling layout: about a third
# of the app's outputs) has no box of its own, so its offsetParent is null even while its
# contents show; the answer is then its nearest ancestor's that has a box. Until 2026-12-07 the
# test was offsetParent alone, and those outputs were neither fingerprinted nor checked for
# errors (the audit of 1.0.4, D).
SHOWN = ("(e => { while (e && e.ownerDocument.defaultView.getComputedStyle(e).display"
         " === 'contents') e = e.parentElement; return !!e && e.offsetParent !== null; })")

# Scroll to the first output that is waiting to be redrawn, if the server is idle. Shiny redraws
# a text output that changed while its page was hidden once its container comes into the window,
# not when the page is shown again; at phone width the cards stack, so such an output can be far
# below the fold, and it waited there for good (the exploration of 2026-12-08: five "stalls" at
# phone width, none of which a user sees, since scrolling to the output redraws it).
SEE = """(() => {
  const D = DOC, shown = SHOWN;
  if (D.documentElement.classList.contains('shiny-busy')) return;
  const e = [...D.querySelectorAll('.recalculating')].find(shown);
  if (e) (e.offsetParent ? e : e.parentElement).scrollIntoView({block: 'center'});
})()"""

# Every output's fingerprint: images by their bytes, everything else by its text.
COLLECT = """(() => {
  const D = DOC, shown = SHOWN;
  const out = {};
  D.querySelectorAll('.shiny-bound-output').forEach(e => {
    if (!e.id || !shown(e)) return;
    const img = e.querySelector('img');
    out[e.id] = img ? 'img:' + img.src.length + ':' + img.src.slice(-200) : 'txt:' + e.innerText;
  });
  const errors = [...D.querySelectorAll('.shiny-output-error')]
    .filter(shown).map(e => (e.id || '?') + ': ' + e.innerText.slice(0, 200));
  // a plot shown at other proportions than it was drawn at is stretched
  D.querySelectorAll('.shiny-plot-output img').forEach(e => {
    if (!shown(e) || !e.naturalWidth || !e.width
        || getComputedStyle(e).objectFit === 'contain') return;
    const k = (e.width / e.height) / (e.naturalWidth / e.naturalHeight);
    if (k < 0.97 || k > 1.03) errors.push(e.closest('.shiny-plot-output').id + ': drawn at '
      + e.naturalWidth + 'x' + e.naturalHeight + ', shown at ' + e.width + 'x' + e.height);
  });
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

# The app's pages, each as the labels clicked to reach it (a section of the top bar, then one
# of its pages: app/common.py, PAGES), with the views (card tabs) within it. A label is clicked
# where it shows, so a label that recurs ("Export", "Rates") is the current page's.
PF = "Projection & forecast"
TABS = (
    ((PF, "Fertility"), []), ((PF, "Mortality"), []), ((PF, "Migration"), []),
    ((PF, "Results"), ["Population size", "Growth rate", "Sex ratio", "Dependency", "Rates",
                       "Age pyramid", "Population (3D)", "Age shares (3D)", "Sex ratio by age"]),
    ((PF, "Observation"), ["Lexis diagram", "Coverage", "Death rates", "Fertility rates",
                           "One person", "Rounds"]),
    ((PF, "Export"), []),
    (("SPEHS", "One run"), ["Overview", "Structure", "Partnerships", "HIV", "Lexis diagram",
                            "Rates", "One person", "Networks", "Rounds", "Export"]),
    (("SPEHS", "Scenarios"), ["By year", "Surfaces"]),
    (("SPEHS", "Mortality & migration inputs"), []),
    (("Guide", "Start here"), []), (("Guide", "Projection & forecast"), []),
    (("Guide", "Observation & HDSS"), []), (("Guide", "SPEHS"), []),
    (("Guide", "SPEHR & downloads"), []), (("Guide", "Data dictionaries"), []),
    (("About",), []),
)


# pages whose results need a Run first: (the button, the status line that starts "Done")
RUN_BUTTONS = {"One run": ("ps_run", "ps_status"), "Scenarios": ("sc_run", "sc_status")}


def name(path):
    """A page's name in a report: "SPEHS › One run"."""
    return " › ".join(path)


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

    async def js(self, expr, gesture=False):
        r = await self.call("Runtime.evaluate", expression=expr, returnByValue=True,
                            awaitPromise=True, userGesture=gesture)
        return r["result"].get("value")


async def idle(c, extra=1.0, timeout=120):
    """Waits until nothing is recalculating. Returns None, or on a timeout what was still busy
    (an intermittent stall of the test harness was seen twice on 3 December; this names it)."""
    t0 = time.time()
    await asyncio.sleep(0.5)
    while time.time() - t0 < timeout:
        busy = await c.js(f"{DOC}.documentElement.classList.contains('shiny-busy') || "
                          f"[...{DOC}.querySelectorAll('.recalculating')].some({SHOWN})")
        if not busy:
            await asyncio.sleep(extra)
            return None
        if time.time() - t0 > 3:
            await c.js(SEE.replace("DOC", DOC, 1).replace("SHOWN", SHOWN, 1))
        await asyncio.sleep(0.3)
    return await c.js(f"'busy=' + {DOC}.documentElement.classList.contains('shiny-busy') + "
                      f"'; recalculating: ' + [...{DOC}.querySelectorAll('.recalculating')]"
                      f".filter({SHOWN}).map(e => e.id).join(', ')")


def click(text, top=None):
    """JavaScript that clicks the visible tab link labelled `text`. Labels recur ("Export" is a
    page and a view; the Guide has a page named after each section), so `top` says where to
    look: True for a section (the top bar), False for a page or a view (anywhere else), None
    for the first visible link of that name."""
    where = {None: "", True: " && a.closest('.navbar')", False: " && !a.closest('.navbar')"}[top]
    return (f"(() => {{ const a = [...{DOC}.querySelectorAll('a.nav-link')]"
            f".find(a => a.textContent.trim() === {json.dumps(text)} && a.offsetParent !== null"
            f"{where});"
            " if (!a) return false; a.click(); return true; })()")


async def download(c, link, folder, timeout=180):
    """Clicks the download link `link` and waits for its file in `folder`. Returns the file,
    or a sentence saying what went wrong. (A browser build makes the file in Pyodide: until
    1.0.5 nothing here clicked one, and every DuckDB download from a browser was a 33-byte
    error message.)"""
    before = set(folder.iterdir())
    if not await c.js(f"(() => {{ const a = {DOC}.getElementById('{link}'); "
                      "if (!a || !a.href) return false; a.click(); return true; })()",
                      gesture=True):
        return f"no download link {link}"
    t0 = time.time()
    while time.time() - t0 < timeout:
        await asyncio.sleep(0.5)
        new = [f for f in set(folder.iterdir()) - before if f.suffix != ".crdownload"]
        if new:
            return new[0]
    return f"no file from {link} in {timeout} s"


async def type_seed(c, text):
    """Type `text` in One run's seed box as a person does (keys, then leaving the box), and
    return the note under it."""
    await c.js(f"(e => {{e.focus(); e.select()}})({DOC}.getElementById('ps_seed'))")
    await c.call("Input.insertText", text=text)
    before = await c.js(f"{DOC}.getElementById('ps_seed_number').innerText")
    await c.js(f"{DOC}.getElementById('ps_seed').blur()")
    await idle(c)
    return before, await c.js(f"{DOC}.getElementById('ps_seed_number').innerText")


async def shoot(c, folder, label):
    """A picture of the whole page, as far down as 3,000 px, in `folder` (numbered in order)."""
    height = await c.js(f"Math.min(3000, {DOC}.documentElement.scrollHeight)")
    r = await c.call("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                     clip=dict(x=0, y=0, width=1440, height=max(1000, height), scale=1))
    n = len(list(folder.glob("*.png")))
    name = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    (folder / f"{n:02d}-{name}.png").write_bytes(base64.b64decode(r["data"]))


async def drive(url, port, downloads, shots=None, only=None):
    # Downloads go to a folder of ours, not to the user's Downloads. The setting holds only
    # while the connection that made it is open, so it stays open for the whole visit.
    ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version"))
    async with websockets.connect(ver["webSocketDebuggerUrl"]) as ws:
        await CDP(ws).call("Browser.setDownloadBehavior", behavior="allow",
                           downloadPath=str(downloads))
        return await visit_all(url, port, downloads, shots, only)


async def visit_all(url, port, downloads, shots=None, only=None):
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
        result["title"] = await c.js("document.title")     # the browser tab's

        async def visit(label, top=False):
            t = time.time()
            if not await c.js(click(label, top)):
                result["missing_tabs"].append(label)
                print(f"  {label}: not found", flush=True)
                return False
            stuck = await idle(c)
            # what was busy is printed at once: a run that stalls and is then stopped never
            # reaches its report (2026-12-08: a run stalled at four pages, then hung)
            print(f"  {label}: {time.time() - t:.1f} s" + (f" STALLED: {stuck}" if stuck else ""),
                  flush=True)
            if stuck:
                result["errors"].append(f"[{label}] stalled for 120 s: {stuck}")
            got = await c.js(COLLECT.replace("DOC", DOC, 1).replace("SHOWN", SHOWN, 1))
            result["outputs"].update(got["out"])
            result["errors"] += [f"[{label}] {e}" for e in got["errors"]]
            return True

        for path, subs in TABS:
            if only and path[-1] != only:
                continue
            reached = True
            for level, label in enumerate(path):
                if not await visit(label, top=level == 0):
                    reached = False
                    break
            if not reached:
                continue
            page = path[-1]
            if page == "One run":      # a seed is any text, read when the box is left (seeds.py)
                typing, note = await type_seed(c, "My phrase, 2026")
                if typing or "This text is the number" not in note:
                    result["errors"].append(f"[One run] the seed's note: {typing!r}, {note!r}")
                if (await type_seed(c, "1"))[1]:
                    result["errors"].append("[One run] a seed that is a number has a note")
            if page in RUN_BUTTONS:
                button, status = RUN_BUTTONS[page]
                await c.js(f"{DOC}.getElementById('{button}').click()")
                for _ in range(1200):
                    txt = await c.js(f"({DOC}.getElementById('{status}')||{{}}).innerText||''")
                    if txt.startswith("Done"):
                        break
                    await asyncio.sleep(0.5)
                await idle(c, extra=2)
            if shots and not subs:
                await shoot(c, shots, name(path))
            for sub in subs:
                if await visit(sub) and shots:
                    await shoot(c, shots, name((*path, sub)))
            if page == "One run":   # on its Export: the record's database, as offered (DuckDB)
                t = time.time()
                f = await download(c, "ps_dl", downloads)
                ok = isinstance(f, Path) and f.stat().st_size > 100_000 \
                    and f.read_bytes()[8:12] == b"DUCK"
                result["download"] = f"{f.name}, {f.stat().st_size:,} bytes" \
                    if isinstance(f, Path) else f
                print(f"  download: {result['download']}: {time.time() - t:.1f} s", flush=True)
                if not ok:
                    said = f.read_bytes()[:80] if isinstance(f, Path) else b""
                    result["errors"].append(f"[SPEHS › One run › Export] the database download is not "
                                            f"a DuckDB file: {result['download']} {said!r}")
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
    a.add_argument("--texts", help="also write every text output's text to this file")
    a.add_argument("--shots", type=Path, help="also save a picture of every page and view here")
    a.add_argument("--page", help="visit this page only, for example 'One run'")
    args = a.parse_args()
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    args.port = free_port(args.port)
    global DOC
    DOC = SITE_DOC if args.site else "document"
    app_dir = Path(args.app_dir).resolve()
    shiny = Path(sys.executable).parent / "shiny"
    side_before = chrome_side_folders()
    profile = tempfile.mkdtemp(prefix="smoke-chrome-")
    downloads = Path(profile) / "smoke-downloads"
    downloads.mkdir()
    # the profile's own download folder too, so that no file can reach the user's Downloads
    (Path(profile) / "Default").mkdir()
    (Path(profile) / "Default" / "Preferences").write_text(json.dumps(
        {"download": {"default_directory": str(downloads), "prompt_for_download": False}}))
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
        result = asyncio.run(drive(url, cdp_port, downloads, args.shots, args.page))
        result["seconds"] = round(time.time() - t0, 1)
    finally:
        stop(chrome, server)
        log.close()
        # a Chrome profile is about 240 MB: never leave one behind
        shutil.rmtree(profile, ignore_errors=True)
        remove_chrome_side_folders(side_before)
    if args.texts:
        Path(args.texts).write_text("".join(
            f"## {k}\n{v[4:]}\n\n" for k, v in sorted(result["outputs"].items())
            if v.startswith("txt:")))
    result["outputs"] = {k: hashlib.sha256(v.encode()).hexdigest()[:16]
                         for k, v in sorted(result["outputs"].items())}
    Path(args.out).write_text(json.dumps(result, indent=1))
    print(f"{len(result['outputs'])} outputs, {len(result['errors'])} errors, "
          f"missing tabs {result['missing_tabs']}, {result['seconds']} s; "
          f"the tab's title: {result['title']!r}; download: {result.get('download')}")
    for e in result["errors"]:
        print("ERROR", e)
    sys.exit(1 if result["errors"] or result["missing_tabs"] else 0)


if __name__ == "__main__":
    main()
