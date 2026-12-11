"""Capture the authorized published Wix site, retain its layout, and compare renders.
Run from the existing repository. Default: create faithful/ and fidelity-report/.
Never writes over existing root HTML files. Requires Playwright, Pillow, bs4,
and SingleFile CLI for capture (not needed for --compare-only).
"""
from __future__ import annotations
import argparse, csv, html, json, posixpath, shutil, subprocess, threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from bs4 import BeautifulSoup
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://carl-martin-johans.wixsite.com/copywriter'
PAGES = dict([
    ('', 'index.html'), ('/om-mig', 'om-mig.html'), ('/blank', 'jobb.html'),
    ('/blank-1-1-1-1-1', 'jobb/tanka.html'), ('/blank-1', 'jobb/upplev-kraften.html'),
    ('/blank-1-1-1-1-2', 'jobb/bonusresan.html'), ('/blank-1-1-1', 'jobb/volviavagen.html'),
    ('/blank-1-1-2', 'jobb/norvatek.html'), ('/blank-1-1-1-1-2-1', 'jobb/sparometern.html'),
    ('/blank-1-1-1-1-2-1-1', 'jobb/dackordleken.html'),
    ('/blank-1-1-1-1-2-1-1-1', 'jobb/annonser-och-texter.html'),
])
SIZES = [(1440, 900), (390, 844)]

class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args): pass


def local_href(href, source, target):
    if not href or href.startswith(('#', 'mailto:', 'tel:', 'data:', 'javascript:')):
        return href
    u = urlsplit(urljoin(source, href))
    b = urlsplit(BASE)
    if u.netloc.lower() != b.netloc.lower(): return href
    path = u.path.rstrip('/')
    if path == b.path: route = ''
    elif path.startswith(b.path + '/'): route = path[len(b.path):]
    else: return href
    if route not in PAGES: return href
    dest = posixpath.relpath(PAGES[route], posixpath.dirname(target) or '.')
    return urlunsplit(('', '', dest, u.query, u.fragment))


def patch_html(raw, source, target, outdir):
    # SingleFile already captures HTML, CSS and media. Preserve its structure.
    soup = BeautifulSoup(raw, 'html.parser')
    for tag in soup.find_all('base'): tag.decompose()
    for tag in soup.find_all(['a', 'area'], href=True):
        tag['href'] = local_href(tag['href'], source, target)
    for tag in soup.find_all('meta'):
        if str(tag.get('http-equiv', '')).lower() == 'refresh': tag.decompose()
    # No Wix runtime or tracking scripts in the static migration.
    # Preserve SingleFile's declarative shadow DOM helper if present only through
    # browser-native templates; scripts are deliberately disabled at capture.
    for tag in soup.find_all('script'): tag.decompose()
    for tag in soup.find_all(True):
        for attr in list(tag.attrs):
            if attr.lower().startswith('on') and attr.lower() not in ('once',):
                del tag[attr]
    # Keep embedded assets exactly as captured (including fonts and CSS backgrounds).
    # If an uncaptured image still references the original Wix URL, use the
    # manually supplied file with the same asset ID where possible.
    manifest_path = ROOT / 'assets/sources.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    def asset_id(url):
        p = urlsplit(url).path
        return p.split('/media/', 1)[-1].split('/')[0] if '/media/' in p else None
    known = {asset_id(url): name for name, url in manifest.items() if isinstance(url, str) and asset_id(url)}
    for tag in soup.find_all('img'):
        src = str(tag.get('src', ''))
        key = asset_id(src)
        # SingleFile may already have embedded the image. Match the user's
        # supplied replacement against the original image metadata as well.
        wrapper = tag.find_parent(attrs={'data-image-info': True})
        if not key and wrapper:
            try:
                info = json.loads(wrapper['data-image-info']).get('imageData', {})
                key = asset_id(info.get('url', '')) or info.get('uri')
            except (ValueError, TypeError):
                pass
        if key in known and (ROOT / 'assets' / known[key]).is_file():
            dest = outdir / 'assets' / 'provided' / known[key]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / 'assets' / known[key], dest)
            tag['src'] = posixpath.relpath(dest.relative_to(outdir).as_posix(), posixpath.dirname(target) or '.')
            tag.pop('srcset', None)
    return str(soup)


