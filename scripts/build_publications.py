from shared_layout import footer as shared_footer
"""Build every publication page, the publications listing, the homepage block and the
public data file together, from content/publications/*.json (edited in Pages CMS).

Because all of these are written in one run, and the build stops before writing anything
if a publication is invalid, a listing can never link to a page that does not exist.

- Publications with "draft": true are left out entirely.
- Article bodies are Markdown (from the CMS rich-text editor) or an uploaded .docx; both are
  converted to HTML with pandoc, so footnotes work the same way in either.
- Files uploaded through the CMS (uploads/...) are copied to fixed, URL-safe addresses
  under dist/assets/publications/<slug>/. Older files under dist/assets/ keep their names.
"""
import hashlib, json, re, shutil, subprocess, sys, tempfile, unicodedata
from datetime import datetime
from html import escape, unescape
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'dist'
CONTENT = ROOT / 'content/publications'
UPLOADS = ROOT / 'uploads'
SAFE_ASSETS = 'assets/publications'

TYPES = {
    'commentary': ('Commentary', 'تعليق'),
    'memo': ('Memo', 'مذكرة'),
    'policy-paper': ('Policy Paper', 'ورقة سياسات'),
    'policy-analysis': ('Policy Analysis', 'تحليل سياساتي'),
}
OWN_SOURCES = {'', 'Syria Civic', 'NSLS'}
SLUG = re.compile(r"(?:[a-z0-9]+(?:-[a-z0-9]+)*|people's-assembly-government-accountability)")
problems = []


def e(v):
    return escape(str(v or ''), quote=True)


# ---------------------------------------------------------------- loading and checks

def load():
    records = []
    for f in sorted(CONTENT.glob('*.json')):
        try:
            r = json.loads(f.read_text(encoding='utf-8'))
        except ValueError as err:
            problems.append(f'{f.name}: not valid JSON ({err})')
            continue
        r['_file'] = f.name
        for lang in ('en', 'ar'):
            r[lang] = r.get(lang) or {}
        if r.get('draft'):
            print(f'Skipping draft: {f.name}')
            continue
        validate(r)
        records.append(r)
    slugs = [r.get('slug') for r in records]
    for s in {s for s in slugs if slugs.count(s) > 1}:
        problems.append(f'Two published publications use the slug "{s}"')
    return records


def source_file(value):
    """Where a stored file path lives in the repo, or None for web addresses."""
    value = (value or '').strip()
    if not value or re.match(r'https?://', value):
        return None
    if value.lstrip('/').startswith('uploads/'):
        return UPLOADS / value.lstrip('/')[len('uploads/'):]
    return OUT / value.lstrip('/')


def validate(r):
    f = r['_file']
    if not SLUG.fullmatch(r.get('slug') or ''):
        problems.append(f'{f}: slug "{r.get("slug")}" must be lowercase letters, numbers and hyphens')
    if r.get('type') not in TYPES:
        problems.append(f'{f}: unknown type "{r.get("type")}"')
    try:
        datetime.strptime(str(r.get('date')), '%Y-%m-%d')
    except ValueError:
        problems.append(f'{f}: date "{r.get("date")}" must look like 2026-11-28')
    if not r['en'].get('title'):
        problems.append(f'{f}: the English title is empty')
    if not (r.get('image') or '').strip():
        problems.append(f'{f}: an image is required (it is shown on the homepage and the publications page)')
    for label, value in [('image', r.get('image'))] + [(f'{l} {k}', r[l].get(k)) for l in ('en', 'ar') for k in ('pdf', 'docx')]:
        path = source_file(value)
        if path is not None and not path.is_file():
            problems.append(f'{f}: {label} file not found: {value}')


# ---------------------------------------------------------------- uploads

def safe_name(text):
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')


