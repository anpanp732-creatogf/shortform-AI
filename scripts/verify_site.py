#!/usr/bin/env python3
"""Local verification for the static SEO pages. Needs: pip install beautifulsoup4 lxml playwright (+ playwright install chromium).
Usage: python3 scripts/verify_site.py [--original-index path] [--original-robots path]
It serves the site with a small server that mimics the routing rules in vercel.json (cleanUrls, trailingSlash, redirects),
so it is an emulation: confirm the same URLs on a Vercel Preview deployment before merging."""
import argparse, collections, hashlib, http.server, json, pathlib, re, socketserver, subprocess, sys, threading, urllib.parse, urllib.request
from bs4 import BeautifulSoup

ap = argparse.ArgumentParser(); ap.add_argument('--original-index'); ap.add_argument('--original-robots'); args = ap.parse_args()
ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = 'https://shortform-ai-kappa.vercel.app'
CFG = json.load(open(ROOT / 'vercel.json'))
FAILS, NOTES = [], []
def check(ok, msg):
    if not ok: FAILS.append(msg)
    return ok

# ---------------------------------------------------------------- Vercel-like static server
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        raw = urllib.parse.urlsplit(self.path).path; path = urllib.parse.unquote(raw)
        for r in CFG.get('redirects', []):
            if path == r['source']: return self.redir(r['destination'])
        if CFG.get('cleanUrls') and path.endswith('/index.html'): return self.redir(path[:-10] or '/')
        f = ROOT / path.lstrip('/')
        if f.is_dir() and not path.endswith('/') and (f / 'index.html').exists() and CFG.get('trailingSlash'): return self.redir(path + '/')
        if f.is_dir(): f = f / 'index.html'
        if not f.is_file(): self.send_response(404); self.end_headers(); self.wfile.write(b'404'); return
        data = f.read_bytes(); ct = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml', '.ico': 'image/x-icon', '.xml': 'application/xml', '.txt': 'text/plain', '.webmanifest': 'application/manifest+json', '.json': 'application/json'}.get(f.suffix, 'application/octet-stream')
        self.send_response(200); self.send_header('Content-Type', ct); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
    def redir(self, to):
        self.send_response(308); self.send_header('Location', to); self.end_headers()
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
srv = socketserver.ThreadingTCPServer(('127.0.0.1', 0), H); srv.daemon_threads = True
PORT = srv.server_address[1]; threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f'http://127.0.0.1:{PORT}'
opener = urllib.request.build_opener(NoRedirect)
def get(path):
    try:
        r = opener.open(BASE + path); return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, b'', dict(e.headers)

print('== 1. Sitemap =='); st, body, _ = get('/sitemap.xml'); check(st == 200, 'sitemap.xml not 200')
soup = BeautifulSoup(body, 'xml'); locs = [l.text.strip() for l in soup.find_all('loc')]
print(f'  {len(locs)} URLs in sitemap.xml; valid XML: {bool(locs)}')
check(len(locs) == len(set(locs)), 'duplicate URLs in sitemap')
check(all(u.startswith(SITE + '/') and u.endswith('/') for u in locs), 'sitemap URL not on the canonical host / not ending in /')
paths = [urllib.parse.urlsplit(u).path for u in locs]
report = json.load(open(ROOT / 'data/build_report.json')); check(set(paths) == set(report['urls']), 'sitemap differs from the build report')

print('== 2. HTTP status of every sitemap URL (no redirects allowed) ==')
pages = {}
for p in paths:
    st, body, h = get(p); check(st == 200, f'{p} returned {st}'); check('text/html' in h.get('Content-Type', ''), f'{p} content-type')
    pages[p] = BeautifulSoup(body.decode('utf-8'), 'lxml'); pages[p].raw = body.decode('utf-8')
print(f'  {sum(1 for p in paths if get(p)[0] == 200)}/{len(paths)} returned HTTP 200')
for bad in ['/scenes/iron-man', '/viral-scene-finder', '/scenes/index.html', '/ShortForm_AI.html']:
    st, _, h = get(bad); print(f'  routing: {bad} -> {st} {h.get("Location", "")}'); check(st in (308, 301), f'{bad} should redirect')