def capture_static(route, target, outdir, cli):
    url = BASE + route
    dest = outdir / target
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw = dest.with_name(dest.stem + '.capture.html')
    raw.unlink(missing_ok=True)
    cmd = [cli, url, str(raw), '--browser-width=1440', '--browser-height=900',
           '--remove-unused-styles=false', '--remove-hidden-elements=false',
           '--remove-unused-fonts=false', '--remove-alternative-images=false',
           '--block-scripts=true', '--resolve-links=true']
    subprocess.run(cmd, check=True, timeout=600)
    if not raw.is_file() or raw.stat().st_size < 500:
        raise RuntimeError('SingleFile did not produce a usable capture')
    content = raw.read_text(encoding='utf-8-sig')
    parsed = BeautifulSoup(content, 'html.parser')
    if not parsed.find('main') or not parsed.title or not parsed.title.get_text().strip():
        raise RuntimeError(f'Unexpected captured page title; inspect {raw}')
    patched = patch_html(content, url, target, outdir)
    dest.write_text(patched, encoding='utf-8')
    raw.unlink()


def screenshot(browser, url, width, height, output, offline=False):
    ctx = browser.new_context(viewport={'width': width, 'height': height}, device_scale_factor=1, locale='sv-SE')
    page = ctx.new_page()
    requests = set()
    if offline:
        def route(r):
            if urlsplit(r.request.url).scheme in ('http','https') and urlsplit(r.request.url).hostname not in ('127.0.0.1','localhost'):
                requests.add(r.request.url); r.abort()
            else: r.continue_()
        page.route('**/*', route)
    try:
        response = page.goto(url, wait_until='domcontentloaded', timeout=90000)
        if response and response.status >= 400: raise RuntimeError(f'HTTP {response.status}')
        page.wait_for_timeout(1500)
        # Scroll through to trigger lazy-loaded media, then return to top.
        page.evaluate('''async () => {let max=Math.min(document.documentElement.scrollHeight,50000); for(let y=0;y<max;y+=Math.max(500,innerHeight*.8)){scrollTo(0,y);await new Promise(r=>setTimeout(r,100))}scrollTo(0,0);await new Promise(r=>setTimeout(r,500));}''')
        page.evaluate('''async () => {await Promise.race([document.fonts.ready,new Promise(r=>setTimeout(r,4000))]);}''')
        page.screenshot(path=str(output), full_page=True, animations='disabled', timeout=90000)
        details = page.evaluate('''() => ({title:document.title, text:document.body.innerText, headings:[...document.querySelectorAll('h1,h2,h3')].filter(e=>e.getClientRects().length).map(e=>({level:e.tagName,text:e.innerText})), height:document.documentElement.scrollHeight, overflow:Math.max(0,document.documentElement.scrollWidth-innerWidth), images:[...document.images].filter(e=>e.getClientRects().length).map(e=>({alt:e.alt,src:e.currentSrc||e.src,loaded:e.complete&&e.naturalWidth>0})), links:[...document.querySelectorAll('a[href]')].filter(e=>e.getClientRects().length).map(e=>({text:e.innerText,url:e.getAttribute('href')}))})''')
        # Embedded data URIs can be megabytes; keep the report readable.
        for image in details['images']:
            if image['src'].startswith('data:'): image['src'] = '(embedded image)'
        details['blocked_external_requests'] = sorted(requests)
        return details
    finally: ctx.close()


def diff_images(original, candidate, out):
    with Image.open(original) as a, Image.open(candidate) as b:
        a, b = a.convert('RGB'), b.convert('RGB')
        size = (max(a.width,b.width),max(a.height,b.height))
        # White pad makes differing page heights visible in the heatmap.
        x,y=Image.new('RGB',size,'white'),Image.new('RGB',size,'white')
        x.paste(a,(0,0)); y.paste(b,(0,0))
        d=ImageChops.difference(x,y); bands=d.split(); mask=ImageChops.lighter(ImageChops.lighter(bands[0],bands[1]),bands[2]).point(lambda n:255 if n>16 else 0)
        changed=mask.histogram()[255]
        # Color changed pixels red; keep the original layout faintly visible.
        overlay=Image.blend(x,Image.new('RGB',size,'white'),.65)
        overlay.paste((225,35,45),(0,0,*size),mask)
        overlay.save(out)
        return round(changed/(size[0]*size[1])*100,2)


