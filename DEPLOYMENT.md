# GitHub Pages and portfolio updates

The static website lives in `faithful/`. The GitHub Pages workflow prepares a
standalone copy in `_site/`, runs cleanup regression tests, validates the eleven
original pages and any extra pages, checks desktop and mobile in Chromium, and
deploys from `main` only. Existing Pages settings do not need to change.

The published preview is https://fredrik-oberg.github.io/martin-portfolio/.

## One-time local setup (Windows PowerShell)

Use Python 3.12 (avoids the older greenlet build issue on Python 3.14), Git,
Node.js and a Chromium-based browser. From the repository:

```powershell
cd D:\dev\martin-portfolio
git pull --ff-only origin main
py -3.12 -m pip install -r scripts/requirements.txt
py -3.12 -m playwright install chromium
npm install -g single-file-cli
```

If SingleFile is not found, specify its executable with `--single-file PATH`.

## First cleanup of the existing captures

```powershell
py -3.12 scripts/update_site.py --clean-only
```

This reuses the captured HTML, downloads missing hosted media where possible,
removes builder metadata, branding, tracking, runtime scripts and remote
provider references, and stores embedded images, fonts and other supported
media as deduplicated local assets. It retains the captured layout CSS and
Swedish text. After offline desktop/mobile checks, it replaces `faithful/`.

Preview the result:

```powershell
py -3.12 -m http.server 8000 --directory faithful
```

Open http://localhost:8000/. When satisfied, stop the server and commit:

```powershell
git add faithful
git commit -m "Clean standalone portfolio"
git push origin main
```

Alternatively use `py -3.12 scripts/update_site.py --clean-only --publish`
instead of the separate cleanup and manual commit. The publishing flag
requires clean, synchronized local main and never force-pushes.

## When Martin updates the source website

For a review-first refresh:

```powershell
git pull --ff-only origin main
py -3.12 scripts/update_site.py
```

For a one-command refresh, validation, commit and push from clean main:

```powershell
git pull --ff-only origin main
py -3.12 scripts/update_site.py --publish
```

The script captures the existing eleven routes and discovers additional linked
pages under the source site's path. It rewrites internal navigation, cleans
the snapshots, localizes supported media, validates local links and performs
offline desktop/mobile smoke checks before replacing the current site.
Unmapped source links, failed captures, download failures or failed validation
stop the update rather than publishing an incomplete snapshot. A removed
original route requires reviewing the source route mapping in
`scripts/faithful_migration.py`. Unlinked pages cannot be discovered.

A source refresh regenerates captured HTML, so do not edit generated pages by
hand if those edits must survive future refreshes. Put supplied original
images in the repository's `assets/` directory and register their source asset
URLs in `assets/sources.json` as described in FIDELITY.md. Existing manually
supplied `faithful/assets/` files outside the generated media directory are
preserved. The capture tool needs source access; the deployed site does not.

## Compare against the original

```powershell
py -3.12 scripts/faithful_migration.py --compare-only
```

Open `fidelity-report/index.html`. This remains a separate visual audit, not a
claim that the two sites are pixel-identical. The report is not deployed.
Do not use the older capture script directly for production refreshes; use
`update_site.py` instead. Review screenshots at 1440 and 390 CSS pixels.
The removed builder banner intentionally changes the top of the page.

## Design and functionality limitations

- The cleanup preserves the captured CSS rather than redesigning the site.
  Generated selectors and style rules are still derived from the source.
- The standalone JavaScript restores the hamburger menu and uses native
  controls for captured uploaded videos. These need visual review.
- Existing Vimeo embeds retain their original video IDs and privacy hashes;
  Vimeo is the only intentional external iframe dependency. Offline tests
  block Vimeo; actual playback and embed permissions need manual review.
- Existing missing images and layout overflow are reported as warnings so that
  supplied assets can be added without making the whole preview unavailable.
- The initial deployment can localize source CDN assets during build until
  the first cleaned capture is committed. Subsequent builds of the cleaned
  snapshot need no source-site connection.
- This is a static migration pipeline, not a hand-authored reconstruction of
  every animation or interaction. Exact fidelity has not been established.
- Source-import scripts necessarily retain the original website address.
  Historical commits are not rewritten; the deployed HTML is cleaned.
