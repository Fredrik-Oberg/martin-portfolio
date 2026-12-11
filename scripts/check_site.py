"""Offline desktop/mobile browser smoke test under a GitHub Pages-like URL prefix."""
from __future__ import annotations

import argparse
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

from playwright.sync_api import sync_playwright
from clean_site import PROVIDER


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def check(root):
    root = Path(root).resolve()
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(root.parent)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/{quote(root.name)}/"
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for file in sorted(root.rglob("*.html")):
                relative = file.relative_to(root).as_posix()
                for width, height in ((1440, 900), (390, 844)):
                    context = browser.new_context(viewport={"width": width, "height": height},
                                                  device_scale_factor=1, locale="sv-SE")
                    page = context.new_page()
                    label = f"{relative} at {width}px"
                    attempted = set()
                    failed_local = set()
                    script_errors = []
                    def route(request_route):
                        request = request_route.request
                        u = urlsplit(request.url)
                        if u.scheme in ("http", "https") and u.hostname != "127.0.0.1":
                            attempted.add(request.url)
                            request_route.abort()
                        else:
                            request_route.continue_()
                    def response(res):
                        u = urlsplit(res.url)
                        if u.hostname == "127.0.0.1" and res.status >= 400 and not u.path.endswith("/favicon.ico"):
                            failed_local.add(res.url)
                    page.route("**/*", route)
                    page.on("response", response)
                    page.on("pageerror", lambda error: script_errors.append(str(error)))
                    try:
                        res = page.goto(base + quote(relative, safe="/"), wait_until="domcontentloaded", timeout=60000)
                        if not res or not res.ok:
                            raise RuntimeError("Page did not load")
                        page.evaluate("""async () => {
                          await Promise.race([document.fonts.ready, new Promise(r=>setTimeout(r,4000))]);
                        }""")
                        stats = page.evaluate("""() => ({
                          text: document.body.innerText.trim().length,
                          overflow: Math.max(0, document.documentElement.scrollWidth - innerWidth),
                          missing: [...document.images].filter(i => i.getClientRects().length && i.complete && !i.naturalWidth).map(i=>i.alt)
                        })""")
                        if not stats["text"]:
                            errors.append(label + ": no visible page text")
                        if stats["overflow"]:
                            print(f"WARNING: {label}: horizontal overflow {stats['overflow']}px", flush=True)
                        if stats["missing"]:
                            print(f"WARNING: {label}: missing images {stats['missing']}", flush=True)
                        button = page.locator(".hamburger-open-button:visible").first
                        if button.count():
                            button.click(timeout=5000)
                            if not page.locator(".portfolio-menu-panel:visible a").count():
                                errors.append(label + ": hamburger menu did not open")
                            page.keyboard.press("Escape")
                        page.wait_for_timeout(250)
                        for url in attempted:
                            if PROVIDER.search(url):
                                errors.append(label + ": attempted source-builder request " + url)
                            elif urlsplit(url).hostname != "player.vimeo.com":
                                errors.append(label + ": unexpected external request " + url)
                        errors.extend(label + ": failed local resource " + u for u in failed_local)
                        errors.extend(label + ": JavaScript error " + e for e in script_errors)
                        print("Checked", label, flush=True)
                    except Exception as exc:
                        errors.append(label + ": " + str(exc))
                    finally:
                        context.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    if errors:
        raise RuntimeError("Browser smoke check failed:\n" + "\n".join(errors))
    print("Desktop/mobile smoke checks passed. External Vimeo playback was intentionally blocked during the offline check.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    check(parser.parse_args().site)
