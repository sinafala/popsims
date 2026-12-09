"""The native window around the app's page (pywebview), and its smoke test.

pywebview uses the system's web view: WebKit on macOS, Edge WebView2 on Windows. Three settings
matter for the app:

- downloads are allowed (pywebview refuses them by default): the app's tables, databases and
  schedules are downloads, saved through the system's save dialog;
- Shiny's download links open a new window (`target="_blank"`), which pywebview would hand to the
  default browser; the window removes that attribute, so the file is saved from the window;
- a link to another site (a reference in About or the Guide) would replace the app in the window, which has
  no back button; such links get `target="_blank"`, which pywebview opens in the browser.

The window opens at once on a splash page (`splash`), while the launcher imports and serves the
app behind it; the app's page then replaces the splash (`window.load_url`). If the app cannot be
started, the splash gives way to a page that says so and names the log (`failed`).

`smoke` drives the real window: it waits until Shiny is connected and idle, opens every page of
every section of the navigation bar in turn, and reports for each the outputs shown and any
error (SMOKE_JS)."""

import html
import json
import logging
import time

log = logging.getLogger("popsims")

TITLE = "popsims (Population Simulators)"

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>popsims</title>
<style>
  html, body {height: 100%; margin: 0;}
  body {display: flex; align-items: center; justify-content: center; background: #fff;
        color: #111827; font-family: -apple-system, "Segoe UI", system-ui, sans-serif;
        -webkit-user-select: none; user-select: none; cursor: default;}
  main {text-align: center; width: min(34rem, 84vw);}
  h1 {font-size: 2rem; font-weight: 600; margin: 0 0 .5rem;}
  p {margin: 0; color: #4b5563; line-height: 1.45;}
  .bar {height: 4px; margin: 1.7rem auto 1rem; width: 60%; border-radius: 2px;
        background: #e5e7eb; overflow: hidden;}
  .bar i {display: block; height: 100%; width: 35%; border-radius: 2px; background: #2563eb;
          animation: slide 1.4s ease-in-out infinite;}
  @keyframes slide {from {transform: translateX(-100%);} to {transform: translateX(290%);}}
  @media (prefers-reduced-motion: reduce) {.bar i {animation: none; width: 100%; opacity: .5;}}
  .small {font-size: .8rem; margin-top: 2rem; color: #6b7280;}
  .error {text-align: left; margin-top: 1.2rem; padding: .7rem .9rem; border-radius: 6px;
          background: #fef2f2; color: #7f1d1d; font-size: .85rem; overflow-wrap: anywhere;
          -webkit-user-select: text; user-select: text;}
</style></head>
<body><main>
BODY
</main></body></html>"""

_SPLASH = """<h1>popsims (Population Simulators)</h1>
  <p>Projection, stochastic forecast and the SPEHS microsimulation</p>
  <div class="bar" role="progressbar" aria-label="Starting"><i></i></div>
  <p id="status">Starting…</p>
  <p class="small">popsims VERSION</p>
  <script>
    setTimeout(function () {
      document.getElementById('status').textContent =
        'Still starting: this is taking longer than usual.';
    }, 15000);
  </script>"""

def splash(version):
    """The page the window shows while the app is being started."""
    return _PAGE.replace("BODY", _SPLASH.replace("VERSION", html.escape(version)))


def failed(window, error, log_path, version):
    """Replace the splash with what stopped the start, and where the log is."""
    body = f"""<h1>popsims could not start</h1>
  <p>The error is below, and in the program's log. Close this window; if it happens again,
     send the log to whoever gave you the program.</p>
  <p class="error">{html.escape(str(error) or repr(error))}</p>
  <p class="error">Log: {html.escape(str(log_path))}</p>
  <p class="small">popsims {html.escape(version)}</p>"""
    window.load_html(_PAGE.replace("BODY", body))


WINDOW_JS = """
(function () {
  if (window.__popsimsWindow) { return; }
  window.__popsimsWindow = true;
  var fix = function () {
    document.querySelectorAll('a.shiny-download-link[target="_blank"]').forEach(function (a) {
      a.removeAttribute('target');
    });
    document.querySelectorAll('a[href]:not(.shiny-download-link):not([target="_blank"])')
      .forEach(function (a) {
        if (a.protocol.indexOf('http') === 0 && a.origin !== window.location.origin) {
          a.setAttribute('target', '_blank');
          a.setAttribute('rel', 'noopener');
        }
      });
  };
  fix();
  new MutationObserver(fix).observe(document.documentElement,
    {subtree: true, childList: true, attributes: true, attributeFilter: ['target', 'href']});
})();
"""

SMOKE_JS = """
(async function () {
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var t0 = performance.now();
  var until = async function (cond, ms) {
    var end = performance.now() + ms;
    while (performance.now() < end) { if (cond()) { return true; } await sleep(100); }
    return false;
  };
  var idle = async function (ms) {
    var since = performance.now(), end = since + ms;
    while (performance.now() < end) {
      var busy = document.documentElement.classList.contains('shiny-busy') ||
        Array.from(document.querySelectorAll('.recalculating')).some(function (e) {
          return e.offsetParent !== null; });
      if (busy) { since = performance.now(); }
      else if (performance.now() - since >= 1000) { return true; }
      await sleep(200);
    }
    return false;
  };
  var report = {tabs: []};
  try {
    report.connected = await until(function () {
      return window.Shiny && Shiny.shinyapp && Shiny.shinyapp.isConnected(); }, 120000);
    report.connected_ms = performance.now() - t0;
    report.first_idle = await idle(300000);
    // show a tab link's pane (its href names it: labels such as "Export" recur)
    var show = async function (a) {
      var start = performance.now();
      a.click();
      await sleep(300);
      var ok = await idle(300000);
      return {pane: document.querySelector(a.getAttribute('href')), idle: ok,
              ms: performance.now() - start};
    };
    var record = function (name, s) {
      var pane = s.pane;
      var errors = pane ? Array.from(pane.querySelectorAll('.shiny-output-error'))
        .map(function (e) { return ((e.id || '?') + ': ' + e.textContent.trim()).slice(0, 300); })
        .filter(function (s) { return !/: $/.test(s); }) : ['no pane'];
      report.tabs.push({value: name, active: !!(pane && pane.classList.contains('active')),
        idle: s.idle, ms: s.ms,
        outputs: pane ? pane.querySelectorAll('.shiny-bound-output').length : 0,
        guide: pane ? !!pane.querySelector('[id^="g_"][id$="_start"]') : false,
        errors: errors});
    };
    // every section of the top bar, and every page of a section (its row of pills,
    // common.section_pages); a section without pages (About) is a page itself
    var sections = Array.from(document.querySelectorAll(
      '.navbar a.nav-link[data-value][data-bs-toggle="tab"]'));
    for (var i = 0; i < sections.length; i++) {
      var name = sections[i].getAttribute('data-value'), top = await show(sections[i]);
      var pages = top.pane ? Array.from(top.pane.querySelectorAll(
        '.section-pages > .nav-pills a.nav-link[data-value]')) : [];
      if (!pages.length) { record(name, top); continue; }
      for (var j = 0; j < pages.length; j++) {
        record(name + ' > ' + pages[j].getAttribute('data-value'), await show(pages[j]));
      }
    }
    report.notifications = Array.from(document.querySelectorAll('.shiny-notification-error'))
      .map(function (n) { return n.textContent.trim().slice(0, 300); });
  } catch (e) {
    report.exception = String(e && e.stack || e);
  }
  report.total_ms = performance.now() - t0;
  window.__popsimsSmoke = JSON.stringify(report);
})();
"""

TABS = 17                      # the pages: Projection & forecast's six, SPEHS's three, the
#                                Guide's six, Save & load, About (SPEHS › Mortality & migration
#                                inputs made 17 on the branch, 2026-12-09)
GUIDES = 8                     # the pages with a guided example: all of the simulators' but Export


def _on_loaded(window):
    window.run_js(WINDOW_JS)


def run(page, on_start, *, on_closed=None, title=TITLE):
    """Show the HTML `page` (the splash) in a native window until the user closes it (blocks;
    from the main thread, as macOS requires). `on_start(window)` runs in a thread of its own
    once the window exists: it starts the app and loads its address into the window.
    `on_closed()` runs when the window has been closed. Raises ImportError or pywebview's
    error when no window can be made (on Windows, no WebView2 runtime); the launcher then
    opens the browser."""
    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window(title, html=page, width=1440, height=920,
                                   min_size=(400, 600), text_select=True, confirm_close=False)
    window.events.loaded += _on_loaded
    if on_closed is not None:
        window.events.closed += on_closed
    webview.start(on_start, window, private_mode=True)


def smoke(window, *, timeout, report):
    """The smoke test, in pywebview's start thread, after the app's address has been loaded
    (`load_url` clears `loaded`, so this waits for the app's page, not the splash); closes
    the window."""
    t0 = time.time()
    try:
        if not window.events.loaded.wait(timeout):
            report["error"] = f"the page did not load in {timeout:.0f} s"
            return
        report["loaded_s"] = round(time.time() - t0, 2)
        window.run_js(SMOKE_JS)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            raw = window.evaluate_js("window.__popsimsSmoke || ''")
            if raw:
                report.update(json.loads(raw))
                return
            time.sleep(0.5)
        report["error"] = f"the pages were not all shown in {timeout:.0f} s"
    except Exception as exc:
        log.exception("the window's smoke test failed")
        report["error"] = repr(exc)
    finally:
        window.destroy()


def smoke_passed(report):
    """Every page shown, idle and without an error, and every working page with its guide."""
    tabs = report.get("tabs") or []
    return (not report.get("error") and not report.get("exception")
            and bool(report.get("connected")) and len(tabs) == TABS
            and all(t["active"] and t["idle"] and not t["errors"] for t in tabs)
            and sum(t["guide"] for t in tabs) == GUIDES and not report.get("notifications"))
