"""Give every page the same cache-busting version for styles.css and script.js as the homepage
(e.g. styles.css?v=mobile-nav21), so returning visitors get the current files.
To release a CSS/JS change, edit the ?v= value in dist/index.html; the next build copies it everywhere."""
from pathlib import Path
import re
OUT = Path(__file__).resolve().parents[1] / 'dist'
home = (OUT / 'index.html').read_text(encoding='utf-8')
changed = 0
for name in ('styles.css', 'script.js'):
    m = re.search(r'["/]' + re.escape(name) + r'(\?v=[^"]*)"', home)
    version = m[1] if m else ''
    pattern = re.compile(r'((?:href|src)="(?:\.\./)*)' + re.escape(name) + r'(?:\?v=[^"]*)?"')
    for page in OUT.rglob('*.html'):
        s = page.read_text(encoding='utf-8')
        t = pattern.sub(lambda m: m[1] + name + version + '"', s)
        if t != s:
            page.write_text(t, encoding='utf-8'); changed += 1
print(f'Asset versions synced ({changed} updates).')
