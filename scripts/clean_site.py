"""Convert captured portfolio HTML into a self-hosted static site.

Source URLs are used only during this build, never by the deployed browser.
Preserve captured layout CSS, images, fonts and text; remove builder branding,
tracking, origin metadata and runtime scripts. Localize captured media.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import posixpath
import re
import shutil
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from bs4 import BeautifulSoup, Comment

PROVIDER = re.compile(
    r"(?i)(?:[a-z0-9-]+\.)*(?:wixstatic\.com|wixsite\.com|wixharmony\.com|"
    r"parastorage\.com|wix\.com|wixapis\.com|wixapps\.net|wixstudio\.com|wixmp\.com)"
    r"(?![a-z0-9.-])"
)
CDN_SUFFIXES = ("wixstatic.com", "parastorage.com")
DATA = re.compile(r"data:([\w.+-]+/[\w.+-]+)(?:;[\w.+-]+=[^;,\s\"'<>)]*)*;base64,([A-Za-z0-9+/=]+)", re.I)
CSS_URL = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*))\s*\)""", re.I)
VIMEO = re.compile(r"https://player\.vimeo\.com/video/\d+(?:\?h=[a-zA-Z0-9]+)?")
EXTENSIONS = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/avif": ".avif",
    "image/webp": ".webp", "image/gif": ".gif", "image/svg+xml": ".svg",
    "image/x-icon": ".ico", "image/vnd.microsoft.icon": ".ico",
    "font/woff": ".woff", "font/woff2": ".woff2", "font/ttf": ".ttf",
    "font/otf": ".otf", "application/font-woff": ".woff",
    "application/x-font-woff": ".woff", "application/font-woff2": ".woff2",
    "application/x-font-ttf": ".ttf", "video/mp4": ".mp4",
    "video/webm": ".webm", "audio/mpeg": ".mp3", "audio/mp4": ".m4a",
    "audio/ogg": ".ogg", "audio/wav": ".wav", "application/pdf": ".pdf",
}
MAX_ASSET = 90 * 1024 * 1024
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self' data:; media-src 'self' data:; "
       "frame-src 'self' data: https://player.vimeo.com; connect-src 'self'; "
       "object-src 'none'; form-action 'none'; base-uri 'none'")
EXTRA_CSS = """
/* Standalone navigation and native media controls. */
.portfolio-native-media{opacity:1!important;visibility:visible!important;z-index:2}
.portfolio-menu-panel{position:fixed;right:0;z-index:1000000;min-width: min(260px,100vw);
 max-width:100vw;box-sizing:border-box;padding:20px 24px;background:rgb(var(--site-color-1,249,250,246));
 color:rgb(var(--site-color-4,26,26,26));box-shadow:0 6px 20px #0002}
.portfolio-menu-panel[hidden]{display:none!important}
.portfolio-menu-panel a{display:block;padding:12px 0;color:inherit;text-decoration:none}
.portfolio-menu-panel a[aria-current="page"]{text-decoration:underline}
.portfolio-menu-panel a:focus-visible,.hamburger-open-button:focus-visible{outline:2px solid currentColor}
"""
EXTRA_JS = """
document.addEventListener('DOMContentLoaded', () => {
  for (const button of document.querySelectorAll('.hamburger-open-button')) {
    const menu = button.closest('.menu') || button.closest('header') || document;
    const links = [...menu.querySelectorAll('a[data-part="menu-item-link"]')];
    if (!links.length) continue;
    const panel = document.createElement('nav');
    panel.className = 'portfolio-menu-panel';
    panel.setAttribute('aria-label', 'Meny');
    panel.id = 'portfolio-menu-' + (document.querySelectorAll('.portfolio-menu-panel').length + 1);
    panel.hidden = true;
    for (const link of links) {
      const copy = document.createElement('a');
      copy.href = link.href;
      copy.textContent = link.textContent.trim();
      const style = getComputedStyle(link.querySelector('.item-label') || link);
      copy.style.font = style.font;
      copy.style.color = style.color;
      if (link.hasAttribute('aria-current')) copy.setAttribute('aria-current', link.getAttribute('aria-current'));
      panel.append(copy);
    }
    document.body.append(panel);
    button.removeAttribute('aria-haspopup');
    button.setAttribute('aria-controls', panel.id);
    button.setAttribute('aria-expanded', 'false');
    function close(focus = false) {
      panel.hidden = true;
      button.setAttribute('aria-expanded', 'false');
      if (focus) button.focus();
    }
    button.addEventListener('click', () => {
      if (!panel.hidden) return close();
      panel.style.top = Math.max(0, Math.round((button.closest('header') || button).getBoundingClientRect().bottom)) + 'px';
      panel.hidden = false;
      button.setAttribute('aria-expanded', 'true');
      panel.querySelector('a').focus();
    });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !panel.hidden) close(true); });
    document.addEventListener('click', e => {
      if (!panel.hidden && !panel.contains(e.target) && !button.contains(e.target)) close();
    });
    window.addEventListener('resize', () => close());
    panel.addEventListener('click', e => { if (e.target.closest('a')) close(); });
  }
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
    document.querySelectorAll('video[autoplay]').forEach(v => { v.autoplay = false; v.pause(); });
  }
  const skip = document.getElementById('SKIP_TO_CONTENT_BTN');
  if (skip) skip.addEventListener('click', () => {
    const main = document.querySelector('main');
    if (main) { main.setAttribute('tabindex', '-1'); main.focus(); }
  });
});
"""