st, _, _ = get('/scenes/does-not-exist/'); check(st == 404, 'unknown URL should 404'); print(f'  unknown URL -> {st}')

print('== 3. Metadata, canonicals, headings, structured data ==')
titles, descs = {}, {}
for p, s in pages.items():
    url = SITE + p
    can = [l.get('href') for l in s.find_all('link', rel='canonical')]
    check(can == [url], f'{p}: canonical {can} != {url}')
    t = s.title.string.strip() if s.title else ''; d = (s.find('meta', attrs={'name': 'description'}) or {}).get('content', '')
    check(60 <= len(d) <= 165 or p == '/', f'{p}: description length {len(d)}'); check(0 < len(t) <= 75, f'{p}: title length {len(t)}')
    titles.setdefault(t, []).append(p); descs.setdefault(d, []).append(p)
    rob = (s.find('meta', attrs={'name': 'robots'}) or {}).get('content', ''); check('noindex' not in rob.lower() and 'nofollow' not in rob.lower(), f'{p}: robots meta {rob}')
    h1 = [h for h in s.find_all('h1')]; check(len(h1) == 1, f'{p}: {len(h1)} h1 tags in the initial HTML')
    for tag in ('og:title', 'og:description', 'og:url', 'og:image'):
        check(s.find('meta', property=tag) is not None, f'{p}: missing {tag}')
    check((s.find('meta', property='og:url') or {}).get('content') == url, f'{p}: og:url mismatch')
    for sc in s.find_all('script', type='application/ld+json'):
        try: json.loads(sc.string)
        except Exception as e: FAILS.append(f'{p}: invalid JSON-LD {e}')
check(all(len(v) == 1 for v in titles.values()), 'duplicate <title>: ' + str([v for v in titles.values() if len(v) > 1]))
check(all(len(v) == 1 for v in descs.values()), 'duplicate meta description: ' + str([v for v in descs.values() if len(v) > 1]))
print(f'  canonicals self-referencing: {sum(1 for p in pages if [l.get("href") for l in pages[p].find_all("link", rel="canonical")] == [SITE + p])}/{len(pages)} | unique titles: {len(titles)} | unique descriptions: {len(descs)}')
print('  homepage canonical:', [l.get('href') for l in pages['/'].find_all('link', rel='canonical')], '| homepage H1:', pages['/'].find('h1').get_text(strip=True))

print('== 4. Content visible in the initial HTML (no JavaScript) ==')
def words(s):
    c = BeautifulSoup(s.raw, 'lxml')
    for x in c(['script', 'style', 'noscript']): x.decompose()
    return len(c.get_text(' ').split())
wc = {p: words(s) for p, s in pages.items()}
tp = [p for p in paths if p.startswith('/scenes/') and p.count('/') == 3 and p.split('/')[2] not in ('marvel', 'dc', 'anime', 'games', 'series')]
print(f'  title pages: min {min(wc[p] for p in tp)} / median {sorted(wc[p] for p in tp)[len(tp)//2]} / max {max(wc[p] for p in tp)} words | tool pages: {[wc[p] for p in paths if p in ("/viral-scene-finder/","/youtube-title-generator/","/youtube-hashtag-generator/","/youtube-tags-generator/")]} | homepage: {wc["/"]}')
check(min(wc[p] for p in tp) >= 300, 'a title page has fewer than 300 words')

print('== 5. Scene data on title pages matches the library exactly (nothing invented) ==')
lib = json.load(open(ROOT / 'data/library.json')); by_w = {t['w']: t for t in lib['titles']}
sel = json.load(open(ROOT / 'data/build_report.json'))['pages']; bad = 0
for e in sel:
    s = pages[e['url']]; t = by_w[e['title']]
    got = sorted((li.find('h3').get_text(strip=True), li.find('p').get_text(strip=True), li.find('span', class_='cat').get_text(strip=True)) for li in s.select('li.sc'))
    exp = sorted((re.sub(r'^[“"”]+|[“"”]+$', '', x['name'].strip()), x['moment'], x['cat']) for x in t['sc'])
    if got != exp: bad += 1; FAILS.append(f'{e["url"]}: scene list differs from the library')
    check(not re.search(r'\b\d{1,2}:\d{2}\b', ' '.join(g[1] for g in got)), f'{e["url"]}: contains something that looks like a timestamp')
