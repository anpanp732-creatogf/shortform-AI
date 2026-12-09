// Exports the scene library from the app (index.html) to data/library.json without changing the app.
// Usage: node scripts/export_library.js [path/to/index.html] [out.json]
const fs = require('fs');
const src = fs.readFileSync(process.argv[2] || 'index.html', 'utf8');
const out = process.argv[3] || 'data/library.json';
const grab = (start, end) => {
  const a = src.indexOf(start); const b = src.indexOf(end, a);
  if (a < 0 || b < 0) throw new Error('markers not found: ' + start);
  return src.slice(a, b);
};
const KB = new Function(grab('const KB=[', '];\nconst GEN=') + '];\nreturn KB;')();
const CAT = new Function(grab('const CAT={', '};\n') + '};\nreturn CAT;')();
const TT = (() => { try { return new Function(grab('const TT={', 'const EM=') + '\nreturn TT;')(); } catch (e) { return {}; } })();
const lib = KB.map(k => ({ w: k.w, c: k.c, ty: k.ty || 'Other', tags: k.tags || [], ap: k.ap || [], sc: k.sc.map(([name, moment, cat]) => ({ name, moment, cat })) }));
const cats = {}; Object.entries(CAT).forEach(([k, v]) => cats[k] = { why: v[0], hook: v[1], edit: v[2], react: v[3] });
fs.writeFileSync(out, JSON.stringify({ titles: lib, categories: cats, titleStyles: Object.keys(TT), titleTemplates: TT }, null, 1));
console.log('exported', lib.length, 'titles,', lib.reduce((n, t) => n + t.sc.length, 0), 'scenes,', Object.keys(cats).length, 'categories,', Object.keys(TT).length, 'title styles');