def publish_file(value, slug, role):
    """Return the site path (from dist/, URL-encoded) to link to for a stored file value."""
    value = (value or '').strip()
    if not value or re.match(r'https?://', value):
        return value
    src = source_file(value)
    if not value.lstrip('/').startswith('uploads/'):
        return quote(value.lstrip('/'), safe='/')          # older file already in dist/: keep its name
    ext = src.suffix.lower()
    name = f'{safe_name(slug)}-{role}{ext}'
    dest = OUT / SAFE_ASSETS / safe_name(slug) / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return f'{SAFE_ASSETS}/{safe_name(slug)}/{name}'


# ---------------------------------------------------------------- article bodies

def pandoc(args, data=None, cwd=None):
    try:
        run = subprocess.run(['pandoc', '--wrap=none', '-t', 'html5', *args], input=data, cwd=cwd,
                             capture_output=True, check=True)
    except FileNotFoundError:
        sys.exit('pandoc is not installed. The GitHub workflow installs it; locally see https://pandoc.org/installing.html')
    except subprocess.CalledProcessError as err:
        raise ValueError(err.stderr.decode(errors='replace').strip())
    return run.stdout.decode('utf-8')


def plain_text(fragment):
    return ' '.join(unescape(re.sub(r'<[^>]+>', ' ', fragment)).split())


def drop_repeated_title(html, title):
    """Drop the body's first paragraph (or heading) if its text is exactly the article's title:
    the page already shows the title above the article."""
    first = re.match(r'\s*<(p|h[1-6])\b[^>]*>(.*?)</\1>\s*', html, re.S)
    if first and title and plain_text(first[2]) == ' '.join(title.split()):
        return html[first.end():]
    return html


def convert(r, lang, prefix):
    """Turn the body (or the uploaded .docx, which wins) into HTML."""
    t, slug = r[lang], r['slug']
    with tempfile.TemporaryDirectory() as tmp:
        if t.get('docx'):
            args, data = ['-f', 'docx', '--extract-media=.', str(source_file(t['docx']))], None
        else:
            args, data = ['-f', 'gfm+footnotes'], (t.get('body') or '').encode('utf-8')
        html = drop_repeated_title(pandoc(args, data, tmp), t.get('title'))
        if '<h1' in html:                                     # the page title is the only <h1>
            html = drop_repeated_title(pandoc(['--shift-heading-level-by=1', *args], data, tmp), t.get('title'))
        # Images inside a .docx are copied next to the article with safe names.
        media = Path(tmp) / 'media'
        for img in sorted(media.rglob('*')) if media.exists() else []:
            rel = img.relative_to(tmp).as_posix()
            digest = hashlib.sha1(img.read_bytes()).hexdigest()[:8]
            name = f'{lang}-{safe_name(img.stem)}-{digest}{img.suffix.lower()}'
            dest = OUT / SAFE_ASSETS / safe_name(slug) / 'media' / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(img, dest)
            html = html.replace(f'src="{rel}"', f'src="{prefix}{SAFE_ASSETS}/{safe_name(slug)}/media/{name}"')
    # Images inserted through the rich-text editor point at /uploads/...: copy them too.
    def body_image(m):
        src = source_file(m[1])
        if src is None or not src.is_file():
            problems.append(f'{r["_file"]}: {lang} body image not found: {m[1]}')
            return m[0]
        digest = hashlib.sha1(src.read_bytes()).hexdigest()[:8]
        name = f'{lang}-{safe_name(src.stem)}-{digest}{src.suffix.lower()}'
        dest = OUT / SAFE_ASSETS / safe_name(slug) / 'media' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        return f'src="{prefix}{SAFE_ASSETS}/{safe_name(slug)}/media/{name}"'
    html = re.sub(r'src="(/?uploads/[^"]+)"', body_image, html)
    # Same look as the imported NSLS articles: paragraphs pick their own direction,
    # outside links open in a new tab.
    html = re.sub(r'<p>', '<p dir="auto">', html)
    html = re.sub(r'<a href="(https?://[^"]+)"(?![^>]*target=)', r'<a href="\1" target="_blank" rel="noopener"', html)
    # Footnotes: a "Notes" heading instead of pandoc's plain rule.
    html = re.sub(r'(<section[^>]*class="footnotes[^"]*"[^>]*>)\s*<hr\s*/?>',
                  lambda m: m[1] + f'<h2 class="footnotes-title">{"الهوامش" if lang == "ar" else "Notes"}</h2>', html)
    return html.strip()