print(f'  {len(sel)} title pages checked, {bad} mismatches; library = {len(lib["titles"])} titles / {sum(len(t["sc"]) for t in lib["titles"])} scenes')

print('== 6. Internal links, assets and anchors ==')
broken, n_links, n_bad_href = [], 0, 0
for p, s in pages.items():
    for a in s.find_all('a'):
        h = a.get('href')
        if h is None: n_bad_href += 1; continue
        if h in ('#', '') or h.lower().startswith('javascript'): n_bad_href += 1; continue
        if h.startswith('#'):
            if h[1:] and not s.find(id=h[1:]): broken.append((p, h))
            continue
        if h.startswith('http') and not h.startswith(SITE): continue
        target = urllib.parse.urlsplit(h.replace(SITE, '')).path or '/'; n_links += 1
        st, _, _ = get(target)
        if st != 200: broken.append((p, h, st))
    for tag in s.find_all(['link', 'script', 'img', 'meta']):
        u = tag.get('href') or tag.get('src') or (tag.get('content') if tag.get('property') in ('og:image',) or tag.get('name') == 'twitter:image' else None)
        if u and not u.startswith(('#', 'data:', 'http')) or (u and u.startswith(SITE)):
            tp_ = urllib.parse.urlsplit(u.replace(SITE, '')).path; tp_ = tp_ if tp_.startswith('/') else '/' + tp_
            if get(tp_)[0] != 200: broken.append((p, u, 'asset'))
print(f'  {n_links} internal links followed, {len(broken)} broken, {n_bad_href} anchors without a real href'); check(not broken, f'broken links/assets: {broken[:5]}'); check(n_bad_href == 0, 'anchors without real href')
man = json.loads(get('/site.webmanifest')[1])
for ic in man['icons']: check(get('/' + ic['src'])[0] == 200, f'manifest icon {ic["src"]} missing')
print('  manifest icons ok:', [i['src'] for i in man['icons']])
inbound = collections.Counter(); 
for p, s in pages.items():
    for a in s.find_all('a', href=True):
        t_ = urllib.parse.urlsplit(a['href'].replace(SITE, '')).path
        if t_ != p: inbound[t_] += 1
orph = [p for p in paths if p != '/' and inbound[p] == 0]; print(f'  pages with no inbound link from another page: {len(orph)}'); check(not orph, f'orphan pages {orph}')
print('  homepage links to:', sorted({urllib.parse.urlsplit(a["href"]).path for a in pages["/"].find_all("a", href=True) if a["href"].startswith("/") and not a["href"].startswith("/#")})[:8], '...')

