"""Final build check. Exits with an error, so nothing is committed or deployed, if:

- any page in dist/ links to a local file that does not exist,
- a publication marked Draft has a page, a listing card or a data entry in dist/,
- anything exists under dist/record-drafts/.

It also warns (without failing) about uploads over the practical size limit.
"""
from pathlib import Path
from urllib.parse import urlsplit, unquote, quote
import json, os, re, sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'dist'
UPLOADS = ROOT / 'uploads'
LIMIT_MB = 3
IN_ACTIONS = os.environ.get('GITHUB_ACTIONS') == 'true'
errors, warnings = [], []


def local_target(page, ref):
    """Return the file a relative link points at, or None for external links and anchors."""
    ref = ref.strip()
    if not ref or ref.startswith(('#', '//')):
        return None
    parts = urlsplit(ref)
    if parts.scheme or parts.netloc:
        return None
    path = unquote(parts.path)
    target = (OUT / path.lstrip('/')) if path.startswith('/') else (page.parent / path)
    if path.endswith('/') or target.is_dir():
        target = target / 'index.html'
    return target


# 1. Every local href/src in every page must exist.
for page in sorted(OUT.rglob('*.html')):
    html = page.read_text(encoding='utf-8')
    for ref in re.findall(r'''\s(?:href|src)\s*=\s*["']([^"']*)["']''', html):
        target = local_target(page, ref.replace('&amp;', '&'))
        if target is not None and not target.exists():
            errors.append(f'{page.relative_to(OUT)} links to a missing file: {ref}')

# 2. Drafts must not appear anywhere on the site.
published = set()
for f in sorted((ROOT / 'content/publications').glob('*.json')):
    r = json.loads(f.read_text(encoding='utf-8'))
    if not r.get('draft'):
        published.add(r.get('slug', ''))
for f in sorted((ROOT / 'content/publications').glob('*.json')):
    r = json.loads(f.read_text(encoding='utf-8'))
    slug = r.get('slug', '')
    if not r.get('draft') or not slug or slug in published:
        continue
    for folder in (OUT / 'publications' / slug, OUT / 'ar/publications' / slug):
        if folder.exists():
            errors.append(f'Draft "{slug}" has a page at {folder.relative_to(OUT)}')
    needles = (f'publications/{slug}/', f'publications/{quote(slug, safe="")}/', f'"slug": "{slug}"')
    for page in list(OUT.rglob('*.html')) + list(OUT.rglob('*.json')):
        text = page.read_text(encoding='utf-8')
        if any(n in text for n in needles):
            errors.append(f'Draft "{slug}" is mentioned in {page.relative_to(OUT)}')

# 3. The Parliamentary Record draft queue must never be in the deployed folder.
if (OUT / 'record-drafts').exists():
    errors.append('dist/record-drafts/ exists. Draft previews belong in record-workflow/preview/.')

# 4. Size warnings for uploads (GitHub and the CMS get unreliable above a few MB).
if UPLOADS.exists():
    for f in sorted(UPLOADS.rglob('*')):
        if f.is_file() and f.stat().st_size > LIMIT_MB * 1024 * 1024:
            warnings.append(f'{f.relative_to(ROOT)} is {f.stat().st_size / 1048576:.1f} MB, over the ~{LIMIT_MB} MB guideline. '
                            'Compress it (images: export as JPEG under 1 MB; PDFs: "Reduce file size") and upload again.')

for w in warnings:
    print(f'::warning::{w}' if IN_ACTIONS else f'WARNING: {w}')
summary = os.environ.get('GITHUB_STEP_SUMMARY')
if summary:
    with open(summary, 'a', encoding='utf-8') as s:
        s.write('## Site check\n\n')
        s.write(''.join(f'- ❌ {x}\n' for x in errors) or '- ✅ No missing links, no drafts on the site, no record-drafts folder.\n')
        s.write(''.join(f'- ⚠️ {x}\n' for x in warnings))
if errors:
    for x in errors:
        print(f'::error::{x}' if IN_ACTIONS else f'ERROR: {x}')
    sys.exit(f'Site check failed with {len(errors)} problem(s). Nothing will be committed.')
print(f'Site check passed ({len(warnings)} size warning(s)).')