# ---------------------------------------------------------------- page helpers

def has_page(r, lang):
    t = r[lang]
    return bool(t.get('title')) and (lang == 'en' or bool(t.get('body') or t.get('docx')))


def url(r, lang='en'):
    return ('ar/' if lang == 'ar' else '') + 'publications/' + quote(r['slug'], safe='') + '/index.html'


def label(r, lang='en'):
    return TYPES[r['type']][1 if lang == 'ar' else 0]


def publisher(r):
    return 'Syria Civic' if r.get('source', '') in OWN_SOURCES else r['source']


def date(r):
    d = datetime.strptime(r['date'], '%Y-%m-%d')
    return d.strftime('%B %Y') if r.get('monthOnly') else f'{d.day} {d.strftime("%B %Y")}'


def iso(r):
    return r['date'][:7] if r.get('monthOnly') else r['date']


def short_title(r):
    t = r['en']
    return t.get('homepageTitle') or t['title'].split(':')[0]


def fit(r):
    return ' style="object-fit:contain;background:#fff"' if r.get('imageFit') else ''


def shell(title, body, prefix='', lang='en'):
    home = (OUT / 'index.html').read_text(encoding='utf-8')
    header = home[home.index('  <div id="top">'):home.index('  <main id="main">')]
    header = header.replace('<h1 class="masthead-title">', '<div class="masthead-title">').replace('</h1>', '</div>')
    header = re.sub(r'href="#([^"]*)"', lambda m: 'href="' + prefix + 'index.html#' + m.group(1) + '"', header)
    for name in ('publications.html', 'about.html', 'parliamentary-record.html', 'civic-futures.html', 'sada-house.html', 'donate.html'):
        header = header.replace(f'href="{name}"', f'href="{prefix}{name}"')
    return f'''<!doctype html><html lang="{lang}" dir="{'rtl' if lang == 'ar' else 'ltr'}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} — Syria Civic</title><link href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;500;600;900&amp;family=Source+Serif+4:opsz,wght@8..60,400;600&amp;display=swap" rel="stylesheet"><link rel="stylesheet" href="{prefix}styles.css"><link rel="stylesheet" href="{prefix}editorial.css"><link rel="icon" type="image/png" href="{prefix}assets/favicon.png"></head><body>{header}{body}{shared_footer(prefix)}<script src="{prefix}script.js"></script></body></html>'''


def article(r, lang):
    t = r[lang]
    prefix = '../../../' if lang == 'ar' else '../../'
    image = r['_image']
    image = image if image.startswith('http') else prefix + image
    # Remote image proxies are kept in the data but not loaded as covers.
    photo = '' if not r['_image'] or 'api.microlink.io' in image else f'<figure class="article-image"><img src="{e(image)}" alt="{e(t.get("imageAlt", ""))}"></figure>'
    pdf = r['_pdf'].get(lang) or r['_pdf'].get('en')
    action = ''
    if pdf:
        action = f'<p class="publication-action"><a href="{prefix}{pdf}">{"Read the full paper (PDF)" if lang == "en" else "قراءة البحث (PDF)"} →</a></p>'
    if r.get('url'):
        action = f'<p class="publication-action"><a href="{e(r["url"])}">Read the full article at {e(r["source"])} ↗</a></p>'
    note = 'Published by Syria Civic.' if r.get('source', '') in OWN_SOURCES else 'Originally published by ' + r['source'] + '. Read the full article at the publisher’s website.'
    other = 'ar' if lang == 'en' else 'en'
    switch = f'<p><a href="{prefix}{url(r, other)}" lang="{other}">{"English" if other == "en" else "العربية"}</a></p>' if has_page(r, other) else ''
    read = f' · {e(t["readTime"])}' if t.get('readTime') else ''
    body = (f'''<main><header class="article-heading"><p class="eyebrow">{e(label(r, lang))}</p><h1>{e(t['title'])}</h1><p class="dek">{e(t.get('description', ''))}</p>'''
            f'''<div class="byline"><strong class="article-author">{e(t.get('author') or publisher(r))}</strong><small><time datetime="{iso(r)}">{date(r)}</time>{read}</small></div>{switch}</header>'''
            f'''{photo}<div class="reading-column">{action}<div class="article-body">{r['_html'][lang]}</div><div class="author-note">{e(note)}<p><a href="{prefix}publications.html">All publications →</a></p></div></div></main>''')
    target = OUT / ('ar/' if lang == 'ar' else '') / 'publications' / r['slug'] / 'index.html'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(shell(t['title'], body, prefix, lang), encoding='utf-8')