print('== 7. robots.txt, homepage integrity ==')
rob = get('/robots.txt')[1].decode(); print('  robots.txt:', rob.replace('\n', ' | ').strip())
check('User-agent: *' in rob and 'Allow: /' in rob and 'Disallow' not in rob and f'Sitemap: {SITE}/sitemap.xml' in rob, 'robots.txt does not allow all / lacks sitemap line')
if args.original_robots: check(pathlib.Path(args.original_robots).read_bytes() == (ROOT / 'robots.txt').read_bytes(), 'robots.txt changed from the original'); print('  robots.txt identical to the original:', pathlib.Path(args.original_robots).read_bytes() == (ROOT / 'robots.txt').read_bytes())
cur = (ROOT / 'index.html').read_text(encoding='utf-8')
if args.original_index:
    orig = pathlib.Path(args.original_index).read_text(encoding='utf-8')
    rev = re.sub(r'<!--lib-links-->.*?<!--/lib-links-->\n?', '', cur, flags=re.S)
    rev = re.sub(r'<p class="open">.*?</p>', '', rev)
    for tid, href in {'scene': '/viral-scene-finder/', 'title': '/youtube-title-generator/', 'hash': '/youtube-hashtag-generator/', 'tags': '/youtube-tags-generator/'}.items():
        rev = rev.replace(f'<article><h3><a href="{href}">', f'<article><h3><a href="#{tid}" data-go="{tid}">')
    rev = re.sub(r'/\*seo-links\*/.*?\n</style>', '</style>', rev, flags=re.S)
    same = rev == orig; print('  index.html identical to the original apart from footer links + their CSS:', same); check(same, 'index.html differs from the original outside the allowed footer changes')
    js = lambda s_: hashlib.md5(re.findall(r'<script>(.*?)</script>', s_, re.S)[-1].encode()).hexdigest()
    check(js(cur) == js(orig), 'app JavaScript changed'); print('  app JavaScript byte-identical:', js(cur) == js(orig))
    ld_ = lambda s_: re.findall(r'<script type="application/ld\+json">(.*?)</script>', s_, re.S); check(ld_(cur) == ld_(orig), 'homepage structured data changed')
    cc = lambda s_: re.findall(r'<link rel="canonical" href="([^"]+)"', s_); check(cc(cur) == cc(orig) == [SITE + '/'], 'homepage canonical changed'); print('  homepage canonical unchanged:', cc(cur))