def rename(value: str) -> str:
    """Rename structural identifiers only; never run on text or binary data."""
    value = re.sub(r"(?i)wix", lambda m: "SITE" if m[0].isupper() else
                   ("Site" if m[0][0].isupper() else "site"), value)
    return value.replace("wow-image", "portfolio-image").replace("wow-video", "portfolio-video")


def relative(asset: Path, page: Path) -> str:
    return posixpath.relpath(asset.as_posix(), page.parent.as_posix())


def cdn(url: str) -> bool:
    u = urlsplit(url)
    h = u.hostname or ""
    return u.scheme == "https" and not u.username and not u.password and any(
        h == domain or h.endswith("." + domain) for domain in CDN_SUFFIXES
    )


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not cdn(newurl):
            raise RuntimeError("Asset redirected outside the allowed media hosts")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Assets:
    def __init__(self, root: Path, allow_download=False):
        self.root = root
        self.allow_download = allow_download
        self.downloaded = {}
        self.opener = build_opener(SafeRedirect())

    def save(self, payload, mime, url=""):
        ext = EXTENSIONS.get(mime.lower())
        if not ext and mime == "application/octet-stream":
            ext = Path(urlsplit(url).path).suffix.lower()
            if payload.startswith(b"wOF2"): ext = ".woff2"
            elif payload.startswith(b"wOFF"): ext = ".woff"
            if ext not in EXTENSIONS.values(): ext = None
        if not ext:
            raise RuntimeError(f"Unsupported asset type: {mime}")
        if len(payload) > MAX_ASSET or not payload:
            raise RuntimeError("Empty asset or asset exceeds 90 MiB; provide an optimized local original")
        path = Path("assets/media") / (hashlib.sha256(payload).hexdigest() + ext)
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            dest.write_bytes(payload)
        return path

    def remote(self, url, page):
        if url.startswith("//"):
            url = "https:" + url
        if not self.allow_download or not cdn(url):
            raise RuntimeError(f"Unresolved source asset: {url}")
        if url not in self.downloaded:
            print("Localizing media:", url, flush=True)
            with self.opener.open(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=90) as response:
                payload = response.read(MAX_ASSET + 1)
                mime = response.headers.get_content_type()
            self.downloaded[url] = self.save(payload, mime, url)
        return relative(self.downloaded[url], page)

    def convert(self, value, page):
        match = DATA.fullmatch(value)
        if match and match[1].lower() in EXTENSIONS:
            return relative(self.save(base64.b64decode(match[2], validate=True), match[1]), page)
        if PROVIDER.search(value) and not value.startswith("data:"):
            return self.remote(value, page)
        return value

    def srcset(self, value, page):
        # Base64 does not contain commas other than the data URI separator.
        value = DATA.sub(lambda m: self.convert(m[0], page), value)
        if PROVIDER.search(value):
            if "data:" in value:
                raise RuntimeError("Mixed remote and unsupported embedded srcset")
            parts = []
            for item in value.split(","):
                fields = item.strip().split()
                if fields:
                    fields[0] = self.convert(fields[0], page)
                    parts.append(" ".join(fields))
            return ", ".join(parts)
        return value

    def css(self, css, page):
        css = re.sub(r"/\*.*?\*/", lambda m: "" if PROVIDER.search(m[0]) else m[0], css, flags=re.S)
        # Banner spacing is not part of the author's design.
        css = re.sub(r"(--(?:wix-ads-height|wix-ads-top-height|sticky-offset)\s*:\s*)[^;}]+",
                     r"\g<1>0px", css, flags=re.I)
        parts, last = [], 0
        for match in CSS_URL.finditer(css):
            chunk = css[last:match.start()]
            if PROVIDER.search(chunk):
                raise RuntimeError("Unresolved source URL in stylesheet (outside url())")
            parts.append(rename(chunk))
            value = next(v for v in match.groups() if v is not None).strip()
            new = self.convert(value, page)
            if new.startswith("#"): new = rename(new)
            parts.append('url("' + new + '")' if new != value else match[0])
            last = match.end()
        tail = css[last:]
        if PROVIDER.search(tail):
            raise RuntimeError("Unresolved source URL in stylesheet")
        parts.append(rename(tail))
        return "".join(parts)


