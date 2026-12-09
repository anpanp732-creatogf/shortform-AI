"""Runs the app's own engines (in a headless browser) and stores real example outputs for the tool landing pages.
Usage: python3 scripts/capture_examples.py [index.html] [out.json]   (requires: pip install playwright && playwright install chromium)"""
import json, sys, pathlib
from playwright.sync_api import sync_playwright
src = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'index.html').resolve()
out = sys.argv[2] if len(sys.argv) > 2 else 'data/examples.json'
JS = """() => {
  const o = {};
  const pick = (q, n) => { const L = engine.scene({q, plat:'youtube', v:0}); return {q, items:L.slice(0,n).map(x => ({name:x.name, cat:x.cat, moment:x.moment, src:x.src||'', hook:x.hook, edit:x.edit}))}; };
  o.scene = [pick('Joker stairs dance', 4), pick('emotional', 3), pick('playstation', 3)];
  const T = (d, work, plat) => engine.title({d, work, style:'all', plat, v:0, file:null})[0].items.slice(0,5).map(t => ({txt:t.txt, meta:t.meta}));
  o.title = {d:'Cave Breakout', work:'Iron Man', youtube:T('Cave Breakout','Iron Man','youtube'), instagram:T('Cave Breakout','Iron Man','instagram')};
  const H = (q, plat, hc) => { const g = engine.hash({q, plat, hc, v:0})[0]; return {top:g.top, why:g.why, all:g.all, groups:g.groups}; };
  o.hash = {q:'Batman Joker interrogation', ytBest:H('Batman Joker interrogation','youtube','best'), ytFull:H('Batman Joker interrogation','youtube','full'), igBest:H('Batman Joker interrogation','instagram','best')};
  const K = engine.tags({q:'Iron Man 3 mandarin twist', plat:'youtube', v:0});
  o.tags = {q:'Iron Man 3 mandarin twist', primary:K.primary, variations:K.variations, secondary:K.secondary, queries:K.queries, tags:K.tags, n:K.n, desc:K.desc};
  return o;
}"""
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.goto(src.as_uri()); pg.wait_for_timeout(500)
    data = pg.evaluate(JS); b.close()
json.dump(data, open(out, 'w'), indent=1, ensure_ascii=False)
print('captured examples ->', out)