print('== 8. Browser tests (JS errors, tools, mobile layout) ==')
from playwright.sync_api import sync_playwright
def real_err(e): return not any(x in e for x in ('fonts.g', 'ERR_', 'Failed to load resource', 'net::'))
with sync_playwright() as pw:
    b = pw.chromium.launch(); ctx = b.new_context(viewport={'width': 1280, 'height': 900}); errs = []
    def watch(pg): pg.on('pageerror', lambda e: errs.append(str(e))); pg.on('console', lambda m: errs.append(m.text) if m.type == 'error' else None)
    # all four tools + homepage app
    pg = ctx.new_page(); watch(pg); pg.goto(BASE + '/'); pg.wait_for_timeout(700)
    lib_loaded = pg.evaluate('({t:KB.length,s:KB.reduce((n,k)=>n+k.sc.length,0)})'); print('  app library in the page:', lib_loaded); check(lib_loaded == {'t': 266, 's': 1113}, 'library size changed')
    res = {}
    pg.click('nav button[data-go=scene]'); pg.fill('#i-scene', 'joker'); pg.keyboard.press('Enter'); pg.wait_for_timeout(1300); res['scene finder'] = pg.eval_on_selector_all('#r-scene .sc', 'e=>e.length')
    pg.fill('#i-scene', 'marvel'); pg.keyboard.press('Enter'); pg.wait_for_timeout(1300); res['scene finder (marvel)'] = pg.eval_on_selector_all('#r-scene .sc', 'e=>e.length')
    pg.click('nav button[data-go=title]'); pg.fill('#i-title', 'Cave Breakout'); pg.fill('#w-title', 'Iron Man'); pg.click('#g-title'); pg.wait_for_timeout(1300); res['title generator'] = pg.eval_on_selector_all('#r-title .tl .n', 'e=>e.length')
    pg.click('nav button[data-go=hash]'); pg.click('[data-hc=best]'); pg.fill('#i-hash', 'joker stairs'); pg.keyboard.press('Enter'); pg.wait_for_timeout(1300); res['hashtag best'] = pg.eval_on_selector_all('#r-hash .chip', 'e=>e.length')
    pg.click('[data-hc=full]'); pg.wait_for_timeout(400); res['hashtag full'] = pg.eval_on_selector_all('#r-hash .chip', 'e=>e.length')
    pg.click('nav button[data-go=tags]'); pg.fill('#i-tags', 'iron man 3'); pg.keyboard.press('Enter'); pg.wait_for_timeout(1300); res['tags generator'] = pg.eval_on_selector_all('#r-tags .chip', 'e=>e.length')
    pg.click('#plat button[data-p=instagram]'); pg.wait_for_timeout(300); res['tags locked on Instagram'] = pg.eval_on_selector('#lk-tags', 'e=>getComputedStyle(e).display')
    pg.click('#plat button[data-p=both]'); pg.wait_for_timeout(300); pg.keyboard.press('Escape'); res['tags on Both mentions Instagram'] = pg.evaluate("/instagram/i.test(document.querySelector('#r-tags').innerText)")
    print('  tool results:', res)
    check(res['scene finder'] >= 4 and res['scene finder (marvel)'] >= 4 and res['title generator'] >= 5 and res['hashtag best'] >= 3 and res['hashtag full'] >= 10 and res['tags generator'] >= 5, f'a tool returned too few results {res}')
    check(res['tags locked on Instagram'] == 'block' and res['tags on Both mentions Instagram'] is False, 'tags lock/Both behaviour changed')
    # footer links: heading goes to the landing page, "Open the tool" opens the tool inside the app
    pg.click('#plat button[data-p=youtube]'); pg.click('nav button[data-go=home]'); pg.wait_for_timeout(300)
    pg.click('.seo a[href="/#hash"]'); pg.wait_for_timeout(500); print('  footer "Open the tool" ->', pg.evaluate("[...document.querySelectorAll('.view.on')].map(e=>e.id)"), pg.url.replace(BASE, '')); check(pg.evaluate("[...document.querySelectorAll('.view.on')].map(e=>e.id)") == ['v-hash'], 'Open the tool link did not open the in-app tool')
    pg.goto(BASE + '/'); pg.wait_for_timeout(500)
    with pg.expect_navigation(): pg.click('.seo article h3 a[href="/youtube-tags-generator/"]')
    print('  footer heading link ->', pg.url.replace(BASE, '')); check(pg.url.endswith('/youtube-tags-generator/'), 'footer heading did not navigate to the landing page')
    pg.click('a.btn[href="/#tags"]'); pg.wait_for_timeout(800); print('  landing-page CTA opens in-app view:', pg.evaluate("[...document.querySelectorAll('.view.on')].map(e=>e.id)")); check(pg.evaluate("[...document.querySelectorAll('.view.on')].map(e=>e.id)") == ['v-tags'], 'landing CTA does not open the tags tool')
    # deep links into the app still work
    for tool in ('scene', 'title', 'hash', 'tags'):
        q = ctx.new_page(); watch(q); q.goto(BASE + f'/#{tool}'); q.wait_for_timeout(600); check(q.evaluate("[...document.querySelectorAll('.view.on')].map(e=>e.id)") == [f'v-{tool}'], f'deep link /#{tool} broken'); q.close()
    # every page: no JS errors + no horizontal overflow at four widths
    overflow = []; 
    for w in (360, 390, 768, 1280):
        q = b.new_context(viewport={'width': w, 'height': 800}).new_page(); watch(q)
        for p in paths:
            q.goto(BASE + p); q.wait_for_timeout(120)
            o = q.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')
            if o > 1: overflow.append((w, p, o))
        q.close()
    print(f'  horizontal overflow at 360/390/768/1280px across {len(paths)} pages: {len(overflow)} problems', overflow[:5]); check(not overflow, f'horizontal overflow {overflow[:5]}')
    # keyboard/a11y spot checks on a generated page
    q = ctx.new_page(); q.goto(BASE + '/scenes/iron-man/'); q.keyboard.press('Tab'); first = q.evaluate('document.activeElement.className'); print('  first Tab on a scene page focuses:', first); check(first == 'skip', 'skip link not first focus')
    b.close()
js_errs = [e for e in errs if real_err(e)]; print('  JavaScript errors across all pages:', js_errs[:3] or 'none'); check(not js_errs, f'JS errors {js_errs[:3]}')

print('\n' + ('PASS: all checks passed' if not FAILS else f'FAIL: {len(FAILS)} problem(s)'))
for f in FAILS: print('  -', f)
srv.shutdown(); sys.exit(1 if FAILS else 0)
