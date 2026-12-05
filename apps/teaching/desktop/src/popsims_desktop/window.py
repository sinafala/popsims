"""The native window around the app's page (pywebview), and its smoke test.

pywebview uses the system's web view: WebKit on macOS, Edge WebView2 on Windows. Three settings
matter for the app:

- downloads are allowed (pywebview refuses them by default): the app's tables, databases and
  schedules are downloads, saved through the system's save dialog;
- Shiny's download links open a new window (`target="_blank"`), which pywebview would hand to the
  default browser; the window removes that attribute, so the file is saved from the window;
- a link to another site (a reference in About) would replace the app in the window, which has
  no back button; such links get `target="_blank"`, which pywebview opens in the browser.

`smoke` drives the real window: it waits until Shiny is connected and idle, opens every tab of
the navigation bar in turn, and reports for each the outputs shown and any error (SMOKE_JS)."""

import json
import logging
import time

log = logging.getLogger("popsims")

TITLE = "popsims: population simulations for teaching"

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
    var links = Array.from(document.querySelectorAll(
      '.navbar a.nav-link[data-value][data-bs-toggle="tab"]'));
    for (var i = 0; i < links.length; i++) {
      var a = links[i], value = a.getAttribute('data-value'), start = performance.now();
      a.click();
      await sleep(300);
      var ok = await idle(300000);
      var pane = document.querySelector('.tab-pane[data-value="' + value + '"]');
      var errors = pane ? Array.from(pane.querySelectorAll('.shiny-output-error'))
        .map(function (e) { return ((e.id || '?') + ': ' + e.textContent.trim()).slice(0, 300); })
        .filter(function (s) { return !/: $/.test(s); }) : ['no pane'];
      report.tabs.push({value: value, active: !!(pane && pane.classList.contains('active')),
        idle: ok, ms: performance.now() - start,
        outputs: pane ? pane.querySelectorAll('.shiny-bound-output').length : 0,
        guide: pane ? !!pane.querySelector('[id^="g_"][id$="_start"]') : false,
        errors: errors});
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

TABS = 8                       # Fertility … Scenarios, About
GUIDES = 7                     # every tab but About


def _on_loaded(window):
    window.run_js(WINDOW_JS)


def run(url, *, on_start=None, title=TITLE):
    """Show `url` in a native window until the user closes it (blocks; from the main thread, as
    macOS requires). `on_start(window)` runs in a thread of its own once the window exists.
    Raises ImportError or pywebview's error when no window can be made (on Windows, no WebView2
    runtime); the launcher then opens the browser."""
    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window(title, url, width=1440, height=920, min_size=(400, 600),
                                   text_select=True, confirm_close=False)
    window.events.loaded += _on_loaded
    webview.start(on_start, window if on_start is not None else None, private_mode=True)


def smoke(window, *, timeout, report):
    """The smoke test, in pywebview's start thread; closes the window."""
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
        report["error"] = f"the tabs were not all shown in {timeout:.0f} s"
    except Exception as exc:
        log.exception("the window's smoke test failed")
        report["error"] = repr(exc)
    finally:
        window.destroy()


def smoke_passed(report):
    """Every tab shown, idle and without an error, and every working tab with its guide."""
    tabs = report.get("tabs") or []
    return (not report.get("error") and not report.get("exception")
            and bool(report.get("connected")) and len(tabs) == TABS
            and all(t["active"] and t["idle"] and not t["errors"] for t in tabs)
            and sum(t["guide"] for t in tabs) == GUIDES and not report.get("notifications"))
