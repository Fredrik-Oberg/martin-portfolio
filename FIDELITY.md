# Original-first migration

The earlier project was a redesign. This add-on takes the published Wix pages as the source of truth instead. It does not overwrite your current pages, assets or Git history.

## Windows setup (one time)

Extract this ZIP into `D:\dev\martin-portfolio`. With Python and Node.js installed, open PowerShell:

```powershell
cd D:\dev\martin-portfolio
py -m pip install playwright pillow beautifulsoup4
py -m playwright install chromium
npm install -g single-file-cli
```

SingleFile also requires a Chromium-based browser such as Chrome or Edge. If the CLI is not found, install the executable from its official releases (https://github.com/gildas-lormeau/single-file-cli/releases), then pass its path using `--single-file`.

## Capture and compare

Try the home page first:

```powershell
py scripts/faithful_migration.py --page index.html
```

Then capture the entire site:

```powershell
py scripts/faithful_migration.py
```

Or audit only without generating new HTML (SingleFile isn't required for this mode):

```powershell
py scripts/faithful_migration.py --compare-only
```

Open `fidelity-report/index.html` for a side-by-side comparison at 1440 and 390 CSS pixels. The CSV files summarize differences, horizontal overflow, failed image loads and attempted external resource requests for the static copy. `details.json` contains the captured headings, text, image information and links. `errors.txt` records failures. Red heatmaps indicate changed pixels, not just design errors: dynamic content, images and page height contribute too.

`faithful/` contains the new static candidate site, using the original HTML and styles captured by SingleFile, and rewritten internal links. It is separate from the existing redesigned site. To preview it:

```powershell
py -m http.server 8000
```

Open http://localhost:8000/faithful/ in your browser. This is a starting point for an editable rebuild; captured HTML may contain large inline styles and embedded media. Wix runtime scripts are intentionally removed; interactive menus, video, audio, galleries, animations and responsive behavior may need manual implementation. Do not publish until those behaviors and all links are verified. No changes were made to Wix itself. The Wix banner is not intentionally removed, so screenshots can be compared on the same basis.

## Missing images

Keep your original image files in `assets/` using names in `assets/sources.json`. The importer can substitute a supplied image if the captured HTML still contains its corresponding Wix media URL. Images embedded by SingleFile are retained as captured. `fidelity-report/missing-images.csv` identifies visible img elements that failed to load; CSS backgrounds and videos need additional visual review. If the Wix capture has no image URL left, the image will need to be inserted manually. The source page URLs are hardcoded in the migration script, including the two previously inaccessible projects. A failed page is not treated as a successful capture.

## Verification status

Link rewriting, HTML patching, and pixel difference logic were tested on synthetic inputs. Full capture cannot be tested here because the live Wix site and browser network navigation are unavailable in this environment. No claim is made that the captured pages already match. Use the generated comparison report to verify the result and send the report or screenshots for the next round of adjustments.