def parse_info(tag, attr):
    try:
        return json.loads(tag.get(attr, "{}"))
    except (ValueError, TypeError):
        return {}


def clean_html(raw, page, assets):
    soup = BeautifulSoup(raw, "html.parser")
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        if PROVIDER.search(str(comment)) or "SingleFile" in str(comment):
            comment.extract()
    for tag in soup.select("#WIX_ADS, .WIX_ADS"):
        if tag.parent is not None: tag.decompose()
    for tag in list(soup.find_all(["base", "script"])):
        tag.decompose()
    for tag in list(soup.find_all("meta")):
        name = str(tag.get("name", "")).lower()
        equiv = str(tag.get("http-equiv", "")).lower()
        if name == "generator" or equiv in ("refresh", "content-security-policy") or PROVIDER.search(str(tag.get("content", ""))):
            tag.decompose()
    for tag in list(soup.find_all("link")):
        if PROVIDER.search(str(tag.get("href", ""))) and (
            "canonical" in tag.get("rel", []) or any(x in tag.get("rel", []) for x in ("preconnect", "dns-prefetch"))
        ):
            tag.decompose()
    for tag in list(soup.find_all("style")):
        origin = str(tag.get("data-href", "")) + str(tag.get("data-url", ""))
        if "FreemiumBanner" in origin:
            tag.decompose()

    # SingleFile saves uploaded videos as posters plus a tiny remote download
    # link. Restore native playback, using a local copy of that actual MP4.
    for wrapper in soup.select("[data-video-info]"):
        video = wrapper.find("video")
        if video is None: continue
        info = parse_info(wrapper, "data-video-info")
        link = next((a for a in wrapper.find_all("a", href=True)
                     if cdn(a["href"]) and urlsplit(a["href"]).path.lower().endswith(".mp4")), None)
        if not video.get("src") and not video.find("source", src=True) and link:
            video["src"] = assets.remote(link["href"], page)
        if video.get("src") or video.find("source", src=True):
            video["class"] = list(video.get("class", [])) + ["portfolio-native-media"]
            video["controls"] = ""
            video["playsinline"] = ""
            video["preload"] = "metadata"
            if info.get("autoplay"):
                video["autoplay"] = ""
                video["muted"] = ""
            if link: link.decompose()
        elif link:
            raise RuntimeError("Video has a source link but could not be restored")

    # Preserve the original Vimeo players (an intentional external embed,
    # unrelated to the site builder), including unlisted-video hashes.
    for frame in soup.find_all("iframe"):
        source = html.unescape(str(frame.get("srcdoc", ""))) + " " + str(frame.get("src", ""))
        urls = VIMEO.findall(source)
        if urls:
            frame["src"] = next((u for u in urls if "?h=" in u), urls[0])
            frame.attrs.pop("srcdoc", None)
            frame.attrs.pop("sandbox", None)
            frame["allow"] = "autoplay; fullscreen; picture-in-picture"
            frame["allowfullscreen"] = ""
            frame["loading"] = "lazy"
            frame["title"] = "Video"
            frame["referrerpolicy"] = "strict-origin-when-cross-origin"

    # Recover uncaptured image sources from the original metadata only when
    # the snapshot did not include an actual image.
    for wrapper in soup.select("[data-image-info]"):
        img = wrapper.find("img")
        if img is not None and not img.get("src"):
            url = parse_info(wrapper, "data-image-info").get("imageData", {}).get("url")
            if isinstance(url, str) and cdn(url):
                img["src"] = assets.remote(url, page)

    for tag in soup.find_all(True):
        if tag.name == "style":
            css = tag.string if tag.string is not None else tag.get_text()
            tag.string = assets.css(str(css), page)
        for key in list(tag.attrs):
            value = tag[key]
            if key.lower().startswith("on") or key in ("data-href", "data-url", "data-video-info", "data-image-info"):
                del tag[key]
                continue
            if key.startswith("data-") and PROVIDER.search(str(value)):
                # Builder metadata is not needed by native HTML/CSS.
                del tag[key]
                continue
            if key == "style":
                value = assets.css(str(value), page)
            elif key == "srcset":
                value = assets.srcset(str(value), page)
            elif key in ("src", "poster", "background", "data", "href", "xlink:href") and isinstance(value, str):
                if value.startswith("javascript:"):
                    del tag[key]
                    continue
                if key == "href" and value.startswith("#"):
                    value = rename(value)
                elif PROVIDER.search(value) and tag.name in ("a", "area"):
                    # Existing internal links were rewritten by the capture script.
                    # Refuse unknown routes rather than silently sending visitors back.
                    if cdn(value) and Path(urlsplit(value).path).suffix.lower() in EXTENSIONS.values():
                        value = assets.remote(value, page)
                    else:
                        raise RuntimeError(f"Unmapped source link: {value}")
                else:
                    value = assets.convert(value, page)
            elif key in ("class", "id", "for", "aria-controls", "aria-labelledby", "aria-describedby", "name") or key.startswith("data-"):
                value = [rename(str(v)) for v in value] if isinstance(value, list) else rename(str(value))
            new_key = rename(key)
            if new_key != key: del tag[key]
            tag[new_key] = value
        tag.name = rename(tag.name)

    for tag in soup.select("[data-interact-enter], interact-element [id], [data-interact-key] [id]"):
        tag["data-interact-enter"] = "done"
    if soup.body:
        soup.body["data-js-loaded"] = "true"
    for old in soup.select("#portfolio-standalone-style"):
        old.decompose()
    style = soup.new_tag("style", id="portfolio-standalone-style")
    style.string = EXTRA_CSS
    # SingleFile snapshots may omit an explicit head element.
    head = soup.head
    if head is None:
        head = soup.new_tag("head")
        if soup.html:
            for child in list(soup.html.children):
                if getattr(child, "name", None) in ("meta", "title", "style", "link"):
                    head.append(child.extract())
            soup.html.insert(0, head)
        else:
            soup.insert(0, head)
    csp = soup.new_tag("meta", attrs={"http-equiv": "Content-Security-Policy", "content": CSP})
    head.insert(0, csp)
    head.append(style)
    script = soup.new_tag("script", src=relative(Path("assets/portfolio.js"), page), defer="")
    head.append(script)
    result = str(soup)
    if PROVIDER.search(result):
        raise RuntimeError("Source-provider URL or domain remains in cleaned HTML")
    return result