def card_image(r):
    im = r['_image']
    return '' if not im or 'api.microlink.io' in im else f'<a href="{url(r)}" tabindex="-1" aria-hidden="true"><img loading="lazy" src="{e(im)}"{fit(r)} alt=""></a>'


def homecard(r, lead=False):
    t = r['en']
    return (f'''<article class="{'news-lead' if lead else 'news-card'}"><a class="news-image" href="{url(r)}" aria-label="{e(t['title'])}"><img src="{e(r['_image'])}" alt="{e(t.get('imageAlt', ''))}"{fit(r)}></a>'''
            f'''<p class="story-category">{e(label(r))}</p><h3><a href="{url(r)}">{e(short_title(r))}</a></h3>'''
            f'''<p class="story-meta">{('<span>' + e(t.get('author', '')) + '</span>') if lead else ''}<time datetime="{iso(r)}">{date(r)}</time></p></article>''')


# ---------------------------------------------------------------- build

def main():
    records = load()
    if problems:
        sys.exit('Publications not built:\n- ' + '\n- '.join(problems))
    # Newest first; anything marked Featured goes ahead of the rest (newest featured first).
    records.sort(key=lambda r: (r['date'], r['slug']), reverse=True)
    records.sort(key=lambda r: not r.get('featured'))

    # Everything below is generated, so stale pages (including un-published ones) are removed.
    for folder in (OUT / 'publications', OUT / 'ar/publications', OUT / SAFE_ASSETS):
        shutil.rmtree(folder, ignore_errors=True)

    for r in records:
        r['_image'] = publish_file(r.get('image'), r['slug'], 'image')
        r['_pdf'] = {l: publish_file(r[l].get('pdf'), r['slug'], l) for l in ('en', 'ar')}
        r['_html'] = {}
        for lang in ('en', 'ar'):
            if has_page(r, lang):
                try:
                    r['_html'][lang] = convert(r, lang, '../../../' if lang == 'ar' else '../../')
                    if r.get('url'):
                        more = 'اقرأ المزيد على' if lang == 'ar' else 'Read more at'
                        r['_html'][lang] += f'<p><a class="button primary" href="{e(r["url"])}" target="_blank" rel="noopener">{more} {e(r["source"])}</a></p>'
                except ValueError as err:
                    problems.append(f'{r["_file"]}: could not convert the {lang} body: {err}')
    if problems:
        sys.exit('Publications not built:\n- ' + '\n- '.join(problems))
    pages = 0
    for r in records:
        for lang in ('en', 'ar'):
            if has_page(r, lang):
                article(r, lang)
                pages += 1

    # Listing page.
    cards = []
    for r in records:
        t = r['en']
        search = ' '.join([t['title'], t.get('author', ''), t.get('description', ''), *t.get('topics', [])]).lower()
        cards.append(f'''<article class="archive-card" data-kind="{e(label(r))}" data-search="{e(search)}">{card_image(r)}<p class="eyebrow">{e(label(r))}</p><h2><a href="{url(r)}">{e(t['title'])}</a></h2><p>{e(t.get('description', ''))}</p><p class="archive-meta">{e(t.get('author') or publisher(r))} · {date(r)}</p></article>''')
    filters = ''.join(f'<option>{e(x)}</option>' for x in sorted({label(r) for r in records}))
    lead, lt = records[0], records[0]['en']
    count = f'{len(records)} publication' + ('' if len(records) == 1 else 's')
    body = f'''<main class="archive ideas-initiative"><header class="initiative-intro"><p class="eyebrow">Syria Civic</p><h1>Our Ideas Initiative</h1><!-- Initiative messaging to be supplied by Syria Civic. --><p class="initiative-deck">New perspectives on Syria’s public life.</p><a class="initiative-jump" href="#explore-ideas">Explore the ideas ↓</a></header><section class="initiative-feature" aria-labelledby="featured-idea"><a class="initiative-photo" href="{url(lead)}" aria-label="{e(lt['title'])}"><img src="{e(lead['_image'])}"{fit(lead)} alt="{e(lt.get('imageAlt', ''))}"></a><div class="initiative-feature-copy"><p class="eyebrow">In focus · {e(label(lead))}</p><h2 id="featured-idea"><a href="{url(lead)}">{e(short_title(lead))}</a></h2><p class="archive-meta">{e(lt.get('author') or publisher(lead))}<br>{date(lead)}</p><a class="initiative-jump" href="{url(lead)}">Read the piece →</a></div></section><section id="explore-ideas" aria-labelledby="explore-title"><div class="initiative-section-heading"><h2 id="explore-title">Ideas to explore</h2><p>Essays, research, and policy proposals</p></div><details class="initiative-search"><summary>Find a piece</summary><div class="archive-controls"><label>Search publications<input id="search" type="search" placeholder="Title, author, or topic"></label><label>Publication type<select id="kind"><option value="">All publications</option>{filters}</select></label></div><p id="results" role="status">{count}</p></details><div class="archive-grid">{''.join(cards)}</div><p id="empty" hidden>No publications match your search.</p></section></main><script src="archive.js"></script>'''
    (OUT / 'publications.html').write_text(shell('Our Ideas Initiative', body), encoding='utf-8')

    # Homepage block: the lead plus four cards, in the same slots as before.
    if len(records) < 5:
        sys.exit('The homepage needs at least five published publications.')
    home = (OUT / 'index.html').read_text(encoding='utf-8')
    start = home.index('<div class="news-frontpage">')
    end = home.index('    </section>', start)
    block = ('<div class="news-frontpage">' + homecard(records[0], True)
             + '<div class="news-side news-left">' + homecard(records[1]) + homecard(records[4]) + '</div>'
             + '<div class="news-side news-right">' + homecard(records[2]) + homecard(records[3]) + '</div></div>\n')
    home = home[:start] + block + home[end:]
    home = home.replace('href="#latest">Publications', 'href="publications.html">Publications').replace('class="ideas-explore" href="#latest"', 'class="ideas-explore" href="publications.html"')
    (OUT / 'index.html').write_text(home, encoding='utf-8')

    # Public data file (published entries only). build_arabic.py reads its translations.
    data = []
    for r in records:
        entry = {k: r.get(k) for k in ('slug', 'type', 'date', 'monthOnly', 'source', 'featured', 'url')}
        entry['image'] = r['_image']
        for lang in ('en', 'ar'):
            t = {k: v for k, v in r[lang].items() if k not in ('docx', 'pdf') and v not in ('', [], None)}
            if r[lang].get('title'):
                t['label'] = label(r, lang)
            if r['_pdf'].get(lang):
                t['pdf'] = r['_pdf'][lang]
            entry[lang] = t
        data.append(entry)
    (OUT / 'content').mkdir(exist_ok=True)
    (OUT / 'content/nsls-publications.json').write_text(json.dumps({'publications': data}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Built {len(records)} publications / {pages} pages.')


if __name__ == '__main__':
    main()