def run():
    parser=argparse.ArgumentParser(description=__doc__, epilog='Use update_site.py for staged, cleaned website refreshes; this script also provides the visual comparison report.')
    parser.add_argument('--compare-only',action='store_true',help='Do not capture new HTML; compare the current repo and any faithful pages already created.')
    parser.add_argument('--single-file',help='Path to single-file executable if not on PATH')
    parser.add_argument('--chromium', help='Optional path to Chromium/Chrome for screenshot comparisons')
    parser.add_argument('--page', choices=list(PAGES.values()), help='Only process one page')
    args=parser.parse_args()
    cli=args.single_file or shutil.which('single-file') or shutil.which('single-file.cmd') or shutil.which('single-file.exe')
    if not args.compare_only and not cli: parser.error('SingleFile CLI missing. Install it first or supply --single-file PATH; --compare-only needs no SingleFile.')
    outdir=ROOT/'faithful'; report=ROOT/'fidelity-report'; report.mkdir(exist_ok=True)
    route_map = dict(PAGES)
    if args.compare_only and (outdir/'routes.json').is_file():
        route_map.update(json.loads((outdir/'routes.json').read_text(encoding='utf-8')))
    pages={k:v for k,v in route_map.items() if not args.page or v==args.page}
    errors=[]; rows=[]; missing=[]; details_all={}
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(QuietHandler,directory=str(ROOT)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    local=f'http://127.0.0.1:{server.server_port}/'
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(**({"executable_path":args.chromium} if args.chromium else {}))
            for route,target in pages.items():
                print(f'\n{target}',flush=True)
                if not args.compare_only:
                    try: capture_static(route,target,outdir,cli)
                    except Exception as e: errors.append(f'{target} capture: {e}'); print(errors[-1],flush=True)
                for width,height in SIZES:
                    name=target.replace('/','-').replace('.html','')+f'-{width}'
                    urls={'original':BASE+route}
                    if (ROOT/target).is_file(): urls['current']=local+target
                    if (outdir/target).is_file(): urls['faithful']=local+'faithful/'+target
                    images={}; info={}
                    for kind,url in urls.items():
                        p=report/f'{name}-{kind}.png'
                        p.unlink(missing_ok=True)
                        try:
                            data=screenshot(browser,url,width,height,p,offline=kind=='faithful')
                            images[kind]=p; info[kind]=data
                            for im in data['images']:
                                if not im['loaded']: missing.append([target,width,kind,im['alt'],im['src']])
                        except Exception as e: errors.append(f'{target} {width} {kind}: {e}'); print(errors[-1],flush=True)
                    details_all[name]=info
                    row={'page':target,'width':width,'original_height':info.get('original',{}).get('height','')}
                    for kind in ('current','faithful'):
                        (report/f'{name}-{kind}-diff.png').unlink(missing_ok=True)
                        if kind in images and 'original' in images:
                            row[kind+'_different_pixels_pct']=diff_images(images['original'],images[kind],report/f'{name}-{kind}-diff.png')
                        if kind in info:
                            row[kind+'_height']=info[kind]['height']; row[kind+'_overflow']=info[kind]['overflow']
                            row[kind+'_missing_images']=sum(not i['loaded'] for i in info[kind]['images'])
                            row[kind+'_blocked_external_requests']=len(info[kind]['blocked_external_requests'])
                    rows.append(row)
            browser.close()
    finally: server.shutdown(); server.server_close()
    (report/'details.json').write_text(json.dumps(details_all,ensure_ascii=False,indent=2),encoding='utf-8')
    (report/'errors.txt').write_text('\n'.join(errors),encoding='utf-8')
    with (report/'missing-images.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['page','width','version','alt','source']);w.writerows(missing)
    cols=['page','width','original_height']+[k+'_'+v for k in ('current','faithful') for v in ('different_pixels_pct','height','overflow','missing_images','blocked_external_requests')]
    with (report/'comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=cols);w.writeheader();w.writerows(rows)
    body=['<!doctype html><meta charset="utf-8"><title>Portfolio fidelity report</title><style>body{font:16px system-ui;margin:32px;background:#eee}section{margin:32px 0;padding:16px;background:white} .screens{display:flex;gap:12px;align-items:flex-start;overflow:auto}figure{margin:0;min-width:220px;flex:1}img{width:100%;height:auto}figcaption{padding:10px 0}</style><h1>Portfolio fidelity report</h1><p>Red pixels indicate differences greater than 16/255 in at least one RGB channel. Images are full page, aligned at the top. Differences include layout, missing media, Wix branding and dynamic content. Lower is closer; this is not an accessibility or functionality score. Blank metrics mean capture failed.</p>']
    for r in rows:
        name=r['page'].replace('/','-').replace('.html','')+f"-{r['width']}"
        body.append(f"<section><h2>{html.escape(r['page'])} · {r['width']} px</h2><p>Current difference: {r.get('current_different_pixels_pct','n/a')}% · Faithful difference: {r.get('faithful_different_pixels_pct','n/a')}%</p><div class='screens'>")
        for kind in ('original','current','current-diff','faithful','faithful-diff'):
            fn=f'{name}-{kind}.png'
            if (report/fn).exists(): body.append(f'<figure><figcaption>{kind}</figcaption><a href="{fn}"><img loading="lazy" src="{fn}"></a></figure>')
        body.append('</div></section>')
    body.append('<h2>Capture errors</h2><pre>'+html.escape('\n'.join(errors) or 'None')+'</pre>')
    (report/'index.html').write_text(''.join(body),encoding='utf-8')
    print(f'\nReport: {report / "index.html"}\nStatic copy: {outdir / "index.html"}\nErrors: {len(errors)}')

if __name__=='__main__': run()
