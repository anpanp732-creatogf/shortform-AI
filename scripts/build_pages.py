#!/usr/bin/env python3
"""Generates the static SEO pages from the app's own scene library.
Run:  node scripts/export_library.js index.html data/library.json
      python3 scripts/capture_examples.py index.html data/examples.json   (optional refresh, needs playwright)
      python3 scripts/build_pages.py
Reads data/*.json, writes the pages, assets/pages.css, sitemap.xml and vercel.json, and updates the footer links in index.html.
It never changes the app code or the scene data."""
import json, re, html, pathlib, datetime, hashlib, unicodedata, collections, shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = 'https://shortform-ai-kappa.vercel.app'
TODAY = datetime.date.today().isoformat()
E = lambda s: html.escape(str(s), quote=True)

lib = json.load(open(ROOT / 'data/library.json', encoding='utf-8'))
TITLES, CATS = lib['titles'], lib['categories']
CAT_ORDER = list(CATS)
TT = lib.get('titleTemplates', {})
OVR = json.load(open(ROOT / 'data/classification.json', encoding='utf-8'))['types']
EX = json.load(open(ROOT / 'data/examples.json', encoding='utf-8'))
N_TITLES, N_SCENES = len(TITLES), sum(len(t['sc']) for t in TITLES)

def kind(t): return OVR.get(t['w'], t['ty'])
def plain(s): return re.sub(r'^[“"”]+|[“"”]+$', '', s.strip())
def norm(s): return re.sub(r'[^a-z0-9]+', '', s.lower())
def slugify(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower().replace('&', 'and').replace("'", '').replace('’', '')
    return re.sub(r'[^a-z0-9]+', '-', s).strip('-')
def has_tag(t, *names): return any(n in t['tags'] for n in names)
def fit(options, limit=62):
    for o in options:
        if len(o) <= limit: return o
    return options[-1]
def trim(s, n):
    return s if len(s) <= n else s[:n - 1].rsplit(' ', 1)[0].rstrip(',;:') + '…'
def join_and(items):
    items = list(items)
    return items[0] if len(items) == 1 else ', '.join(items[:-1]) + ' and ' + items[-1]

TYPE_LABEL = {'Movie': 'film', 'Animated Movie': 'animated film', 'Series': 'series', 'Game': 'game', 'Anime': 'anime',
              'Character': 'character profile', 'Movie franchise': 'film franchise'}
HUBS = {
    'marvel': dict(name='Marvel', test=lambda t: has_tag(t, 'Marvel', 'MCU'), what='Marvel films, series and games'),
    'dc': dict(name='DC', test=lambda t: has_tag(t, 'DC'), what='DC films, series and games'),
    'anime': dict(name='Anime', test=lambda t: kind(t) == 'Anime', what='anime series'),
    'games': dict(name='Game', test=lambda t: kind(t) == 'Game', what='video games'),
    'series': dict(name='Series', test=lambda t: kind(t) == 'Series', what='TV and streaming series'),
}
def hubs_of(t): return [k for k, h in HUBS.items() if h['test'](t)]
RESERVED = set(HUBS) | {'index'}

# ------------------------------------------------------------------ page selection (data-driven)
def select_pages():
    """Rule: every title with at least 6 catalogued scenes, plus the first four 5-scene titles of the anime and games hubs so
    each of those hubs links to full pages. Film pages whose scenes are >=75% contained in a selected character page are
    skipped (that character page already covers them), so pages do not repeat each other."""
    base = [t for t in TITLES if len(t['sc']) >= 6]
    extra = []
    for hub in ('anime', 'games'):
        pool = sorted([t for t in TITLES if hub in hubs_of(t) and len(t['sc']) == 5], key=lambda t: t['w'])
        extra += pool[:4]
    cand = base + [t for t in extra if t not in base]
    order = sorted(cand, key=lambda t: (0 if t['ty'] == 'Character' else 1, -len(t['sc']), t['w']))
    chosen, skipped = [], []
    for t in order:
        if t['ty'] in ('Movie', 'Animated Movie'):
            nt = {norm(s['name']) for s in t['sc']}
            cover = [c for c in chosen if c['ty'] == 'Character' and len(nt & {norm(s['name']) for s in c['sc']}) / len(nt) >= 0.75]
            if cover:
                skipped.append((t['w'], cover[0]['w'])); continue
        chosen.append(t)
    return sorted(chosen, key=lambda t: (-len(t['sc']), t['w'])), skipped

PAGES, SKIPPED = select_pages()
SLUG = {}
for t in PAGES:
    s = slugify(t['w'])
    assert s and s not in RESERVED and s not in SLUG.values(), s
    SLUG[t['w']] = s
def path_of(t): return f'/scenes/{SLUG[t["w"]]}/'
PAGE_BY_W = {t['w']: t for t in PAGES}

def related(t):
    ts = {x.lower() for x in t['tags']}; hs = set(hubs_of(t)); out = []
    for u in PAGES:
        if u is t: continue
        sc = len(ts & {x.lower() for x in u['tags']}) + 2 * len(hs & set(hubs_of(u))) + (1 if kind(u) == kind(t) else 0)
        if sc > 0: out.append((-sc, -len(u['sc']), u['w'], u))
    out.sort(key=lambda x: x[:3])
    return [x[3] for x in out[:6]]

# ------------------------------------------------------------------ shared HTML pieces
FONT = '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">'
NAV = [('/', 'Home'), ('/viral-scene-finder/', 'Viral Scene Finder'), ('/youtube-title-generator/', 'Title Generator'),
       ('/youtube-hashtag-generator/', 'Hashtag Generator'), ('/youtube-tags-generator/', 'YouTube Tags Generator'), ('/scenes/', 'Scene library')]
CSS_HASH = ['x']

def ld(obj): return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '</script>'
def breadcrumb(crumbs):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": SITE + p} for i, (n, p) in enumerate(crumbs)]}

def header(active):
    links = ''.join('<a href="%s"%s>%s</a>' % (h, ' aria-current="page"' if h == active else '', E(n)) for h, n in NAV)
    return ('<a class="skip" href="#main">Skip to main content</a>\n<header class="hd"><div class="top">'
            '<a class="logo" href="/" aria-label="ShortForm AI home"><i>▶</i>ShortForm <span>AI</span></a>'
            '<a class="btn open-app" href="/">Open the app</a></div>'
            f'<nav aria-label="Main">{links}</nav></header>')

def footer():
    tools = ''.join(f'<li><a href="{h}">{E(n)}</a></li>' for h, n in NAV[1:5])
    hubs = ''.join(f'<li><a href="/scenes/{k}/">{h["name"]} scenes</a></li>' for k, h in HUBS.items())
    return ('<footer class="seo"><h2>ShortForm AI</h2><p>Free tools for video editors making YouTube Shorts and Instagram Reels. '
            'Suggestions come from a built-in library of scenes and rule-based templates that run in your browser, not from a live AI model, '
            'and they are ideas to adapt, not guarantees of views.</p>'
            f'<ul class="seo-links">{tools}<li><a href="/scenes/">Scene library</a></li>{hubs}<li><a href="/">Open the app</a></li></ul></footer>')

def page(path, title, desc, body, crumbs, active=None, extra_ld=None):
    url = SITE + path
    lds = ''.join(ld(o) for o in [breadcrumb(crumbs)] + (extra_ld or []))
    crumb_html = ' › '.join((f'<a href="{p}">{E(n)}</a>' if p != path else f'<span aria-current="page">{E(n)}</span>') for n, p in crumbs)
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1,max-video-preview:-1">
<link rel="canonical" href="{url}">
<meta name="theme-color" content="#09090b"><meta name="color-scheme" content="dark">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="manifest" href="/site.webmanifest">
<meta property="og:type" content="website"><meta property="og:site_name" content="ShortForm AI"><meta property="og:locale" content="en_US">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}/og-image.png"><meta property="og:image:type" content="image/png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="ShortForm AI: Viral Scene Finder for video editors. Find the scene. Ship the Short.">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{E(title)}"><meta name="twitter:description" content="{E(desc)}"><meta name="twitter:image" content="{SITE}/og-image.png">
{FONT}
<link rel="stylesheet" href="/assets/pages.css?v={CSS_HASH[0]}">
{lds}
</head><body>
{header(active or path)}
<main id="main" class="pg"><nav class="crumbs" aria-label="Breadcrumb">{crumb_html}</nav>
{body}
</main>
{footer()}
</body></html>
'''

def write(path, content):
    f = ROOT / path.strip('/') / 'index.html'
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content, encoding='utf-8')

def faq(items):
    return ''.join(f'<details><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q, a in items)
def sec(h, inner): return f'<section><h2>{E(h)}</h2>{inner}</section>'
def cta(*links):
    btns = ''.join(f'<a class="btn{" ghost" if i else ""}" href="{h}">{E(l)}</a> ' for i, (h, l) in enumerate(links))
    return f'<div class="panel cta">{btns}</div>'
def tags_html(tags): return ''.join(f'<span class="tag">{E(t)}</span>' for t in tags)
def cat_counts(t):
    c = collections.Counter(s['cat'] for s in t['sc'])
    return sorted(c.items(), key=lambda kv: (-kv[1], CAT_ORDER.index(kv[0])))

# ------------------------------------------------------------------ title pages
def title_page(t):
    D, n, k = t['w'], len(t['sc']), kind(t)
    cc = cat_counts(t); names = [plain(s['name']) for s in t['sc']]
    title = fit([f'{D} Scenes for Shorts & Reels Edits | ShortForm AI', f'{D} Scenes for Shorts & Reels | ShortForm AI', f'{D} Scene Ideas | ShortForm AI'])
    desc = f'{n} named {D} scenes with categories and editing ideas for YouTube Shorts and Instagram Reels, including {join_and(names[:3])}.'
    if len(desc) > 158: desc = f'{n} named {D} scenes with categories and editing ideas for YouTube Shorts and Instagram Reels, including {join_and(names[:2])}.'
    if len(desc) > 158: desc = f'{n} named {D} scenes with categories and editing ideas for YouTube Shorts and Instagram Reels.'
    cat_phrase = join_and([f'{c} ({x})' for c, x in cc])
    if t['ty'] == 'Character':
        intro = (f'This page collects {n} catalogued scenes featuring {E(D)} ({E(t["c"])}) across {len(t["ap"])} appearances: {E(join_and(t["ap"]))}. '
                 f'The scenes are tagged by the kind of clip they make: {E(cat_phrase)}.')
    else:
        filed = f' The library files it under {E(join_and(t["ap"]))}.' if t['ap'] else ''
        intro = (f'ShortForm AI\'s library lists {n} scenes for {E(D)}, a {TYPE_LABEL.get(k, "title")}.{filed} '
                 f'They fall into {len(cc)} categories: {E(cat_phrase)}.')
    intro2 = (f'Every scene below names the moment it comes from, so you can find it in your own copy. Use the categories to decide how to open the edit, '
              f'then use the Viral Scene Finder to search the rest of the library.')
    glance = [('Type', TYPE_LABEL.get(k, k).capitalize())]
    if t['ty'] != 'Character' and t['c']: glance.append(('Lead character', E(t['c'])))
    if t['ap']: glance.append(('Appearances' if t['ty'] == 'Character' else 'Library grouping', E(', '.join(t['ap']))))
    glance += [('Scenes catalogued', str(n)), ('Scene types', E(', '.join(f'{c} ({x})' for c, x in cc)))]
    hubs = hubs_of(t)
    if hubs: glance.append(('Collections', ', '.join(f'<a href="/scenes/{h}/">{HUBS[h]["name"]}</a>' for h in hubs)))
    dl = '<dl class="glance">' + ''.join(f'<dt>{a}</dt><dd>{b}</dd>' for a, b in glance) + '</dl>'
    cards = ''.join(f'<li class="sc"><div class="tg"><span class="cat">{E(s["cat"])}</span></div><h3>{E(plain(s["name"]))}</h3><p>{E(s["moment"])}</p></li>' for s in t['sc'])
    ideas = ''
    for c, x in cc:
        info = CATS[c]; ns = [plain(s['name']) for s in t['sc'] if s['cat'] == c]
        ideas += (f'<div class="panel"><h3>{E(c)} scenes <span class="mu">({x})</span></h3><p><b>In this collection:</b> {E(join_and(ns))}.</p>'
                  f'<p><b>Why this type works:</b> {E(info["why"])}</p><p><b>Hook idea:</b> {E(info["hook"])}</p>'
                  f'<p><b>Edit style:</b> {E(info["edit"])}</p><p><b>Expected reaction:</b> {E(info["react"])}</p></div>')
    rel = related(t)
    rel_html = ''.join(f'<li><a class="lk" href="{path_of(u)}"><b>{E(u["w"])}</b><span>{len(u["sc"])} scenes · {E(TYPE_LABEL.get(kind(u), kind(u)))}</span></a></li>' for u in rel)
    hub_links = ' '.join(f'<a class="btn ghost" href="/scenes/{h}/">All {HUBS[h]["name"]} scenes</a>' for h in hubs)
    body = (f'<h1>{E(D)} scenes for Shorts and Reels edits</h1><p class="sub">{intro}</p><p class="sub">{intro2}</p>'
            + sec('At a glance', f'<div class="panel">{dl}</div>')
            + sec(f'{D} scenes in the library', f'<ul class="grid scenes">{cards}</ul><p class="note">The library records each scene by name and source moment. It does not include timestamps, so check the exact timecode in your own copy of the footage.</p>')
            + sec('Editing ideas by scene type', f'<p class="sub">These ideas are general guidance for each scene type in the library, not a scene-by-scene analysis.</p><div class="two">{ideas}</div>')
            + (sec('Related titles', f'<ul class="lk-grid">{rel_html}</ul>') if rel else '')
            + sec('Keep exploring', f'<div class="panel cta"><a class="btn" href="/#scene">Search the full library in the app</a> <a class="btn ghost" href="/scenes/">Scene library</a> {hub_links} '
                  f'<a class="btn ghost" href="/youtube-title-generator/">Title generator</a> <a class="btn ghost" href="/youtube-hashtag-generator/">Hashtag generator</a></div>'))
    hub0 = hubs[0] if hubs else None
    crumbs = [('Home', '/'), ('Scene library', '/scenes/')] + ([(f'{HUBS[hub0]["name"]} scenes', f'/scenes/{hub0}/')] if hub0 else []) + [(D, path_of(t))]
    return page(path_of(t), title, desc, body, crumbs, active='/scenes/'), title, desc

# ------------------------------------------------------------------ hub pages
def hub_page(key):
    h = HUBS[key]; members = sorted([t for t in TITLES if key in hubs_of(t)], key=lambda t: (-len(t['sc']), t['w']))
    n_sc = sum(len(t['sc']) for t in members)
    cats = collections.Counter(s['cat'] for t in members for s in t['sc'])
    top = [f'{c} ({x})' for c, x in sorted(cats.items(), key=lambda kv: (-kv[1], CAT_ORDER.index(kv[0])))]
    linked = [t for t in members if t['w'] in PAGE_BY_W]; others = [t for t in members if t['w'] not in PAGE_BY_W]
    path = f'/scenes/{key}/'
    title = fit([f'{h["name"]} Scenes for Shorts & Reels: {len(members)} Titles | ShortForm AI', f'{h["name"]} Scene Library: {len(members)} Titles | ShortForm AI', f'{h["name"]} Scene Library | ShortForm AI'], 66)
    desc = f'Browse {len(members)} {h["name"]} titles and {n_sc} named scenes for Shorts and Reels edits, grouped by scene type, with links to full scene pages.'
    intro = (f'The {h["name"]} collection covers {len(members)} titles ({h["what"]}) and {n_sc} catalogued scenes. The most common scene types are '
             f'{E(join_and(top[:4]))}. {len(linked)} titles have a full page with every scene and editing ideas; the rest are listed here with their first scenes, '
             f'and all of them are searchable in the app.')
    lk = ''.join(f'<li><a class="lk" href="{path_of(t)}"><b>{E(t["w"])}</b><span>{len(t["sc"])} scenes · {E(TYPE_LABEL.get(kind(t), kind(t)))}</span></a></li>' for t in linked)
    rows = ''.join(f'<li><h3>{E(t["w"])} <span class="mu">· {len(t["sc"])} scenes · {E(TYPE_LABEL.get(kind(t), kind(t)))}</span></h3><p>{E(join_and([plain(s["name"]) for s in t["sc"][:3]]))}.</p></li>' for t in others)
    types = ''.join(f'<li><b>{E(c)}</b>: {x} scenes</li>' for c, x in sorted(cats.items(), key=lambda kv: (-kv[1], CAT_ORDER.index(kv[0]))))
    body = (f'<h1>{E(h["name"])} scenes for Shorts and Reels edits</h1><p class="sub">{intro}</p>'
            + sec(f'{h["name"]} titles with full scene pages', f'<ul class="lk-grid">{lk}</ul>')
            + (sec(f'More {h["name"]} titles in the library', f'<ul class="rows">{rows}</ul>') if others else '')
            + sec('Scene types in this collection', f'<div class="panel"><ul class="cols">{types}</ul></div>')
            + sec('Search the whole library', cta(('/#scene', 'Open the Viral Scene Finder'), ('/scenes/', 'All collections'))))
    il = {"@context": "https://schema.org", "@type": "ItemList", "name": f'{h["name"]} scene pages', "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "url": SITE + path_of(t), "name": t['w']} for i, t in enumerate(linked)]}
    return page(path, title, desc, body, [('Home', '/'), ('Scene library', '/scenes/'), (f'{h["name"]} scenes', path)], active='/scenes/', extra_ld=[il]), title, desc, path

def index_page():
    path = '/scenes/'
    title = 'Scene Library for Shorts & Reels Editors | ShortForm AI'
    desc = f'{N_TITLES} titles and {N_SCENES:,} named scenes from movies, series, anime and games, browsable by collection with editing ideas for Shorts and Reels.'
    cards = ''
    for k, h in HUBS.items():
        m = [t for t in TITLES if k in hubs_of(t)]
        cards += f'<li><a class="lk" href="/scenes/{k}/"><b>{h["name"]} scenes</b><span>{len(m)} titles · {sum(len(t["sc"]) for t in m)} scenes</span></a></li>'
    in_hub = {t['w'] for t in TITLES if hubs_of(t)}
    rest = [t for t in PAGES if t['w'] not in in_hub]
    rest_html = ''.join(f'<li><a class="lk" href="{path_of(t)}"><b>{E(t["w"])}</b><span>{len(t["sc"])} scenes · {E(TYPE_LABEL.get(kind(t), kind(t)))}</span></a></li>' for t in rest)
    allp = ''.join(f'<li><a class="lk" href="{path_of(t)}"><b>{E(t["w"])}</b><span>{len(t["sc"])} scenes</span></a></li>' for t in sorted(PAGES, key=lambda t: t['w'].lower()))
    cats = collections.Counter(s['cat'] for t in TITLES for s in t['sc'])
    cat_list = ''.join(f'<li><b>{E(c)}</b>: {cats[c]} scenes. {E(CATS[c]["why"])}</li>' for c in sorted(cats, key=lambda c: (-cats[c], CAT_ORDER.index(c))))
    body = (f'<h1>Scene library for Shorts and Reels editors</h1><p class="sub">ShortForm AI\'s built-in library holds {N_TITLES} titles and {N_SCENES:,} named scenes from movies, '
            f'series, anime, animated films and games. Each scene is tagged with the kind of clip it makes, so you can pick a moment and plan the edit quickly. '
            f'Browse by collection below, or search everything in the Viral Scene Finder.</p>'
            + sec('Collections', f'<ul class="lk-grid">{cards}</ul>')
            + (sec('More films and franchises', f'<ul class="lk-grid">{rest_html}</ul>') if rest else '')
            + sec(f'All {len(PAGES)} title pages', f'<ul class="lk-grid">{allp}</ul>')
            + sec('The nine scene types', f'<div class="panel"><ul class="cols">{cat_list}</ul></div>')
            + sec('Search the whole library', cta(('/#scene', 'Open the Viral Scene Finder'), ('/viral-scene-finder/', 'How the Scene Finder works'))))
    return page(path, title, desc, body, [('Home', '/'), ('Scene library', path)], active='/scenes/'), title, desc, path

# ------------------------------------------------------------------ tool landing pages
def ex_scene():
    out = ''
    for e in EX['scene']:
        li = ''
        for i, x in enumerate(e['items']):
            src = f' <span class="mu">from {E(x["src"])}</span>' if x.get('src') else ''
            li += f'<li><b>{E(plain(x["name"]))}</b> <span class="cat">{E(x["cat"])}</span>{src}<br><span class="mu">{E(x["moment"])}</span></li>'
        out += f'<div class="panel"><p><b>Search:</b> “{E(e["q"])}”</p><ol class="ex">{li}</ol></div>'
    f = EX['scene'][0]['items'][0]
    out += f'<p class="sub">For the first result above, the app also suggests a hook ({E(f["hook"])}) and an editing concept ({E(f["edit"])}).</p>'
    return out

def tool_pages():
    hubstats = {k: [t for t in TITLES if k in hubs_of(t)] for k in HUBS}
    cat_dl = ''.join(f'<dt>{E(c)}</dt><dd>{E(CATS[c]["why"])}</dd>' for c in CAT_ORDER)
    hub_li = ''.join(f'<li><a href="/scenes/{k}/">{HUBS[k]["name"]}</a>: {len(v)} titles, {sum(len(t["sc"]) for t in v)} scenes</li>' for k, v in hubstats.items())
    first = PAGES[0]
    out = []
    # ---- Viral Scene Finder
    p = '/viral-scene-finder/'
    title = 'Viral Scene Finder: Find Movie, Series & Game Scenes | ShortForm AI'
    desc = f'Search {N_TITLES} movies, series, anime and games for {N_SCENES:,} named scenes that make strong Shorts and Reels edits, with hook and editing ideas.'
    body = ('<h1>Viral Scene Finder for video editors</h1>'
        f'<p class="sub">The Viral Scene Finder is the search tool at the heart of ShortForm AI. It is built for editors who make Shorts, Reels and fan edits and need to decide which moment to cut. '
        f'Type a title, a character, a scene name or a mood, and it returns named moments from a built-in library of {N_TITLES} titles and {N_SCENES:,} scenes, each with a category, a hook idea and an editing concept.</p>'
        + cta(('/#scene', 'Open the Viral Scene Finder'), ('/scenes/', 'Browse the scene library'))
        + sec('What you get for every scene', '<ul><li>A scene name and the moment it comes from, for example “Cave Breakout in the Mark I” from Iron Man (2008).</li>'
              '<li>One of nine scene types, such as Most Hype, Best Fight or Most Emotional.</li>'
              '<li>A suggested hook, an editing concept and the reaction that kind of scene usually gets.</li>'
              '<li>A recommended length and tip for the platform you chose: YouTube Shorts or Instagram Reels.</li>'
              '<li>A viral-potential estimate shown as four bars (hook, emotion, replay and editing). It is an estimate based on the scene type, not a prediction of views.</li>'
              '<li>A Copy summary button so you can paste the idea into your notes.</li></ul>')
        + sec('The nine scene types', f'<div class="panel"><dl class="defs">{cat_dl}</dl></div>')
        + sec('How to use it', '<ol><li>Choose YouTube, Instagram or Both with the platform switch at the top of the app.</li>'
              '<li>Open the Viral Scene Finder and start typing. Suggestions for titles, characters and scenes appear after two letters.</li>'
              '<li>Press Enter to search, or click a suggestion.</li><li>Read the scene cards, pick the moments that fit your channel and copy the summary.</li>'
              '<li>Take the scene into the <a href="/youtube-title-generator/">Title Generator</a>, <a href="/youtube-hashtag-generator/">Hashtag Generator</a> and <a href="/youtube-tags-generator/">YouTube Tags Generator</a> to finish the upload.</li></ol>')
        + sec('Ways to search', '<ul><li><b>By title:</b> “Breaking Bad”, “Squid Game” or “God of War”.</li><li><b>By character:</b> “Kratos”, “Joker” or “Iron Man” returns scenes across every film or game the character appears in.</li>'
              '<li><b>By scene name:</b> “red wedding” or “pencil trick”.</li><li><b>By mood:</b> “emotional”, “fight” or “funny” searches the whole library for that scene type.</li>'
              '<li><b>By franchise or platform:</b> “marvel”, “dc”, “playstation” or “hbo” shows a mix of scenes plus a Browse by film row of clickable titles.</li>'
              '<li><b>Combined:</b> “Batman Joker interrogation” puts the best matches from both characters first.</li><li><b>With typos:</b> “avegners” is corrected to “avengers”.</li></ul>')
        + sec('Real examples from the app', '<p class="sub">These results were produced by the app’s own search, not written by hand.</p>' + ex_scene())
        + sec('What is in the library', f'<p class="sub">At the time this page was built, the library held {N_TITLES} titles and {N_SCENES:,} scenes:</p><ul>{hub_li}</ul>'
              '<p class="sub">Every collection has a page you can browse without the app, starting at the <a href="/scenes/">scene library</a>.</p>')
        + sec('What it does not do', '<ul><li>It does not use a live AI model. It searches a built-in library of scenes and ranks matches with rule-based logic in your browser.</li>'
              '<li>It does not analyze your footage or give timestamps. It names the moment so you can find it in your own copy.</li>'
              '<li>It cannot guarantee that a scene will go viral. Results depend on your edit, your audience and timing.</li></ul>')
        + sec('Frequently asked questions', faq([
            ('Is the Viral Scene Finder powered by AI?', 'No. It searches a built-in library of scenes that ships with ShortForm AI and ranks matches with rule-based logic in your browser. No live AI model is called.'),
            ('How many scenes are in the library?', f'{N_SCENES:,} scenes across {N_TITLES} titles at the time this page was built, covering movies, series, anime, animated films and games.'),
            ('Does it give timestamps?', 'No. Each scene lists its name and the moment it comes from, so you can locate it in your own copy.'),
            ('Can it guarantee a scene will go viral?', 'No. The viral-potential figure is an estimate based on the scene type, not a prediction of views.'),
            ('Do I need an account?', 'No. There is no sign-up, and your history is saved only in your own browser.')]))
        + cta(('/#scene', 'Open the Viral Scene Finder'), ('/youtube-title-generator/', 'Title Generator')))
    out.append((p, title, desc, body, [('Home', '/'), ('Viral Scene Finder', p)]))

    # ---- Title generator
    p = '/youtube-title-generator/'
    T = EX['title']
    title = 'YouTube Shorts Title Generator for Editors | ShortForm AI'
    desc = 'Generate YouTube Shorts titles with the keyword up front inside the 100-character limit, plus short Instagram Reels caption hooks, in ten styles.'
    style_desc = {'curiosity': 'open-loop questions and “hidden detail” angles', 'hype': 'high-energy “never gets old” lines', 'emotional': 'lines for scenes that hit hard',
                  'funny': 'jokes, POV and out-of-context angles', 'dark': 'darker, more unsettling angles', 'simple': 'plain scene-and-title patterns',
                  'cinematic': 'film-edit wording such as “Frame by Frame”', 'story': 'behind-the-scene and “why it matters” angles',
                  'seo': 'YouTube-first patterns that put the movie or scene name up front (“Explained”, “Full Scene”)', 'hook': 'Instagram-first hooks such as “Wait for it…” and “POV:”'}
    styles = ''.join(f'<dt>{E(k if k not in ("seo", "hook") else {"seo": "SEO (YouTube)", "hook": "Hook (Instagram)"}[k])}</dt><dd>{E(style_desc.get(k, ""))}. Example pattern: “{E(TT[k][0])}”.</dd>' for k in TT if k in style_desc)
    yt = ''.join(f'<li>{E(x["txt"])}<br><span class="mu">{E(x["meta"])}</span></li>' for x in T['youtube'])
    ig = ''.join(f'<li>{E(x["txt"]).replace(chr(10), "<br>")}</li>' for x in T['instagram'][:3])
    body = ('<h1>YouTube Shorts title generator for editors</h1>'
        '<p class="sub">The Title Generator turns a short scene description into platform-ready titles. For YouTube it writes searchable titles that keep the movie, series or character name near the front and stay inside the 100-character limit. '
        'For Instagram it writes a short hook line plus a follow-up line, built to be seen before the “…more” cut-off.</p>'
        + cta(('/#title', 'Open the Title Generator'), ('/viral-scene-finder/', 'Find a scene first'))
        + sec('What it generates', '<ul><li><b>YouTube Shorts titles:</b> up to 100 characters, with the work name near the start when possible and an optional #Shorts at the end.</li>'
              '<li><b>Instagram caption hooks:</b> a hook line plus a call to action, such as “Save this for later”. Reels have no separate title, so the hook is the first line of the caption.</li>'
              '<li><b>Both platforms at once:</b> choose Both and you get a separate list for each.</li></ul>')
        + sec('Ten title styles', f'<div class="panel"><dl class="defs">{styles}</dl></div><p class="sub">Choose All to mix styles evenly, or pick one. SEO is shown only for YouTube and Hook only for Instagram.</p>')
        + sec('How to use it', '<ol><li>Pick the platform at the top of the app.</li><li>Describe your scene in a few words, for example “Cave Breakout”.</li>'
              '<li>Optionally add the movie, series or game name, such as “Iron Man”. This is what lets the generator put the keyword up front.</li>'
              '<li>Choose a style, or leave it on All, then generate.</li><li>Copy the titles you like. Each one shows its style and character count.</li></ol>'
              '<p class="sub">In Settings you can switch #Shorts on or off for YouTube titles and generate 10, 15 or 20 titles at a time.</p>')
        + sec('A real example', f'<p class="sub">Scene: “{E(T["d"])}”, work: “{E(T["work"])}”. Output from the app’s own generator:</p>'
              f'<div class="two"><div class="panel"><h3>YouTube</h3><ul class="ex">{yt}</ul></div><div class="panel"><h3>Instagram</h3><ul class="ex">{ig}</ul></div></div>')
        + sec('Tips for better titles', '<ul><li>Use a short, specific scene name instead of a whole sentence. “Cave Breakout” gives cleaner titles than a long description.</li>'
              '<li>Add the work name in the optional field so it can lead the title on YouTube.</li><li>Write a different title for each Short, even when the scenes come from the same film.</li>'
              '<li>Keep the most important words in the first half of the title, because long titles can be cut off in lists.</li></ul>')
        + sec('What it does not do', '<ul><li>It does not use a live AI model. Titles come from rule-based templates in your browser.</li>'
              '<li>If you upload a clip, only the file name is used. The video itself is not analyzed.</li><li>It cannot promise views or rankings. Treat the titles as starting points and edit them.</li></ul>')
        + sec('Frequently asked questions', faq([
            ('How long can a YouTube Shorts title be?', 'Up to 100 characters. The generator keeps YouTube titles inside that limit, including #Shorts when it is switched on.'),
            ('Do Instagram Reels have titles?', 'No. Reels use a caption, so the generator writes a hook line and a follow-up line instead of a title.'),
            ('Does it analyze my video?', 'No. If you upload a clip, only the file name is used.'),
            ('Is this AI?', 'No. It uses rule-based templates and a built-in library that run in your browser.')]))
        + cta(('/#title', 'Open the Title Generator'), ('/youtube-hashtag-generator/', 'Hashtag Generator')))
    out.append((p, title, desc, body, [('Home', '/'), ('Title Generator', p)]))

    # ---- Hashtag generator
    p = '/youtube-hashtag-generator/'
    H = EX['hash']
    title = 'YouTube Shorts Hashtag Generator: 3 Best or 15 | ShortForm AI'
    desc = 'Get the 3 best SEO hashtags or up to 15 relevant hashtags for YouTube Shorts and Instagram Reels, matched to your scene, franchise and niche.'
    gl = ''.join(f'<p><b>{E(l)}:</b> {tags_html(a)}</p>' for l, a in H['ytFull']['groups'])
    body = ('<h1>YouTube Shorts and Reels hashtag generator</h1>'
        '<p class="sub">The Hashtag Generator builds hashtags from your scene, the movie or game it comes from, the character and the kind of edit. You choose how many you want: the 3 best SEO hashtags, or a set of up to 15 relevant ones. '
        'It works for YouTube Shorts and Instagram Reels, and shows a recommended set for each platform.</p>'
        + cta(('/#hash', 'Open the Hashtag Generator'), ('/youtube-tags-generator/', 'YouTube Tags Generator'))
        + sec('Choose your hashtag set', '<ul><li><b>3 best SEO hashtags:</b> exactly 3 for YouTube, because YouTube shows the first three hashtags above the title. On Instagram the best set is 5, the range Instagram favors.</li>'
              '<li><b>Up to 15 hashtags:</b> a ranked set of 15, grouped by platform, franchise, character, scene, universe, edit style and niche. The first three are marked as the top picks.</li></ul>'
              '<p class="sub">The setting is remembered in your browser, and you can change the default in Settings.</p>')
        + sec('How YouTube treats hashtags', '<ul><li>The first three hashtags in the title or description appear above the video title.</li>'
              '<li>If a video has more than 15 hashtags, YouTube ignores all of them, so the generator never goes over 15.</li><li>Put them in the title or the first line of the description.</li></ul>')
        + sec('How Instagram treats them', '<ul><li>Instagram favors a few focused hashtags in the caption, roughly three to five.</li><li>A good mix is one broad tag, two niche tags and one or two tags for the specific scene.</li>'
              '<li>The Instagram list also adds editor-community tags such as #EditsOfInstagram and #CapCutEdit.</li></ul>')
        + sec('How to use it', '<ol><li>Pick YouTube, Instagram or Both.</li><li>Type the scene, movie or topic, for example “Batman Joker interrogation scene”.</li>'
              '<li>Choose 3 best or up to 15 hashtags and generate.</li><li>Copy the top picks, or copy all of them, and paste them into your title, description or caption.</li></ol>')
        + sec('A real example', f'<p class="sub">Search: “{E(H["q"])}”. Output from the app’s own generator.</p><div class="panel"><h3>YouTube, 3 best</h3><p>{tags_html(H["ytBest"]["top"])}</p><p class="mu">{E(H["ytBest"]["why"])}</p></div>'
              f'<div class="panel"><h3>Instagram, best 5</h3><p>{tags_html(H["igBest"]["top"])}</p></div><div class="panel"><h3>YouTube, 15 hashtags</h3>{gl}</div>')
        + sec('What it does not do', '<ul><li>It does not check how popular a hashtag is today or follow trends. Hashtags are built from your input and the library.</li>'
              '<li>It does not use a live AI model. It uses rule-based logic in your browser.</li><li>It cannot promise reach. Use the set as a starting point and keep only what is relevant to your Short.</li></ul>')
        + sec('Frequently asked questions', faq([
            ('How many hashtags should I use on YouTube Shorts?', 'Three is the number YouTube shows above the title. More than 15 and YouTube ignores all of them. The generator offers 3 or up to 15.'),
            ('How many hashtags should I use on Instagram Reels?', 'Instagram favors a few focused hashtags, around three to five. The best set for Instagram is 5.'),
            ('What is the difference between hashtags and tags?', 'Hashtags start with # and are shown to viewers. Tags are a hidden YouTube-only field, and Instagram has none. See the YouTube Tags Generator.'),
            ('Does it know which hashtags are trending?', 'No. It builds hashtags from your scene, the title and the library, not from live trend data.')]))
        + cta(('/#hash', 'Open the Hashtag Generator'), ('/youtube-title-generator/', 'Title Generator')))
    out.append((p, title, desc, body, [('Home', '/'), ('Hashtag Generator', p)]))

    # ---- Tags generator
    p = '/youtube-tags-generator/'
    K = EX['tags']
    title = 'YouTube Tags Generator for Shorts (SEO Keywords) | ShortForm AI'
    desc = 'Generate YouTube tags for Shorts: primary and secondary keywords, spelling variations and a description first line, within the 500-character limit.'
    body = ('<h1>YouTube tags generator for Shorts</h1>'
        '<p class="sub">The YouTube Tags Generator builds a keyword set for the hidden Tags field in YouTube Studio. It starts with an exact-match keyword for your scene, adds spelling and name variations and secondary keywords, '
        'and tracks the 500-character limit so the list always fits. It is a YouTube-only tool, because Instagram has no tags.</p>'
        + cta(('/#tags', 'Open the YouTube Tags Generator'), ('/youtube-hashtag-generator/', 'Hashtag Generator for Instagram'))
        + sec('What it gives you', '<ul><li><b>Primary keywords:</b> the exact scene keyword first, then a Shorts version and an edit version.</li>'
              '<li><b>Spelling and name variations:</b> versions with and without spaces or hyphens, the year when the title has one, and the character name.</li>'
              '<li><b>Secondary keywords:</b> a few broader phrases such as “best … scenes” and “… scene explained”.</li>'
              '<li><b>Likely search queries:</b> phrasings viewers might type.</li><li><b>SEO tag list:</b> the final comma-separated list with a live count out of 500 characters.</li>'
              '<li><b>Description first line:</b> a ready-to-paste opening line that repeats your main keyword.</li></ul>')
        + sec('Tags versus hashtags', '<p class="sub">Tags are hidden and only exist on YouTube. Hashtags start with # and are visible to viewers on YouTube and Instagram. '
              'YouTube’s own guidance describes tags as playing a small role in discovery, mainly helping when a name is often misspelled, so put your main keyword in the title and description first. '
              'Use the <a href="/youtube-hashtag-generator/">Hashtag Generator</a> for visible hashtags.</p>')
        + sec('How to use it', '<ol><li>Choose YouTube as the platform. On Instagram this tool is locked, and on Both it shows YouTube results only.</li>'
              '<li>Type the scene, movie or topic, for example “Iron Man 3 mandarin twist”.</li><li>Generate, then copy the tag list.</li>'
              '<li>In YouTube Studio, open your video, choose Show more and paste the list into Tags.</li><li>Copy the description first line into your description.</li></ol>')
        + sec('A real example', f'<p class="sub">Search: “{E(K["q"])}”. Output from the app’s own generator.</p>'
              f'<div class="panel"><p><b>Primary keywords:</b> {tags_html(K["primary"])}</p><p><b>Variations:</b> {tags_html(K["variations"])}</p>'
              f'<p><b>Tag list ({K["n"]}/500 characters):</b> {E(", ".join(K["tags"][:14]))}…</p><p><b>Description first line:</b> {E(K["desc"])}</p></div>')
        + sec('What it does not do', '<ul><li>It does not use a live AI model. Tags come from rule-based logic and the built-in library.</li><li>It cannot see real YouTube search data, so it does not know which keywords have the most searches.</li>'
              '<li>It cannot guarantee rankings. Keep only the tags that truly describe your video.</li></ul>')
        + sec('Frequently asked questions', faq([
            ('Does Instagram have tags?', 'No. Instagram has no tags field. Use hashtags and keywords in your caption instead.'),
            ('How long can YouTube tags be?', 'The total length of all tags can be up to 500 characters. The generator counts characters and stops before the limit.'),
            ('Where do I paste the tags?', 'In YouTube Studio, open the video, choose Show more and paste the list into the Tags box.'),
            ('Do tags still matter?', 'YouTube describes their role as small. Focus on the title, description and thumbnail first, and use tags mainly for spelling variations.')]))
        + cta(('/#tags', 'Open the YouTube Tags Generator'), ('/viral-scene-finder/', 'Viral Scene Finder')))
    out.append((p, title, desc, body, [('Home', '/'), ('YouTube Tags Generator', p)]))
    return out

# ------------------------------------------------------------------ CSS
CSS_EXTRA = '''
/* ---- static page additions (shared by every generated page) ---- */
a{color:inherit}
.hd .logo{text-decoration:none;color:var(--tx)}
.hd .open-app{padding:9px 16px;font-size:13px}
.hd nav a{white-space:nowrap;border:1px solid transparent;color:var(--mu);font:500 14px Inter,sans-serif;padding:8px 14px;border-radius:10px;text-decoration:none;transition:.2s}
.hd nav a:hover{color:var(--tx);background:var(--card)}
.hd nav a[aria-current=page]{color:#fff;background:color-mix(in srgb,var(--red) 14%,transparent);border-color:color-mix(in srgb,var(--red) 45%,transparent)}
.pg h1{margin-bottom:12px}
.pg h2{margin:38px 0 12px;font-size:24px}
.pg h3{margin:0 0 6px;font-size:17px;color:var(--tx)}
.pg p,.pg li,.pg dd{line-height:1.65}
.pg p,.pg li,.pg dd,.pg .sub{color:var(--mu)}
.pg b,.pg dt{color:var(--tx)}
.pg ul,.pg ol{padding-left:22px;margin:8px 0}
.pg li{margin:6px 0}
.pg main a,.pg .sub a,.pg li a:not(.lk),.pg dd a,.pg p a:not(.btn){color:var(--tx);text-decoration:none;border-bottom:1px solid color-mix(in srgb,var(--red) 55%,transparent)}
.pg a:hover{color:var(--red4)}
a.btn{display:inline-block;text-decoration:none;color:var(--on);border-bottom:0;margin:4px 6px 4px 0}
.pg a.btn,.pg a.btn:hover{color:var(--on);border-bottom:0}
.pg a.btn.ghost,.pg a.btn.ghost:hover{color:var(--tx)}
.pg .crumbs{display:block;max-width:none;padding:0;overflow:visible;font-size:13px;color:var(--mu);margin:0 0 14px;overflow-wrap:anywhere}
.crumbs a{color:var(--mu);text-decoration:none;border-bottom:1px solid var(--line)}
.crumbs a:hover{color:var(--tx)}
.glance{display:grid;grid-template-columns:max-content 1fr;gap:8px 18px;margin:0}
.glance dt{font-weight:600}.glance dd{margin:0;overflow-wrap:anywhere}
.defs{margin:0}.defs dt{font-weight:700;margin-top:12px}.defs dt:first-child{margin-top:0}.defs dd{margin:2px 0 0}
.pg .grid.scenes{list-style:none;padding:0;margin:0}
.sc h3{margin:2px 0 0}.sc p{margin:0}
.sc .tg{display:flex;gap:6px;flex-wrap:wrap}
.pg .lk-grid{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.lk-grid li{margin:0}
a.lk{display:flex;flex-direction:column;gap:3px;background:linear-gradient(160deg,var(--c2),var(--card));border:1px solid var(--line);border-radius:16px;padding:14px 16px;text-decoration:none;border-bottom:1px solid var(--line);height:100%;box-sizing:border-box}
a.lk:hover{border-color:color-mix(in srgb,var(--red) 55%,transparent)}
a.lk b{color:var(--tx)}a.lk span{color:var(--mu);font-size:13px}
.pg .rows{list-style:none;padding:0;margin:0}.rows li{border-bottom:1px solid var(--line);padding:12px 0;margin:0}.rows h3{margin:0 0 4px}.rows p{margin:0}
.pg .cols{columns:2 280px;column-gap:28px;list-style:none;padding:0;margin:0}.cols li{break-inside:avoid;margin:0 0 10px}
ul.ex,ol.ex{margin:6px 0;padding-left:20px}
.tag{display:inline-block;background:var(--c2);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font:500 13px Inter,sans-serif;margin:3px 6px 3px 0;color:var(--tx);overflow-wrap:anywhere}
.pg details{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 16px;margin:8px 0}
.pg summary{cursor:pointer;color:var(--tx);font-weight:600}
.pg details p{margin:8px 0 0}
.cta{display:flex;flex-wrap:wrap;gap:4px;align-items:center}
.pg .note{margin-top:14px}
.pg section{min-width:0}
@media(max-width:560px){.glance{grid-template-columns:1fr;gap:2px}.glance dd{margin-bottom:10px}.hd .open-app{display:none}.pg h2{font-size:21px}}
'''

def build_css():
    idx = (ROOT / 'index.html').read_text(encoding='utf-8')
    base = re.search(r'<style>(.*?)</style>', idx, re.S).group(1)
    css = base + CSS_EXTRA
    (ROOT / 'assets').mkdir(exist_ok=True)
    (ROOT / 'assets/pages.css').write_text(css, encoding='utf-8')
    CSS_HASH[0] = hashlib.md5(css.encode()).hexdigest()[:8]

# ------------------------------------------------------------------ home page footer links (the only change to index.html)
HOME_CSS_MARK = '/*seo-links*/'
HOME_CSS = HOME_CSS_MARK + '.seo-links{list-style:none;padding:0;margin:10px 0 0;display:flex;flex-wrap:wrap;gap:8px 18px}.seo-links li{margin:0}.seo .open{margin:10px 0 0}.seo .open a{font-weight:600}'
TOOL_LINKS = {'scene': '/viral-scene-finder/', 'title': '/youtube-title-generator/', 'hash': '/youtube-hashtag-generator/', 'tags': '/youtube-tags-generator/'}

def patch_home():
    f = ROOT / 'index.html'; s = f.read_text(encoding='utf-8')
    # 1) footer tool cards: the heading becomes a real link to the landing page; a second link still opens the tool in the app
    for tid, href in TOOL_LINKS.items():
        s = s.replace(f'<article><h3><a href="#{tid}" data-go="{tid}">', f'<article><h3><a href="{href}">')
        a = s.index(f'<article><h3><a href="{href}">'); b = s.index('</article>', a)
        if 'class="open"' not in s[a:b]:
            s = s[:b] + f'<p class="open"><a href="/#{tid}" data-go="{tid}">Open the tool →</a></p>' + s[b:]
    # 2) scene library links (regenerated between markers on every build)
    top = sorted(PAGES, key=lambda t: (-len(t['sc']), t['w']))[:12]
    block = ('<!--lib-links--><h2>Browse the scene library</h2><p>The app searches ' + f'{N_TITLES} titles and {N_SCENES:,} scenes. You can also browse them here by collection, and open a title page to see every catalogued scene with its category and editing ideas.</p>'
             '<ul class="seo-links"><li><a href="/scenes/">Scene library</a></li>' + ''.join(f'<li><a href="/scenes/{k}/">{h["name"]} scenes</a></li>' for k, h in HUBS.items()) + '</ul>'
             '<p>Title pages with the most scenes:</p><ul class="seo-links">' + ''.join(f'<li><a href="{path_of(t)}">{E(t["w"])}</a></li>' for t in top) + '</ul><!--/lib-links-->')
    if '<!--lib-links-->' in s:
        s = re.sub(r'<!--lib-links-->.*?<!--/lib-links-->', lambda m: block, s, flags=re.S)
    else:
        assert s.count('<h2>How it works</h2>') == 1
        s = s.replace('<h2>How it works</h2>', block + '\n<h2>How it works</h2>')
    if HOME_CSS_MARK not in s:
        assert s.count('</style>') == 1
        s = s.replace('</style>', HOME_CSS + '\n</style>')
    f.write_text(s, encoding='utf-8')

# ------------------------------------------------------------------ sitemap, vercel config, run
def write_sitemap(urls):
    rows = ''.join(f'  <url>\n    <loc>{SITE}{p}</loc>\n    <lastmod>{TODAY}</lastmod>\n  </url>\n' for p in urls)
    (ROOT / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + rows + '</urlset>\n', encoding='utf-8')

VERCEL = {
    "cleanUrls": True, "trailingSlash": True,
    "redirects": [{"source": "/ShortForm_AI.html", "destination": "/", "permanent": True}],
    "headers": [
        {"source": "/(.*)", "headers": [{"key": "X-Content-Type-Options", "value": "nosniff"}, {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"}]},
        {"source": "/assets/(.*)", "headers": [{"key": "Cache-Control", "value": "public, max-age=31536000, immutable"}]},
        {"source": "/(data|scripts)/(.*)", "headers": [{"key": "X-Robots-Tag", "value": "noindex"}]}]}

def main():
    for d in ('scenes', 'viral-scene-finder', 'youtube-title-generator', 'youtube-hashtag-generator', 'youtube-tags-generator'):
        shutil.rmtree(ROOT / d, ignore_errors=True)
    build_css()
    urls = ['/']; report = []
    for p, title, desc, body, crumbs in tool_pages():
        write(p, page(p, title, desc, body, crumbs)); urls.append(p); report.append((p, title, desc))
    html_, ti, de, pa = index_page(); write(pa, html_); urls.append(pa); report.append((pa, ti, de))
    for k in HUBS:
        html_, ti, de, pa = hub_page(k); write(pa, html_); urls.append(pa); report.append((pa, ti, de))
    for t in PAGES:
        html_, ti, de = title_page(t); write(path_of(t), html_); urls.append(path_of(t)); report.append((path_of(t), ti, de))
    patch_home()
    write_sitemap(urls)
    (ROOT / 'vercel.json').write_text(json.dumps(VERCEL, indent=2) + '\n', encoding='utf-8')
    json.dump({'pages': [{'title': t['w'], 'scenes': len(t['sc']), 'url': path_of(t)} for t in PAGES], 'skipped_overlap': SKIPPED, 'urls': urls},
              open(ROOT / 'data/build_report.json', 'w'), indent=1)
    print(f'built {len(urls)} URLs: {len(PAGES)} title pages, {len(HUBS)} collection pages, 1 library index, 4 tool pages, homepage')
    print('skipped (covered by a character page):', SKIPPED)

if __name__ == '__main__':
    main()
