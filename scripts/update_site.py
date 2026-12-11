"""Refresh the static portfolio from the authorized source, or clean existing captures.

All work is staged before the current site is replaced. A failed page or asset
does not overwrite the existing site. Use --publish only to commit and push.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from clean_site import clean_tree

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "faithful"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def require_publish_ready():
    if git("branch", "--show-current") != "main":
        raise RuntimeError("--publish requires the main branch; otherwise review and commit manually")
    if git("status", "--porcelain"):
        raise RuntimeError("Commit or stash existing changes before --publish")
    # Refuse to overwrite remote changes; never force push.
    git("fetch", "origin", "main")
    if git("rev-parse", "HEAD") != git("rev-parse", "origin/main"):
        raise RuntimeError("Local main differs from origin/main. Synchronize before refreshing.")


def route_from_link(href, base, current):
    if not isinstance(href, str) or not href.startswith(("https://", "http://", "//", "/")):
        return None
    u = urlsplit(urljoin(base + current, href))
    b = urlsplit(base)
    if u.hostname != b.hostname:
        return None
    path = u.path.rstrip("/")
    if path == b.path: return ""
    if path.startswith(b.path + "/"): return path[len(b.path):]
    return None


def new_target(route):
    slug = re.sub(r"[^a-z0-9-]+", "-", unquote(route).lower()).strip("-") or "page"
    return "pages/" + slug[:70] + "-" + hashlib.sha256(route.encode()).hexdigest()[:10] + ".html"


def capture_all(raw, single_file):
    # Import the capture tool only when actually refreshing the source.
    import faithful_migration as migration
    cli = single_file or shutil.which("single-file") or shutil.which("single-file.cmd") or shutil.which("single-file.exe")
    if not cli:
        raise RuntimeError("SingleFile CLI missing. Install it with npm or use --single-file PATH.")
    if (SITE / "assets").is_dir():
        # Keep manually supplied assets and previous local media; content hashes
        # prevent new captures from overwriting them.
        shutil.copytree(SITE / "assets", raw / "assets", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("media", "portfolio.js"))
    known = dict(migration.PAGES)
    # Preserve stable routes for all existing projects. Discover additional
    # published pages through same-site links, not external websites.
    queue = list(known)
    done = set()
    while queue:
        route = queue.pop(0)
        if route in done: continue
        if len(done) >= 60:
            raise RuntimeError("More than 60 linked pages discovered; review source routes")
        target = known[route]
        print(f"Capturing {target}", flush=True)
        migration.capture_static(route, target, raw, cli)
        done.add(route)
        soup = BeautifulSoup((raw / target).read_text(encoding="utf-8"), "html.parser")
        for a in soup.find_all(["a", "area"], href=True):
            linked = route_from_link(a["href"], migration.BASE, route)
            if linked is not None and linked not in known:
                known[linked] = new_target(linked)
                migration.PAGES[linked] = known[linked]
                queue.append(linked)
    migration.PAGES.update(known)
    # Links encountered before a new route was discovered need a second pass.
    for route, target in known.items():
        path = raw / target
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        for a in soup.find_all(["a", "area"], href=True):
            if route_from_link(a["href"], migration.BASE, route) is not None:
                a["href"] = migration.local_href(a["href"], migration.BASE + route, target)
        path.write_text(str(soup), encoding="utf-8")
    (raw / "routes.json").write_text(json.dumps(known, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def replace_site(staged, backup):
    # Both directories are on the same filesystem. Restore the original if
    # the final rename fails (e.g. a Windows file lock).
    had_site = SITE.exists()
    if had_site: SITE.rename(backup)
    try:
        staged.rename(SITE)
    except BaseException:
        if had_site:
            try:
                backup.rename(SITE)
            except OSError:
                print(f"Restore the previous site manually from {backup}", flush=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean-only", action="store_true", help="Reuse current captures; download only missing media")
    parser.add_argument("--single-file", help="Path to SingleFile CLI")
    parser.add_argument("--publish", action="store_true", help="After successful validation, commit and push faithful/ to main")
    args = parser.parse_args()
    if args.publish:
        require_publish_ready()
    with tempfile.TemporaryDirectory(prefix=".portfolio-update-", dir=ROOT) as temp:
        temp = Path(temp)
        raw = SITE if args.clean_only else temp / "raw"
        if not args.clean_only:
            raw.mkdir()
            capture_all(raw, args.single_file)
        staged = temp / "clean"
        clean_tree(raw, staged, allow_download=True)
        required = ["index.html", "jobb.html", "om-mig.html", *(
            "jobb/" + name + ".html" for name in (
                "annonser-och-texter", "bonusresan", "dackordleken", "norvatek",
                "sparometern", "tanka", "upplev-kraften", "volviavagen"
            )
        )]
        missing = [p for p in required if not (staged / p).is_file()]
        if missing:
            raise RuntimeError("Missing required pages: " + ", ".join(missing))
        # Test the staged output before touching the current website.
        from check_site import check
        check(staged)
        # Keep the backup outside the temporary directory until replacement
        # succeeds, so even a failed rollback cannot delete the old site.
        backup = ROOT / (".portfolio-previous-" + uuid.uuid4().hex)
        replace_site(staged, backup)
        if backup.exists():
            shutil.rmtree(backup)
    print("Updated faithful/. Review locally before publishing.")
    if args.publish:
        subprocess.run(["git", "add", "--", "faithful"], cwd=ROOT, check=True)
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
            print("No changes to publish.")
            return
        subprocess.run(["git", "commit", "-m", "Refresh standalone portfolio"], cwd=ROOT, check=True)
        subprocess.run(["git", "push", "origin", "main"], cwd=ROOT, check=True)
        print("Pushed to main. The existing Pages workflow will deploy the update.")


if __name__ == "__main__":
    main()
