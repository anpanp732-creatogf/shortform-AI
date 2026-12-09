# ShortForm AI: static SEO pages

The app (`index.html`) is unchanged except for the footer links. Everything else here is static HTML generated from the app's own library.

## Regenerate after editing the scene library in index.html
```bash
node scripts/export_library.js index.html data/library.json     # reads the KB straight from the app
python3 scripts/capture_examples.py index.html data/examples.json  # optional: refresh the real tool examples (needs playwright)
python3 scripts/build_pages.py                                  # rebuilds pages, assets/pages.css, sitemap.xml, vercel.json and the footer links
python3 scripts/verify_site.py --original-robots <old robots.txt>   # local checks (needs beautifulsoup4, lxml, playwright)
```
`data/classification.json` only labels the 17 library entries that have no type field (for example Naruto = Anime) so they land in the right collection. It never changes the app or the scene data.

## Which titles get a page
Every title with at least 6 catalogued scenes, plus the first four 5-scene titles of the anime and game collections so those collections link to full pages. A film page is skipped when a selected character page already contains at least 75% of its scenes. Change the thresholds in `select_pages()` in `scripts/build_pages.py`.

## Deploy (do the preview first)
1. Copy this folder's contents into the repo root (keep `index.html` at the root) and push to a branch. Vercel builds a Preview deployment.
2. On the Preview URL check: `curl -I <preview>/robots.txt` and `/sitemap.xml` return 200 (not a redirect), `curl -I <preview>/scenes/iron-man` returns a redirect to `/scenes/iron-man/`, and `/scenes/iron-man/` returns 200. If a file URL such as `/robots.txt` ever redirects, remove the `"trailingSlash": true` line from `vercel.json`.
3. Merge to production, then in Google Search Console resubmit `sitemap.xml` and use URL Inspection to request indexing for the homepage and a few new pages.

`scripts/` and `data/` are served by Vercel too; `vercel.json` marks them `X-Robots-Tag: noindex`.