def verify_links(root):
    errors = []
    for path in sorted(root.rglob("*.html")):
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        for tag in soup.find_all(True):
            for attr in ("href", "src", "poster"):
                value = tag.get(attr)
                if not isinstance(value, str) or not value or value.startswith(("data:", "#")):
                    continue
                url = urlsplit(value)
                if url.scheme or url.netloc:
                    continue
                if not url.path: continue
                dest = (path.parent / unquote(url.path)).resolve()
                if not dest.is_relative_to(root.resolve()) or not dest.exists():
                    errors.append(f"{path.relative_to(root)}: {attr}={value}")
    if errors:
        raise RuntimeError("Broken local links or assets:\n" + "\n".join(errors[:50]))


def clean_tree(source: Path, destination: Path, allow_download=False):
    if not source.is_dir():
        raise RuntimeError(f"Missing source directory: {source}")
    if destination.exists():
        raise RuntimeError(f"Destination must not exist: {destination}")
    if destination.resolve().is_relative_to(source.resolve()):
        raise RuntimeError("Destination must be outside source")
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("*.capture.html"))
    assets = Assets(destination, allow_download)
    pages = sorted(destination.rglob("*.html"))
    if not pages or not (destination / "index.html").is_file():
        raise RuntimeError("No complete portfolio snapshot found")
    for path in pages:
        page = path.relative_to(destination)
        print("Cleaning", page, flush=True)
        path.write_text(clean_html(path.read_text(encoding="utf-8-sig"), page, assets), encoding="utf-8")
    (destination / "assets").mkdir(exist_ok=True)
    (destination / "assets/portfolio.js").write_text(EXTRA_JS, encoding="utf-8")
    (destination / ".nojekyll").touch()
    verify_links(destination)
    print(f"Validated {len(pages)} static pages; localized {len(assets.downloaded)} remote assets.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--allow-download", action="store_true", help="Download missing media during preparation, never at browser runtime")
    args = parser.parse_args()
    clean_tree(args.source, args.destination, args.allow_download)


if __name__ == "__main__":
    main()
