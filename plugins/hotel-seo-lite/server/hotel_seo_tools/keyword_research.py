"""/hotel-seo-lite keywords: keyword research per hotel x market, a keyword -> page map, a tracked set, and a document
a hotel manager can read.

A market is where guests search from: a country and the language they search in ({"country": "DE", "lang": "de"},
written "de-DE"). Markets come from site.json v2 (initiate-seo); data from the newest snapshot and the crawl's
pages.csv.

Code counts, fetches and scores; Claude judges (native-language seeds, labels, ambiguous pages, the document's
words) through tools that save each decision to a file, so a run can be repeated and checked.

Per hotel (hotel dir: the domain folder for a single hotel, hotels/<slug>/ in a group):
  keywords/<lang-CC>/  sources.json seeds.json ideas.csv volumes.csv candidates.csv labels.json serp.json scored.csv
  keyword-map.csv  keyword-map-edits.json  tracked.json
<domain>/keyword-research-<date>/  PDF per hotel (+ group summary), XLSX, keyword-research.json

Keyword Planner answers are cached per market for 30 days in ~/.metahotels-seo/keyword-cache/ (shared by the
hotels of a group); refresh=True ignores the cache. ru-RU uses Yandex Wordstat results instead (wordstat.py).
"""
import csv
import hashlib
import json
import math
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from . import bing, group, keywords, languages, markets, paths, wordstat

TYPES = ('brand', 'brand-intent', 'landmark', 'feature', 'room-offer', 'seasonal', 'question', 'generic',
         'competitor')
INTENTS = ('book', 'research', 'info', 'navigational')
ACTIONS = ('keep', 'optimise', 'create page', 'translate page', 'merge')
CACHE_DIR = paths.HOME / 'keyword-cache'
TOP_SOURCES = 150

COUNTRY_NAMES = {'GB': 'United Kingdom', 'US': 'United States', 'DE': 'Germany', 'RU': 'Russia', 'SA': 'Saudi Arabia',
                 'AE': 'United Arab Emirates', 'EG': 'Egypt', 'IN': 'India', 'IT': 'Italy', 'PL': 'Poland',
                 'CZ': 'Czechia', 'FR': 'France', 'KW': 'Kuwait', 'QA': 'Qatar', 'OM': 'Oman', 'BH': 'Bahrain',
                 'JO': 'Jordan', 'NL': 'Netherlands', 'ES': 'Spain', 'TR': 'Turkey', 'UA': 'Ukraine',
                 'KZ': 'Kazakhstan', 'CN': 'China', 'PK': 'Pakistan', 'LB': 'Lebanon', 'CH': 'Switzerland',
                 'AT': 'Austria', 'BE': 'Belgium'}
# Search Console reports countries as ISO 3166-1 alpha-3
ISO3 = {'GB': 'gbr', 'US': 'usa', 'DE': 'deu', 'RU': 'rus', 'SA': 'sau', 'AE': 'are', 'EG': 'egy', 'IN': 'ind',
        'IT': 'ita', 'PL': 'pol', 'CZ': 'cze', 'FR': 'fra', 'KW': 'kwt', 'QA': 'qat', 'OM': 'omn', 'BH': 'bhr',
        'JO': 'jor', 'NL': 'nld', 'ES': 'esp', 'TR': 'tur', 'UA': 'ukr', 'KZ': 'kaz', 'CN': 'chn', 'PK': 'pak',
        'LB': 'lbn', 'CH': 'che', 'AT': 'aut', 'BE': 'bel'}
SCRIPTS = {'ar': 'arabic', 'fa': 'arabic', 'ur': 'arabic', 'ru': 'cyrillic', 'uk': 'cyrillic', 'bg': 'cyrillic',
           'kk': 'cyrillic', 'sr': 'cyrillic', 'el': 'greek', 'he': 'hebrew', 'zh': 'cjk', 'ja': 'cjk',
           'ko': 'hangul', 'hi': 'devanagari', 'th': 'thai'}
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


class Skip(Exception):
    """Something the user has to set up first (no snapshot, no Google Ads): said in plain words."""


# ---------------------------------------------------------------- small helpers

def today():
    return date.today().isoformat()


def config():
    return json.loads(markets.data_path('keyword-scoring.json').read_text(encoding='utf-8'))


def market_id(m):
    return f"{m['lang']}-{m['country']}"


def parse_market(text):
    """'de-DE', 'DE-de', 'de_DE', 'DE/de' -> {'country': 'DE', 'lang': 'de'}."""
    parts = [p for p in re.split(r'[-_/\s]+', str(text or '').strip()) if p]
    if len(parts) != 2:
        raise ValueError(f'a market looks like de-DE (language-country); got {text!r}')
    a, b = parts
    if a.isupper() and b.islower():
        a, b = b, a
    return markets.clean([{'country': b, 'lang': a}])[0]


def country_name(cc):
    if cc in COUNTRY_NAMES:
        return COUNTRY_NAMES[cc]
    row = markets.load()['countries'].get(cc) or {}
    return (row.get('names') or [cc])[0].title()


def lang_name(code):
    return languages.NAMES.get(code, code)


def nice(n):
    """Rounded for people: 1,287 -> 1,300; 87 -> 90; 4 -> 4."""
    if n is None:
        return ''
    n = float(n)
    if n < 10:
        return f'{int(round(n))}'
    digits = int(math.floor(math.log10(abs(n)))) + 1
    r = int(round(n, -(digits - 2)))
    return f'{r:,}'


def script_of(text):
    """The main script of a text: latin, arabic, cyrillic, greek, hebrew, cjk, hangul, devanagari, thai or ''."""
    counts = Counter()
    for ch in str(text):
        if not ch.isalpha():
            continue
        name = unicodedata.name(ch, '')
        for key, script in (('ARABIC', 'arabic'), ('CYRILLIC', 'cyrillic'), ('LATIN', 'latin'), ('GREEK', 'greek'),
                            ('HEBREW', 'hebrew'), ('CJK', 'cjk'), ('HIRAGANA', 'cjk'), ('KATAKANA', 'cjk'),
                            ('HANGUL', 'hangul'), ('DEVANAGARI', 'devanagari'), ('THAI', 'thai')):
            if name.startswith(key):
                counts[script] += 1
                break
    return counts.most_common(1)[0][0] if counts else ''


ARABIC_FORMS = str.maketrans({'ى': 'ي', 'ة': 'ه', 'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ـ': None,
                              'ک': 'ك', 'ی': 'ي'})


def norm(text):
    """Normalised keyword: Unicode NFKC, lower case, Latin accents dropped, ё -> е, Arabic letter forms unified
    (ي/ى, ة/ه, أ/إ/آ/ا, tatweel), punctuation to spaces, single spaces."""
    s = unicodedata.normalize('NFKC', str(text or '')).casefold()
    out = []
    for ch in unicodedata.normalize('NFD', s):
        if unicodedata.combining(ch):
            base = out[-1] if out else ''
            if base and unicodedata.name(base, '').startswith('LATIN'):
                continue                     # é -> e, ü -> u
            if unicodedata.name(ch, '').startswith('ARABIC'):
                continue                     # harakat
        out.append(ch)
    s = unicodedata.normalize('NFC', ''.join(out)).replace('ё', 'е').translate(ARABIC_FORMS)
    s = re.sub(r"[^\w\s']+|_", ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


# Spellings of one place, after norm(): every match becomes the first name (variant key only, never shown).
TRANSLITERATIONS = [
    ('sharm el sheikh', r'\bsharm(?:\s*(?:el|al|esh|ash|e))?\s*-?\s*sh?eikh?\b|\bsharm\b'),
    ('hurghada', r'\b(?:(?:al|el)\s+)?ghardaq[ae]h?\b|\bhurgh?h?ada\b|\bhurgada\b'),
    ('el gouna', r'\b(?:el|al)\s*gouna\b'),
    ('marsa alam', r'\bmarsa\s*all?am\b'),
    ('sahl hasheesh', r'\bsahl\s*hash(?:ee|i)sh\b'),
    ('abu dhabi', r'\babu\s*dhabi\b|\babudhabi\b'),
    ('ras al khaimah', r'\bras\s*al\s*khaim[ae]h?\b'),
    ('dubai', r'\bdubayy?\b|\bdubaï\b'),
    ('cairo', r'\bal\s+qahirah?\b|\bkairo\b'),
    ('luxor', r'\bal\s+uqsur\b'),
]


def variant_key(text):
    """The key that merges spellings of one search: norm() plus place-name transliterations."""
    s = norm(text)
    for canon, rx in TRANSLITERATIONS:
        s = re.sub(rx, canon, s)
    return re.sub(r'\s+', ' ', s).strip()


def _csv_write(path, rows, columns, meta):
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = list(columns) + list(meta)
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, cols, extrasaction='ignore')
        w.writeheader()
        for r in rows:
            w.writerow({**{k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
                           for k, v in r.items()}, **meta})
    return str(path)


def _csv_read(path):
    if not Path(path).exists():
        return []
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def _json_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
    return str(path)


def _json_read(path, default=None):
    p = Path(path)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default


def _num(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _maybe(x):
    """A CSV cell back as a number, or None when empty."""
    return None if x in (None, '', 'None') else _num(x)


# ---------------------------------------------------------------- where things are

def context(domain, slug, market=None):
    """Everything one hotel (x market) step needs: registry, hotel, folders, newest snapshot, crawl."""
    reg = group.load(domain)
    if not reg:
        raise Skip(f'no site.json in {paths.resolve(domain)}: run /hotel-seo-lite initiate-seo first')
    h = next((x for x in reg['hotels'] if x['slug'] == slug), None)
    if not h:
        raise Skip(f'no hotel "{slug}" in site.json (hotels: {", ".join(x["slug"] for x in reg["hotels"])})')
    root = paths.resolve(domain)
    snaps = sorted((p for p in root.glob('snapshot-*') if (p / 'manifest.json').exists()), key=lambda p: p.name)
    if not snaps:
        raise Skip('no snapshot yet: run /hotel-seo-lite initiate-seo first')
    snap = snaps[-1]
    from . import snapshot
    manifest = snapshot.read_manifest(snap / 'manifest.json')
    if manifest.get('manifest_version', 1) < 2:
        raise Skip('the newest snapshot is from before per-language data: run /hotel-seo-lite initiate-seo again')
    crawl = Path(manifest.get('crawl_dir') or '')
    if not (crawl / 'pages.csv').exists():
        crawl = group.latest_crawl(domain)
        if not crawl or not (crawl / 'pages.csv').exists():
            raise Skip('no pages.csv: run partition_crawl (initiate-seo) first')
    hdir = group.hotel_dir(domain, slug, reg)
    ctx = {'reg': reg, 'hotel': h, 'domain': domain, 'hotel_dir': hdir, 'snapshot': snap,
           'hotel_snapshot': snap if reg['type'] == 'single' else snap / 'hotels' / slug, 'crawl': crawl,
           'site': (reg['group'].get('site') or f'https://{languages.host_of(domain)}/').rstrip('/') + '/'}
    if market is not None:
        m = parse_market(market) if isinstance(market, str) else markets.clean([market])[0]
        ctx['market'] = m
        ctx['mid'] = market_id(m)
        ctx['kdir'] = hdir / 'keywords' / ctx['mid']
        ctx['in_site_json'] = m in (h.get('markets') or [])
    return ctx


def hotel_markets(domain, slug):
    reg = group.load(domain)
    h = next(x for x in reg['hotels'] if x['slug'] == slug)
    return [market_id(m) for m in h.get('markets') or []]


def _meta(ctx, extra=None):
    m = {'market': ctx['mid'], 'generated_on': today()}
    src = _json_read(ctx['kdir'] / 'sources.json', {}) or {}
    dates = src.get('data_dates') or {}
    m['data_from'] = dates.get('from', '')
    m['data_to'] = dates.get('to', '')
    m.update(extra or {})
    return m


# ---------------------------------------------------------------- 1. sources

def _gsc_slice_queries(hsnap, lang):
    """Search Console query rows of one language slice, summed over pages: {query: {...}}, and pages per query."""
    rows = _json_read(hsnap / 'gsc' / lang / 'query-page.json', []) or []
    agg, pages = {}, defaultdict(Counter)
    for r in rows:
        q = r.get('query')
        if not q:
            continue
        a = agg.setdefault(q, {'query': q, 'clicks': 0, 'impressions': 0, '_pos': 0.0})
        a['clicks'] += r.get('clicks', 0)
        a['impressions'] += r.get('impressions', 0)
        a['_pos'] += r.get('position', 0) * r.get('impressions', 0)
        if r.get('page'):
            pages[q][r['page']] += r.get('impressions', 0)
    for a in agg.values():
        a['position'] = round(a.pop('_pos') / a['impressions'], 1) if a['impressions'] else None
        a['pages'] = [{'page': p, 'impressions': n} for p, n in pages[a['query']].most_common(5)]
    return agg


def gsc_country_queries(prop, flt_groups, country_iso3, start, end):
    """Search Console queries from one country, over the hotel's pages in every language (fresh query)."""
    from . import snapshot
    groups = json.loads(json.dumps(flt_groups or [{'groupType': 'and', 'filters': []}]))
    groups[0]['filters'].append({'dimension': 'country', 'operator': 'equals', 'expression': country_iso3})
    rows = snapshot.gsc_rows(prop, start, end, ['query', 'page'], groups)
    agg, pages = {}, defaultdict(Counter)
    for r in rows:
        a = agg.setdefault(r['query'], {'query': r['query'], 'clicks': 0, 'impressions': 0, '_pos': 0.0})
        a['clicks'] += r['clicks']
        a['impressions'] += r['impressions']
        a['_pos'] += r['position'] * r['impressions']
        pages[r['query']][r['page']] += r['impressions']
    for a in agg.values():
        a['position'] = round(a.pop('_pos') / a['impressions'], 1) if a['impressions'] else None
        a['pages'] = [{'page': p, 'impressions': n} for p, n in pages[a['query']].most_common(5)]
    return agg


def name_variants(name):
    """Spellings people type for a hotel name: lower case, without "the" / "hotel" / "resort", "&" as "and"."""
    n = norm(name)
    out = {n, n.replace('&', 'and'), re.sub(r'^the ', '', n)}
    stripped = re.sub(r'\b(hotel|hotels|resort|resorts|and spa|spa|suites|apartments?)\b', ' ', n)
    out.add(re.sub(r'\s+', ' ', stripped).strip())
    return sorted(x for x in out if x)


def keyword_sources(domain, slug, market):
    """Seed material for one hotel x market: Search Console queries in the market's language and from the market's
    country, the hotel's page titles and H1s in that language by page type, Business Profile categories and
    amenities, landmarks and competitor hotels nearby, name spellings, place names in the market's script."""
    ctx = context(domain, slug, market)
    h, m, hsnap, reg = ctx['hotel'], ctx['market'], ctx['hotel_snapshot'], ctx['reg']
    lang, cc = m['lang'], m['country']
    notes = []
    if not ctx['in_site_json']:
        notes.append(f'{ctx["mid"]} is not one of this hotel\'s markets in site.json (add it with '
                     '/hotel-seo-lite site if it should be).')
    # Search Console: the language slice
    lang_q = _gsc_slice_queries(hsnap, lang) if lang in h['paths'] else {}
    # The language slice is a page-folder filter: people searching in another script land on these pages too
    # (Arabic searches on the English pages). Keep the market's own script (and Latin brand searches in non-Latin
    # markets); the rest belongs to the market of that language.
    script = SCRIPTS.get(lang, 'latin')
    other_script = defaultdict(list)
    for qk, q in list(lang_q.items()):
        s = script_of(q['query'])
        if s and s != script and (script == 'latin' or s != 'latin'):
            other_script[s].append(lang_q.pop(qk))
    if other_script:
        by_s = {s: sorted(v, key=lambda r: -r['impressions']) for s, v in other_script.items()}
        notes.append('Searches in another script landing on these pages, left out here: ' + '; '.join(
            f'{s} {len(v)} (e.g. "{v[0]["query"]}", {v[0]["impressions"]} impressions)' for s, v in by_s.items())
            + '. They show the pages in that language are not the ones ranking; use them in that language\'s '
              'market.')
    if lang not in h['paths']:
        notes.append(f'The hotel has no {lang_name(lang)} pages, so Search Console has no {lang_name(lang)} slice.')
    prop_info = _json_read(hsnap / 'gsc' / 'all' / 'property.json', {}) or {}
    dates = {'from': str(prop_info.get('from', '')), 'to': str(prop_info.get('to', '')),
             'snapshot': ctx['snapshot'].name.removeprefix('snapshot-')}
    # Search Console: from the market's country (all languages), a fresh query
    country_q, country_status = {}, ''
    if prop_info.get('property') and cc in ISO3:
        try:
            country_q = gsc_country_queries(prop_info['property'], prop_info.get('filter'), ISO3[cc],
                                            prop_info.get('from'), prop_info.get('to'))
            country_status = 'ok'
        except Exception as e:  # noqa: BLE001 - a missing sign-in must not stop the research
            country_status = f'not fetched ({type(e).__name__}: {str(e)[:120]})'
            notes.append(f'Search Console by country was not fetched: {country_status}.')
    else:
        country_status = 'no Search Console property in the snapshot' if not prop_info.get('property') else \
            f'no Search Console code for {cc}'
        notes.append(f'Search Console by country: {country_status}.')
    top = lambda d: sorted(d.values(), key=lambda r: -r['impressions'])[:TOP_SOURCES]   # noqa: E731
    # pages of the hotel in the market language
    rows = [r for r in group.page_rows(ctx['crawl']) if r['hotel'] == slug]
    in_lang = [r for r in rows if r['lang'] == lang]
    by_type = defaultdict(list)
    for r in in_lang:
        if len(by_type[r['page_type']]) < 10:
            by_type[r['page_type']].append({'url': r['url'], 'title': r['title'], 'h1': r['h1']})
    # Business Profile and places
    gbp_rep = _json_read(hsnap / 'gbp' / 'report.json', {}) or {}
    amen = _json_read(hsnap / 'gbp' / 'amenities.json', {}) or {}
    amenities = [r.get('label') for r in amen.get('table') or [] if str(r.get('value', '')).lower() == 'yes']
    near = (_json_read(hsnap / 'places' / 'nearby.json', {}) or {}).get('places') or {}
    landmarks = {k: [{'name': p['name'], 'name_local': p.get('name_local', ''), 'distance_m': p.get('distance_m')}
                     for p in v[:5]] for k, v in near.items() if k != 'hotel'}
    rivals = [p['name'] for p in (near.get('hotel') or [])[:15]]
    dest = h.get('destination') or ''
    aliases = (markets.load().get('aliases') or {}).get(dest, [])
    place_names = sorted({a for a in aliases + [h.get('city', '')] if a and script_of(a) in (script, '')}
                         | {p['name_local'] for v in landmarks.values() for p in v
                            if p.get('name_local') and script_of(p['name_local']) == script})
    src = {'market': ctx['mid'], 'country': cc, 'country_name': country_name(cc), 'lang': lang,
           'lang_name': lang_name(lang), 'generated_on': today(), 'data_dates': dates,
           'hotel': {'slug': slug, 'name': h['name'], 'city': h.get('city', ''), 'destination': dest,
                     'country': h.get('country', ''), 'name_variants': name_variants(h['name']),
                     'group_name': reg['group'].get('name', '') if reg['type'] == 'group' else ''},
           'gsc_language': {'status': 'ok' if lang_q else 'none', 'queries': top(lang_q),
                            'other_script': {s: [{k: q[k] for k in ('query', 'impressions')} for q in
                                                 sorted(v, key=lambda r: -r['impressions'])[:15]]
                                             for s, v in other_script.items()}},
           'gsc_country': {'status': country_status, 'country_iso3': ISO3.get(cc, ''), 'queries': top(country_q)},
           'pages': {'lang': lang, 'count': len(in_lang), 'by_type': dict(by_type),
                     'main_page': next((r['url'] for r in in_lang if r['page_type'] == 'home'),
                                       in_lang[0]['url'] if in_lang else '')},
           'gbp': {'categories': [c for c in gbp_rep.get('categories') or [] if c], 'amenities': amenities[:40]},
           'landmarks': landmarks, 'competitor_hotels': rivals, 'place_names': place_names, 'notes': notes}
    if not in_lang:
        src['pages']['other_languages'] = sorted({r['lang'] for r in rows})
    f = _json_write(ctx['kdir'] / 'sources.json', src)
    return {'file': f, 'market': ctx['mid'], 'gsc_language_queries': len(lang_q),
            'gsc_country_queries': len(country_q),
            'top_queries': [{k: q[k] for k in ('query', 'impressions', 'clicks', 'position')}
                            for q in sorted({**lang_q, **country_q}.values(), key=lambda r: -r['impressions'])[:30]],
            'page_types': {k: len(v) for k, v in by_type.items()}, 'pages_in_language': len(in_lang),
            'gbp_categories': src['gbp']['categories'], 'amenities': amenities[:20],
            'landmarks': {k: [p['name'] for p in v] for k, v in landmarks.items()}, 'competitor_hotels': rivals,
            'name_variants': src['hotel']['name_variants'], 'place_names': place_names, 'notes': notes,
            'next': f'Write 30-80 seeds as people in {country_name(cc)} would type them in {lang_name(lang)} '
                    '(references/keywords.md), then save_keyword_seeds.'}


# ---------------------------------------------------------------- 2. seeds

def _check_type(t, allowed=TYPES):
    if t not in allowed:
        raise ValueError(f'type must be one of {", ".join(allowed)} (got {t!r})')


def save_keyword_seeds(domain, slug, market, seeds):
    """Claude's seeds, as locals in the market would type them. Duplicates (after normalisation) are dropped;
    text in another script than the market's is allowed for brand, landmark and competitor seeds only (a warning
    otherwise)."""
    ctx = context(domain, slug, market)
    lang = ctx['market']['lang']
    want = SCRIPTS.get(lang, 'latin')
    clean, seen, warnings = [], {}, []
    for s in seeds or []:
        kw = re.sub(r'\s+', ' ', str(s.get('keyword', ''))).strip()
        if not kw:
            continue
        t = s.get('type', 'generic')
        _check_type(t)
        n = norm(kw)
        if n in seen:
            warnings.append(f'duplicate dropped: "{kw}" (same as "{seen[n]}")')
            continue
        seen[n] = kw
        sc = script_of(kw)
        if sc and sc != want and t not in ('brand', 'brand-intent', 'landmark', 'competitor'):
            warnings.append(f'"{kw}" is in {sc} script; people in {ctx["mid"]} usually type {want} for a {t} search')
        row = {'keyword': kw, 'type': t, 'norm': n}
        if s.get('variant_of'):
            row['variant_of'] = str(s['variant_of'])
        clean.append(row)
    if not 30 <= len(clean) <= 80:
        warnings.append(f'{len(clean)} seeds: aim for 30 to 80')
    if not clean:
        raise ValueError('no seeds given')
    f = _json_write(ctx['kdir'] / 'seeds.json', {'market': ctx['mid'], 'generated_on': today(), 'seeds': clean})
    return {'file': f, 'seeds': len(clean), 'by_type': dict(Counter(s['type'] for s in clean)),
            'warnings': warnings, 'next': 'keyword_expand (background job)'}


# ---------------------------------------------------------------- 3. expand (Keyword Planner, cached)

def _cache_file(mid):
    return CACHE_DIR / f'{mid}.json'


def _cache_load(mid):
    return _json_read(_cache_file(mid), {'volumes': {}, 'ideas': {}}) or {'volumes': {}, 'ideas': {}}


def _fresh(entry, days):
    try:
        return (date.today() - date.fromisoformat(entry.get('fetched', '')[:10])).days < days
    except ValueError:
        return False


class QuotaError(RuntimeError):
    pass


def _planner(fn, *a, **k):
    """Call Keyword Planner; turn its "not set up" and quota answers into exceptions."""
    res = fn(*a, **k)
    if not res.get('checked', True):
        reason = res.get('reason', '')
        if re.search(r'RESOURCE_EXHAUSTED|quota|rate', reason, re.I):
            raise QuotaError(reason)
        raise Skip(f'Keyword Planner: {reason}')
    return res


def _trend(monthly):
    """(12-month trend %, peak months text, peak average) from Keyword Planner's monthly volumes (oldest first)."""
    vals = [m.get('searches') or 0 for m in monthly or []][-12:]
    if len(vals) < 6:
        return None, '', None
    first, last = sum(vals[:3]) / 3, sum(vals[-3:]) / 3
    trend = round(100 * (last - first) / first) if first else None
    avg = sum(vals) / len(vals)
    months = [m.get('month', '') for m in monthly][-12:]
    cfg = config()
    top = sorted(range(len(vals)), key=lambda i: -vals[i])[:cfg.get('seasonal_peak_months', 3)]
    peak_avg = sum(vals[i] for i in top) / len(top)
    peak_text = ''
    if avg and peak_avg >= cfg.get('seasonal_peak_ratio', 1.5) * avg:
        names = []
        for i in sorted(top):
            mm = re.match(r'\d{4}-(\d{2})', months[i] or '')
            if mm and 1 <= int(mm.group(1)) <= 12:
                names.append(int(mm.group(1)))
        # a real season: the peak stands out and most of the year stays below it (flat series with a few empty
        # months read as "peaks Jan to Dec" before)
        busy = sum(1 for v in vals if v >= 1.3 * avg)
        if names and busy <= 8 and max(vals) >= 20:
            peak_text = 'peaks ' + month_span(names)
    return trend, peak_text, round(peak_avg)


def month_span(months):
    """Month numbers as words: runs joined ('Jun to Aug'), runs over the new year kept together ('Dec to Feb'),
    separate months listed ('Jan, Jun and Dec')."""
    ms = sorted(set(int(m) for m in months if 1 <= int(m) <= 12))
    if not ms:
        return ''
    runs = []
    for m in ms:
        if runs and m == runs[-1][-1] + 1:
            runs[-1].append(m)
        else:
            runs.append([m])
    if len(runs) > 1 and runs[0][0] == 1 and runs[-1][-1] == 12:      # Dec-Jan wrap
        runs[0] = runs.pop() + runs[0]
    words = [MONTHS[r[0] - 1] if len(r) == 1 else f'{MONTHS[r[0] - 1]} to {MONTHS[r[-1] - 1]}' for r in runs]
    return words[0] if len(words) == 1 else ', '.join(words[:-1]) + ' and ' + words[-1]


def keyword_expand(domain, slug, market, refresh=False, progress=None):
    """Keyword Planner ideas from the seeds and the hotel's main page in the market's language, then volumes for
    seeds + ideas + Search Console queries, in the market's country and language. Writes ideas.csv, volumes.csv and
    candidates.csv (variants merged; at most 1,500 by volume, every Search Console query with impressions kept)."""
    say = progress or (lambda m: None)
    ctx = context(domain, slug, market)
    cfg = config()
    m, mid, kdir = ctx['market'], ctx['mid'], ctx['kdir']
    seeds = (_json_read(kdir / 'seeds.json', {}) or {}).get('seeds') or []
    if not seeds:
        raise Skip('no seeds yet: run keyword_sources and save_keyword_seeds first')
    src = _json_read(kdir / 'sources.json', {}) or {}
    if wordstat.used_for(m):
        return _expand_wordstat(ctx, seeds, src, cfg)
    cache = _cache_load(mid)
    days = cfg.get('cache_days', 30)
    calls = {'ideas_calls': 0, 'volume_calls': 0, 'from_cache': 0}
    countries, lang = (m['country'],), m['lang']
    url = (src.get('pages') or {}).get('main_page') or ''
    # ideas, 20 seeds per call (Google's limit)
    ideas = {}
    words = [s['keyword'] for s in seeds]
    for i in range(0, len(words), 20):
        chunk = words[i:i + 20]
        key = hashlib.sha1(json.dumps([sorted(chunk), url]).encode()).hexdigest()[:16]
        hit = cache['ideas'].get(key)
        if hit and not refresh and _fresh(hit, days):
            rows = hit['rows']
            calls['from_cache'] += 1
        else:
            say(f'ideas {i // 20 + 1}')
            try:
                res = _planner(keywords.ideas, chunk, url, str(kdir), countries, lang, cfg.get('ideas_per_call', 500))
            except QuotaError as e:
                _json_write(_cache_file(mid), cache)
                raise QuotaError(f'Keyword Planner quota reached after {calls["ideas_calls"]} calls: {e}. '
                                 'Run keyword_expand again later; finished calls are cached.') from e
            rows = res.get('rows') or res.get('first_rows') or []
            if res.get('files'):
                full = _json_read(res['files'][1], {}) or {}
                rows = full.get('rows') or rows
                for fp in res['files']:
                    Path(fp).unlink(missing_ok=True)       # keywords.ideas writes its own files; ours are below
            cache['ideas'][key] = {'fetched': today(), 'rows': rows}
            calls['ideas_calls'] += 1
            _json_write(_cache_file(mid), cache)
            time.sleep(1)
        for r in rows:
            ideas.setdefault(norm(r['keyword']), r)
    say('Bing')
    bing_shown, bing_new, bing_own, bing_status = _bing(ctx, seeds, cache, days, refresh)
    _json_write(_cache_file(mid), cache)
    # every keyword we know of
    gsc_lang = {norm(q['query']): q for q in (src.get('gsc_language') or {}).get('queries') or []}
    gsc_ctry = {norm(q['query']): q for q in (src.get('gsc_country') or {}).get('queries') or []}
    texts = {}
    for s in seeds:
        texts.setdefault(s['norm'], s['keyword'])
    for n, r in ideas.items():
        texts.setdefault(n, r['keyword'])
    for d in (gsc_lang, gsc_ctry):
        for n, q in d.items():
            texts.setdefault(n, q['query'])
    for n, kw in bing_new.items():
        texts.setdefault(n, kw)
    # volumes (cached per keyword per market)
    todo = [t for n, t in texts.items() if refresh or not _fresh(cache['volumes'].get(n, {}), days)]
    calls['from_cache'] += len(texts) - len(todo)
    for i in range(0, len(todo), 1000):
        chunk = todo[i:i + 1000]
        say(f'volumes {i + len(chunk)}/{len(todo)}')
        try:
            res = _planner(keywords.volumes, chunk, str(kdir), countries, lang, save=False)
        except QuotaError as e:
            _json_write(_cache_file(mid), cache)
            raise QuotaError(f'Keyword Planner quota reached: {e}. Run keyword_expand again later.') from e
        got = {norm(r['keyword']): r for r in res.get('rows') or []}
        for r in res.get('rows') or []:
            for cv in r.get('close_variants') or []:
                got.setdefault(norm(cv), r)
        for t in chunk:
            n = norm(t)
            cache['volumes'][n] = {'fetched': today(), 'row': got.get(n)}
        calls['volume_calls'] += 1
        _json_write(_cache_file(mid), cache)
        time.sleep(1)
    vol = {n: (cache['volumes'].get(n) or {}).get('row') for n in texts}
    meta = _meta(ctx)
    idea_rows = [{'keyword': r['keyword'], 'avg_monthly_searches': r.get('avg_monthly_searches'),
                  'competition': r.get('competition'), 'low_top_bid': r.get('low_top_bid'),
                  'high_top_bid': r.get('high_top_bid')} for r in ideas.values()]
    files = [_csv_write(kdir / 'ideas.csv', sorted(idea_rows, key=lambda r: -(r['avg_monthly_searches'] or 0)),
                        ['keyword', 'avg_monthly_searches', 'competition', 'low_top_bid', 'high_top_bid'], meta)]
    vrows = []
    for n, t in texts.items():
        r = vol.get(n) or {}
        trend, peak, peak_avg = _trend(r.get('monthly'))
        vrows.append({'keyword': t, 'volume': r.get('avg_monthly_searches') or 0, 'trend_12m_pct': trend,
                      'peak': peak, 'peak_avg': peak_avg, 'competition': r.get('competition', ''),
                      'low_top_bid': r.get('low_top_bid', ''), 'high_top_bid': r.get('high_top_bid', ''),
                      'monthly': r.get('monthly') or []})
    files.append(_csv_write(kdir / 'volumes.csv', sorted(vrows, key=lambda r: -r['volume']),
                            ['keyword', 'volume', 'trend_12m_pct', 'peak', 'peak_avg', 'competition', 'low_top_bid',
                             'high_top_bid', 'monthly'], meta))
    cands = merge_candidates(seeds, ideas, vrows, gsc_lang, gsc_ctry, cfg.get('candidates_cap', 1500),
                             (bing_shown, bing_new, bing_own))
    files.append(_csv_write(kdir / 'candidates.csv', cands, CANDIDATE_COLUMNS, meta))
    return {'market': mid, 'files': files, 'candidates': len(cands), 'ideas': len(ideas), 'keywords_known': len(texts),
            'keyword_planner': calls, 'bing': bing_status,
            'next': 'Label every candidate: keyword_candidates (pages of 150) then save_keyword_labels.'}


BING_SEEDS, BING_NEW_PER_SEED = 20, 10
# non-brand phrases first: related searches of the hotel's own name bring little
BING_ORDER = ('landmark', 'feature', 'room-offer', 'generic', 'seasonal', 'question', 'brand-intent', 'brand')


def _bing(ctx, seeds, cache, days, refresh):
    """Extra ideas and Bing figures, when a Bing key is set. (shown, new, own, status): impressions of every related
    search, the few per seed that become candidates, the site's own Bing searches. A Bing problem never stops the
    research: it ends up in status."""
    ok, why_not = bing.configured()
    if not ok:
        return {}, {}, {}, {'status': f'skipped: {why_not}'}
    m = ctx['market']
    picked = sorted((s for s in seeds if s['type'] in BING_ORDER), key=lambda s: BING_ORDER.index(s['type']))
    shown, new, own, problems, calls = {}, {}, {}, [], 0
    store = cache.setdefault('bing', {})
    for s in picked[:BING_SEEDS]:
        hit = store.get(s['norm'])
        if not hit or refresh or not _fresh(hit, days):
            try:
                hit = {'fetched': today(), 'rows': bing.related(s['keyword'], m['country'], m['lang'])}
            except Exception as e:  # noqa: BLE001
                problems.append(f'related searches: {str(e)[:200]}')
                break                                        # a refused key or a changed answer fails for every seed
            store[s['norm']] = hit
            calls += 1
            time.sleep(0.3)
        added = 0
        for r in hit['rows']:
            n = norm(r['keyword'])
            if not n:
                continue
            shown[n] = max(shown.get(n, 0), r['impressions'])
            if added < BING_NEW_PER_SEED and r['impressions']:
                new.setdefault(n, r['keyword'])
                added += 1
    try:
        mine = bing.own_searches(ctx['site'])
        if mine is None:
            problems.append('this site is not in the Bing Webmaster account, so there are no Bing positions')
        own = {norm(q): v for q, v in (mine or {}).items()}
    except Exception as e:  # noqa: BLE001
        problems.append(f'own searches: {str(e)[:200]}')
    return shown, new, own, {'status': 'ok' if not problems else 'partly: ' + '; '.join(problems), 'calls': calls,
                             'related_searches': len(shown), 'own_searches': len(own)}


def _expand_wordstat(ctx, seeds, src, cfg):
    """keyword_expand for ru-RU: the Wordstat results are both the ideas and the volumes."""
    kdir, mid = ctx['kdir'], ctx['mid']
    ideas, files_read = wordstat.load(kdir, norm)
    if not ideas:
        raise Skip('ru-RU uses Yandex Wordstat and there are no readable results yet: run wordstat_plan, collect the '
                   'results (references/keywords.md, Russia), then wordstat_import')
    gsc_lang = {norm(q['query']): q for q in (src.get('gsc_language') or {}).get('queries') or []}
    gsc_ctry = {norm(q['query']): q for q in (src.get('gsc_country') or {}).get('queries') or []}
    texts = {s['norm']: s['keyword'] for s in seeds}
    for n, r in ideas.items():
        texts.setdefault(n, r['keyword'])
    for d in (gsc_lang, gsc_ctry):
        for n, q in d.items():
            texts.setdefault(n, q['query'])
    vrows = [{'keyword': t, 'volume': (ideas.get(n) or {}).get('avg_monthly_searches') or 0, 'trend_12m_pct': None,
              'peak': '', 'peak_avg': None, 'competition': '', 'low_top_bid': '', 'high_top_bid': '', 'monthly': []}
             for n, t in texts.items()]
    meta = _meta(ctx, {'volume_source': 'Yandex Wordstat'})
    files = [_csv_write(kdir / 'ideas.csv', sorted(ideas.values(), key=lambda r: -r['avg_monthly_searches']),
                        ['keyword', 'avg_monthly_searches'], meta),
             _csv_write(kdir / 'volumes.csv', sorted(vrows, key=lambda r: -r['volume']), ['keyword', 'volume'], meta)]
    cands = merge_candidates(seeds, ideas, vrows, gsc_lang, gsc_ctry, cfg.get('candidates_cap', 1500))
    files.append(_csv_write(kdir / 'candidates.csv', cands, CANDIDATE_COLUMNS, meta))
    return {'market': mid, 'files': files, 'candidates': len(cands), 'ideas': len(ideas), 'keywords_known': len(texts),
            'wordstat_files': files_read, 'without_a_number': sum(1 for n in texts if n not in ideas),
            'next': 'Label every candidate: keyword_candidates (pages of 150) then save_keyword_labels.'}


CANDIDATE_COLUMNS = ['keyword', 'variant_key', 'variants', 'sources', 'seed_type', 'volume', 'trend_12m_pct', 'peak',
                     'peak_avg', 'competition', 'low_top_bid', 'high_top_bid', 'gsc_impressions', 'gsc_clicks',
                     'gsc_position', 'gsc_country_impressions', 'gsc_country_clicks', 'gsc_country_position',
                     'gsc_pages', 'bing_impressions', 'bing_position', 'monthly']


def merge_candidates(seeds, ideas, vrows, gsc_lang, gsc_ctry, cap, bing_data=({}, {}, {})):
    """One row per search (spelling variants merged on variant_key: the spelling with most searches leads), with
    its sources, volume and Search Console numbers in the language and from the country. Bing's figures sit beside
    them and change neither the order nor the score."""
    bing_shown, bing_new, bing_own = bing_data
    by_norm = {norm(v['keyword']): v for v in vrows}
    seed_type = {s['norm']: s['type'] for s in seeds}
    groups = defaultdict(list)
    for n in by_norm:
        groups[variant_key(n)].append(n)
    out = []
    for vk, ns in groups.items():
        ns.sort(key=lambda n: (-by_norm[n]['volume'], -(gsc_lang.get(n, {}).get('impressions') or 0), n))
        lead = by_norm[ns[0]]
        srcs = sorted({s for n in ns for s, d in (('seed', seed_type), ('idea', ideas), ('gsc', gsc_lang),
                                                  ('gsc-country', gsc_ctry), ('bing', bing_new)) if n in d})
        row = {k: lead[k] for k in ('keyword', 'volume', 'trend_12m_pct', 'peak', 'peak_avg', 'competition',
                                    'low_top_bid', 'high_top_bid', 'monthly')}
        row.update({'variant_key': vk, 'variants': [by_norm[n]['keyword'] for n in ns[1:]], 'sources': srcs,
                    'seed_type': next((seed_type[n] for n in ns if n in seed_type), '')})
        for prefix, d in (('gsc', gsc_lang), ('gsc_country', gsc_ctry)):
            hits = [d[n] for n in ns if n in d]
            imp = sum(h['impressions'] for h in hits)
            row[f'{prefix}_impressions'] = imp
            row[f'{prefix}_clicks'] = sum(h['clicks'] for h in hits)
            row[f'{prefix}_position'] = round(sum((h['position'] or 0) * h['impressions'] for h in hits) / imp, 1) \
                if imp else None
        row['bing_impressions'] = max((bing_shown[n] for n in ns if n in bing_shown), default=None)
        row['bing_position'] = min((bing_own[n]['position'] for n in ns if (bing_own.get(n) or {}).get('position')),
                                   default=None)
        pages = Counter()
        for d in (gsc_lang, gsc_ctry):
            for n in ns:
                for p in (d.get(n) or {}).get('pages') or []:
                    pages[p['page']] = max(pages[p['page']], p['impressions'])
        row['gsc_pages'] = [{'page': p, 'impressions': i} for p, i in pages.most_common(5)]
        out.append(row)
    out.sort(key=lambda r: (-r['volume'], -(r['gsc_impressions'] + r['gsc_country_impressions'])))
    keep = [r for r in out if r['gsc_impressions'] or r['gsc_country_impressions']]
    rest = [r for r in out if not (r['gsc_impressions'] or r['gsc_country_impressions'])]
    seeds_rest = [r for r in rest if 'seed' in r['sources']]
    others = [r for r in rest if 'seed' not in r['sources']]
    chosen = keep + seeds_rest + others[:max(0, cap - len(keep) - len(seeds_rest))]
    return sorted(chosen, key=lambda r: -r['volume'])[:max(cap, len(keep))]


def load_candidates(kdir):
    rows = _csv_read(kdir / 'candidates.csv')
    for r in rows:
        for k in ('volume', 'gsc_impressions', 'gsc_clicks', 'gsc_country_impressions', 'gsc_country_clicks',
                  'peak_avg'):
            r[k] = _num(r.get(k))
        for k in ('gsc_position', 'gsc_country_position', 'trend_12m_pct', 'bing_impressions', 'bing_position'):
            r[k] = _maybe(r.get(k))
        for k in ('variants', 'sources', 'gsc_pages', 'monthly'):
            try:
                r[k] = json.loads(r.get(k) or '[]')
            except ValueError:
                r[k] = []
    return rows


# ---------------------------------------------------------------- 4/5. candidates and labels

def keyword_candidates(domain, slug, market, offset=0, limit=150):
    ctx = context(domain, slug, market)
    rows = load_candidates(ctx['kdir'])
    if not rows:
        raise Skip('no candidates yet: run keyword_expand first')
    labels = (_json_read(ctx['kdir'] / 'labels.json', {}) or {}).get('labels') or {}
    page = rows[offset:offset + limit]
    return {'market': ctx['mid'], 'total': len(rows), 'labelled': sum(1 for r in rows if norm(r['keyword']) in labels),
            'offset': offset, 'next_offset': offset + limit if offset + limit < len(rows) else None,
            'rows': [{'keyword': r['keyword'], 'volume': int(r['volume']), 'sources': r['sources'],
                      'seed_type': r['seed_type'], 'variants': r['variants'][:3],
                      'gsc_impressions': int(r['gsc_impressions'] + r['gsc_country_impressions']),
                      'gsc_position': r['gsc_country_position'] or r['gsc_position'],
                      'gsc_page': (r['gsc_pages'][0]['page'] if r['gsc_pages'] else ''),
                      'labelled': norm(r['keyword']) in labels} for r in page]}


def save_keyword_labels(domain, slug, market, labels):
    """Claude's decisions, merged into labels.json (a later label for the same keyword replaces the earlier one).
    Each: {keyword, keep, type, intent, relevance 0-3, variant_group, english?, note?}. Competitors are never
    kept. english: what a non-English keyword means, for the document."""
    ctx = context(domain, slug, market)
    f = ctx['kdir'] / 'labels.json'
    saved = (_json_read(f, {}) or {}).get('labels') or {}
    cand = {norm(r['keyword']) for r in load_candidates(ctx['kdir'])}
    unknown, warnings = [], []
    for l in labels or []:
        kw = str(l.get('keyword', '')).strip()
        n = norm(kw)
        if n not in cand:
            unknown.append(kw)
            continue
        t = l.get('type', '')
        _check_type(t)
        intent = l.get('intent', 'research')
        if intent not in INTENTS:
            raise ValueError(f'"{kw}": intent must be one of {", ".join(INTENTS)}')
        rel = int(l.get('relevance', 0))
        if rel not in (0, 1, 2, 3):
            raise ValueError(f'"{kw}": relevance is 0 to 3')
        keep = bool(l.get('keep')) and t != 'competitor' and rel > 0
        if l.get('keep') and not keep:
            warnings.append(f'"{kw}" not kept: ' + ('another hotel\'s name' if t == 'competitor' else 'relevance 0'))
        saved[n] = {'keyword': kw, 'keep': keep, 'type': t, 'intent': intent, 'relevance': rel,
                    'variant_group': str(l.get('variant_group') or ''), 'english': str(l.get('english') or ''),
                    'note': str(l.get('note') or '')}
    _json_write(f, {'market': ctx['mid'], 'generated_on': today(), 'labels': saved})
    left = len(cand - set(saved))
    return {'file': str(f), 'labelled': len(saved), 'kept': sum(1 for v in saved.values() if v['keep']),
            'still_to_label': left, 'not_candidates': unknown[:20], 'warnings': warnings[:20],
            'next': 'keyword_candidates(offset=...) for the rest' if left else 'keyword_score (or keyword_serp_check '
                                                                                 'first with --serp)'}


# ---------------------------------------------------------------- 6. SERP check (Serper, paid, optional)

def _kept(ctx):
    labels = (_json_read(ctx['kdir'] / 'labels.json', {}) or {}).get('labels') or {}
    rows = []
    for r in load_candidates(ctx['kdir']):
        l = labels.get(norm(r['keyword']))
        if l and l['keep']:
            rows.append({**r, **{k: l[k] for k in ('type', 'intent', 'relevance', 'variant_group', 'english',
                                                   'note')}})
    return rows


def keyword_serp_check(domain, slug, market, top_n=20, confirm=False, progress=None):
    """Page one for the top keywords, searched from the market's country in its language (and brand terms also
    from the hotel's city): our position and page, booking sites' share of page one, the map pack. confirm=False
    returns the most credits it can use; run with confirm=True only after the user agreed in a later message."""
    from . import serp
    ctx = context(domain, slug, market)
    rows = sorted(score_rows(ctx, with_serp=False), key=lambda r: -r['score'])[:top_n]
    if not rows:
        raise Skip('no kept keywords yet: label the candidates first')
    brands = [r['keyword'] for r in rows if r['type'] in ('brand', 'brand-intent')]
    max_credits = serp.estimate([r['keyword'] for r in rows]) + serp.estimate(brands)
    if not confirm:
        return {'market': ctx['mid'], 'keywords': len(rows), 'brand_city_checks': len(brands),
                'max_credits': max_credits,
                'next': 'Show the credit count; call again with confirm=true only after the user agrees.'}
    h, m = ctx['hotel'], ctx['market']
    f = ctx['kdir'] / 'serp.json'
    done = _json_read(f, {}) or {}
    done.setdefault('market', ctx['mid'])
    done.setdefault('results', {})
    prefixes = h['paths'].get(m['lang']) or group.all_paths(h)
    rivals = (_json_read(ctx['kdir'] / 'sources.json', {}) or {}).get('competitor_hotels') or []
    errors = []
    for i, r in enumerate(rows, 1):
        kw = r['keyword']
        entry = done['results'].setdefault(kw, {})
        try:
            if 'market' not in entry:
                entry['market'] = serp.rank(kw, ctx['site'], prefixes, h['name'], '', country_name(m['country']),
                                            hl=m['lang'], rival_names=rivals, gl=m['country'].lower())
            if kw in brands and 'city' not in entry:
                entry['city'] = serp.rank(kw, ctx['site'], prefixes, h['name'], h.get('city', ''),
                                          country_name(markets.country_code(h.get('country')) or 'AE'),
                                          hl=m['lang'], rival_names=rivals,
                                          gl=(markets.country_code(h.get('country')) or 'AE').lower())
        except RuntimeError as e:
            errors.append(f'{kw}: {e}')
            if 'no Serper key' in str(e) or ' 401' in str(e) or ' 403' in str(e):
                break
        done['generated_on'] = today()
        _json_write(f, done)
        if progress:
            progress(f'{i}/{len(rows)} keywords')
    used = sum(x.get('credits', 0) for e in done['results'].values() for x in e.values() if isinstance(x, dict))
    return {'file': str(f), 'checked': len(done['results']), 'credits_used_total': used, 'errors': errors[:10]}


def serp_summary(entry):
    """(our position, OTA share of page one, map pack shown) from one serp.json result."""
    mk = (entry or {}).get('market') or {}
    mix = ((mk.get('composition') or {}).get('mix') or {})
    total = sum(mix.values())
    ota = mix.get('booking site', 0) / total if total else None
    return mk.get('position'), ota, (mk.get('map_pack') or {}).get('shown')


# ---------------------------------------------------------------- 7. score

def win_factor(r, cfg, ota_share=None):
    wf = cfg['win_factor']
    if r['type'] in wf['must_win_types']:
        f = wf['must_win']
    else:
        pos = r.get('position')
        f = None
        if pos:
            for band in wf['position_bands']:
                if band['from'] <= pos <= band['to']:
                    f = band['factor']
                    break
        if f is None:
            f = wf['not_ranking'].get(r['type'], 0.15)
    if ota_share is not None and ota_share >= wf['ota_heavy_share']:
        f *= wf['ota_heavy_multiplier']
    return f


def score_one(r, cfg, ota_share=None):
    vol = r['volume']
    if r['type'] == 'seasonal' and r.get('peak_avg'):
        vol = r['peak_avg']
    vf = math.log10(vol + cfg['volume_offset'])
    rf = cfg['relevance_factor'][str(r['relevance'])]
    wf = win_factor(r, cfg, ota_share)
    return round(vf * rf * wf, 4), vf, rf, wf


def why(r, cname, ota_share=None, yandex=False):
    """One plain-English line: how many search it and where the hotel is now."""
    vol = r['volume']
    lead = (f'People in {cname} search this about {nice(vol)} times a month' if vol >= 10 else
            f'Few searches from {cname} (under 10 a month)')
    if yandex:
        lead = (f'About {nice(vol)} Yandex searches a month in {cname} contain these words' if vol else
                'Not in the Yandex results we collected, so we have no number for it')
    if r['type'] in ('brand', 'brand-intent'):
        pos = r.get('position')
        tail = 'it is your own name, so it should be at position 1' + (f'; you are at position {pos_text(pos)}' if pos and pos_text(pos) != '1'
                                                                 else '')
    else:
        pos = r.get('position')
        if not pos:
            tail = 'you do not show for it yet'
        elif pos <= 3:
            tail = f'you are already in the top 3 (position {pos_text(pos)}): keep it there'
        elif pos <= 10:
            tail = f'you are at position {pos_text(pos)}, on page one but below the top 3'
        elif pos <= 20:
            tail = f'you are at position {pos_text(pos)}, close to page one'
        else:
            tail = f'you are at position {pos_text(pos)}, far from page one'
    if r.get('peak'):
        tail += f'; {r["peak"]}'
    if ota_share is not None and ota_share >= 0.7:
        tail += '; booking sites fill most of page one'
    return f'{lead}; on Google, {tail}.' if yandex else f'{lead}; {tail}.'


def score_rows(ctx, with_serp=True):
    cfg = config()
    serp_data = (_json_read(ctx['kdir'] / 'serp.json', {}) or {}).get('results') or {} if with_serp else {}
    cname = country_name(ctx['market']['country'])
    out = []
    for r in _kept(ctx):
        r = dict(r)
        r['position'] = r['gsc_country_position'] or r['gsc_position']
        spos, ota, mp = serp_summary(serp_data.get(r['keyword']))
        if spos:
            r['serp_position'] = spos
        r['ota_share'] = round(ota, 2) if ota is not None else ''
        r['score'], r['volume_factor'], r['relevance_factor'], r['win_factor'] = score_one(r, cfg, ota)
        r['why'] = why(r, cname, ota, wordstat.used_for(ctx['market']))
        out.append(r)
    out.sort(key=lambda r: -r['score'])
    n = len(out)
    pc = cfg['priority_percentiles']
    for i, r in enumerate(out):
        share = (i + 1) / n
        r['priority'] = 'high' if share <= pc['high'] else 'medium' if share <= pc['medium'] else 'low'
    return out


SCORED_COLUMNS = ['keyword', 'type', 'intent', 'relevance', 'english', 'volume', 'peak', 'peak_avg', 'trend_12m_pct',
                  'position', 'serp_position', 'ota_share', 'volume_factor', 'relevance_factor', 'win_factor', 'score',
                  'priority', 'why', 'bing_impressions', 'bing_position', 'gsc_clicks', 'gsc_country_clicks', 'gsc_pages', 'variants', 'note']


def keyword_score(domain, slug, market):
    ctx = context(domain, slug, market)
    rows = score_rows(ctx)
    if not rows:
        raise Skip('no kept keywords: label the candidates first (keyword_candidates / save_keyword_labels)')
    f = _csv_write(ctx['kdir'] / 'scored.csv', rows, SCORED_COLUMNS, _meta(ctx))
    return {'file': f, 'market': ctx['mid'], 'kept': len(rows),
            'by_priority': dict(Counter(r['priority'] for r in rows)),
            'top': [{k: r[k] for k in ('keyword', 'type', 'volume', 'position', 'score', 'priority', 'why')}
                    for r in rows[:15]]}


def load_scored(kdir):
    rows = _csv_read(kdir / 'scored.csv')
    for r in rows:
        for k in ('volume', 'score', 'relevance', 'gsc_clicks', 'gsc_country_clicks', 'peak_avg'):
            r[k] = _num(r.get(k))
        for k in ('position', 'serp_position', 'ota_share', 'bing_impressions', 'bing_position'):
            r[k] = _maybe(r.get(k))
        for k in ('gsc_pages', 'variants'):
            try:
                r[k] = json.loads(r.get(k) or '[]')
            except ValueError:
                r[k] = []
    return rows


# ---------------------------------------------------------------- 8/9. keyword -> page map

FIT = {'brand': ['home'], 'brand-intent': ['home', 'contact', 'offers', 'booking'],
       'room-offer': ['room', 'rooms', 'offer', 'offers'], 'landmark': ['location', 'home'],
       'feature': ['facilities', 'spa-wellness', 'dining', 'meetings-events', 'weddings', 'home'],
       'question': ['faq', 'blog-post', 'blog-list'], 'seasonal': ['offer', 'offers', 'blog-post'],
       'generic': ['home']}
GAP_PAGE = {'brand': 'home', 'brand-intent': 'home', 'room-offer': 'room', 'landmark': 'location',
            'feature': 'facilities', 'question': 'faq', 'seasonal': 'offer', 'generic': 'home'}


def _tokens(text):
    return {w for w in norm(text).split() if len(w) > 2}


def _page_tokens(page):
    return _tokens(f"{page.get('title', '')} {page.get('h1', '')} "
                   f"{languages.path_of(page.get('url', '')).replace('-', ' ').replace('/', ' ')}")


def common_words(pages, share=0.3):
    """Words on many of the pages (the city, the hotel's name): they say nothing about which page fits."""
    from collections import Counter
    c = Counter(w for p in pages for w in _page_tokens(p))
    n = max(len(pages), 1)
    return {w for w, k in c.items() if n >= 4 and k / n >= share}


def similarity(keyword, page, ignore=frozenset()):
    k = _tokens(keyword) - set(ignore)
    p = _page_tokens(page)
    return len(k & p) / len(k) if k else 0.0


def choose_page(r, lang, pages, all_pages, cfg):
    """(target page, flags, evidence) for one kept keyword in the market's language. pages: the hotel's pages in
    that language; all_pages: in every language."""
    flags, ev = [], ''
    gp = [p for p in r.get('gsc_pages') or [] if p.get('impressions')]
    ours = {p['url']: p for p in all_pages}
    gp_ours = [p for p in gp if p['page'] in ours]
    total = sum(p['impressions'] for p in gp_ours)
    c = cfg['conflict']
    competing = [p for p in gp_ours if total and p['impressions'] >= c['min_impressions']
                 and p['impressions'] / total >= c['min_share']]
    if len(competing) >= 2:
        flags.append('conflict')
    in_lang = {p['url']: p for p in pages}
    gsc_hit = next((p['page'] for p in gp_ours if p['page'] in in_lang), None)
    if gsc_hit:
        return gsc_hit, flags, 'Search Console already shows this page for the search'
    fits = FIT.get(r['type'], ['home'])
    ignore = common_words(pages)
    unclear = []
    for t in fits:
        cands = [p for p in pages if p['page_type'] == t]
        if not cands:
            continue
        scored = sorted(((similarity(r['keyword'], p, ignore), p['url']) for p in cands), key=lambda x: (-x[0], x[1]))
        best = scored[0]
        # a seasonal or question search that matches no offer / post by its own words: not any offer at all
        if best[0] == 0 and r['type'] in ('seasonal', 'question') and len(cands) > 1:
            unclear.append(t)
            continue
        if len(cands) > 1 and (best[0] == 0 or (len(scored) > 1 and scored[1][0] == best[0])):
            flags.append('ambiguous')
            ev = f'{len(cands)} {t} pages fit and none matches the words clearly'
        else:
            ev = f'page type {t}' + (f', title / heading words match ({best[0]:.0%})' if best[0] else '')
        return best[1], flags, ev
    if unclear:
        flags.append('gap')
        return '', flags, (f'none of the {"/".join(unclear)} pages is about it (only the city or hotel name in '
                           'common): a page or post of its own')
    other = [p for p in all_pages if p['page_type'] in fits and p['lang'] != lang]
    if other:
        flags.append('missing-language')
        return '', flags, f'only in another language: {other[0]["url"]}'
    flags.append('gap')
    return '', flags, f'no {GAP_PAGE.get(r["type"], "suitable")} page in this language'


def _action(r, target, flags):
    if 'gap' in flags:
        return 'create page'
    if 'missing-language' in flags:
        return 'translate page'
    if 'conflict' in flags:
        return 'merge'
    pos, cur = r.get('position'), r.get('current_page')
    if pos and pos <= 3 and cur == target:
        return 'keep'
    return 'optimise'


MAP_COLUMNS = ['market', 'lang', 'keyword', 'english', 'type', 'volume', 'score', 'priority', 'current_position',
               'current_page', 'target_page', 'action', 'flags', 'evidence', 'other_language_page', 'why',
               'edit_reason']


def build_keyword_map(domain, slug):
    """keyword-map.csv for every market with a scored.csv: for each kept keyword, the page in the market's language
    that should own it, the action, and flags (gap, missing-language, conflict, ambiguous). Saved edits
    (save_keyword_map_edits) are applied on top."""
    ctx = context(domain, slug)
    cfg = config()
    hdir = ctx['hotel_dir']
    all_pages = [{**r, 'page': r['url']} for r in group.page_rows(ctx['crawl'])
                 if r['hotel'] == slug and str(r['indexable']).lower() == 'true']
    edits = (_json_read(hdir / 'keyword-map-edits.json', {}) or {}).get('edits') or {}
    rows = []
    for kdir in sorted((hdir / 'keywords').glob('*-*')):
        scored = load_scored(kdir)
        if not scored:
            continue
        mid = kdir.name
        lang = mid.split('-')[0]
        pages = [p for p in all_pages if p['lang'] == lang]
        for r in scored:
            gp = [p for p in r['gsc_pages'] if p.get('impressions')]
            r['current_page'] = gp[0]['page'] if gp else ''
            target, flags, ev = choose_page(r, lang, pages, all_pages, cfg)
            other = ev.split(': ', 1)[1] if ev.startswith('only in another language') else ''
            row = {'market': mid, 'lang': lang, 'keyword': r['keyword'], 'english': r.get('english', ''),
                   'type': r['type'], 'volume': int(r['volume']), 'score': r['score'], 'priority': r['priority'],
                   'current_position': r.get('position') or '', 'current_page': r['current_page'],
                   'target_page': target, 'action': _action(r, target, flags), 'flags': ' '.join(flags),
                   'evidence': ev, 'other_language_page': other, 'why': r['why'], 'edit_reason': ''}
            e = edits.get(f'{mid}|{norm(r["keyword"])}')
            if e:
                row.update({k: e[k] for k in ('target_page', 'action') if e.get(k) is not None})
                row['flags'] = ' '.join(x for x in flags if x not in ('ambiguous', 'conflict')) + ' resolved'
                row['edit_reason'] = e['reason']
            rows.append(row)
    if not rows:
        raise Skip('no scored markets yet: run keyword_score first')
    rows.sort(key=lambda r: (r['market'], -r['score']))
    f = _csv_write(hdir / 'keyword-map.csv', rows, MAP_COLUMNS, {'generated_on': today()})
    open_rows = [r for r in rows if re.search(r'\b(ambiguous|conflict)\b', r['flags'])
                 and 'resolved' not in r['flags']]
    return {'file': f, 'rows': len(rows), 'actions': dict(Counter(r['action'] for r in rows)),
            'flags': dict(Counter(x for r in rows for x in r['flags'].split())),
            'to_resolve': [{k: r[k] for k in ('market', 'keyword', 'type', 'flags', 'current_page', 'target_page',
                                              'evidence')} for r in open_rows[:40]],
            'next': 'Resolve the ambiguous / conflict rows with save_keyword_map_edits, then save_tracked_keywords.'
            if open_rows else 'save_tracked_keywords per market'}


def save_keyword_map_edits(domain, slug, edits):
    """Claude's choices for ambiguous / conflict rows: [{market, keyword, target_page, action, reason}]. Kept in
    keyword-map-edits.json and applied every time the map is rebuilt."""
    ctx = context(domain, slug)
    f = ctx['hotel_dir'] / 'keyword-map-edits.json'
    saved = (_json_read(f, {}) or {}).get('edits') or {}
    for e in edits or []:
        if not str(e.get('reason', '')).strip():
            raise ValueError(f'"{e.get("keyword")}": every edit needs a short reason')
        if e.get('action') and e['action'] not in ACTIONS:
            raise ValueError(f'action must be one of {", ".join(ACTIONS)}')
        mid = market_id(parse_market(e.get('market', '')))
        saved[f'{mid}|{norm(e.get("keyword", ""))}'] = {
            'market': mid, 'keyword': e.get('keyword'), 'target_page': e.get('target_page'),
            'action': e.get('action'), 'reason': str(e['reason']).strip(), 'saved_on': today()}
    _json_write(f, {'generated_on': today(), 'edits': saved})
    res = build_keyword_map(domain, slug)
    return {'edits': len(saved), 'map': res}


# ---------------------------------------------------------------- 10. tracked set

def save_tracked_keywords(domain, slug, market, keywords_list):
    """15-30 keywords to follow in this market: every main brand term (brand, relevance 3) plus the best non-brand
    terms per type. Saved with today's Search Console position as the baseline."""
    ctx = context(domain, slug, market)
    cfg = config()['tracked']
    scored = {norm(r['keyword']): r for r in load_scored(ctx['kdir'])}
    if not scored:
        raise Skip('no scored.csv for this market: run keyword_score first')
    want = list(dict.fromkeys(norm(k) for k in keywords_list or [] if str(k).strip()))
    unknown = [k for k in want if k not in scored]
    if unknown:
        raise ValueError('not kept keywords of this market: ' + ', '.join(unknown[:10]))
    brands = [n for n, r in scored.items() if r['type'] == 'brand' and int(r['relevance']) == 3]
    missing = [scored[n]['keyword'] for n in brands if n not in want]
    if missing:
        raise ValueError('every main brand term must be tracked; missing: ' + ', '.join(missing))
    lo, hi = cfg['min'], cfg['max']
    if not (min(lo, len(scored)) <= len(want) <= hi):
        raise ValueError(f'track {lo} to {hi} keywords per market (got {len(want)}; fewer only when the market has '
                         'fewer kept keywords)')
    warnings = []
    for t in sorted({r['type'] for r in scored.values()} - {'brand', 'brand-intent'}):
        if not any(scored[n]['type'] == t for n in want):
            warnings.append(f'no {t} keyword tracked')
    f = ctx['hotel_dir'] / 'tracked.json'
    data = _json_read(f, {}) or {}
    data.setdefault('markets', {})
    data['generated_on'] = today()
    data['markets'][ctx['mid']] = {
        'market': ctx['mid'], 'saved_on': today(), 'baseline_date': today(),
        'baseline_source': 'Search Console average position, last 16 months (snapshot)',
        'keywords': [{'keyword': scored[n]['keyword'], 'type': scored[n]['type'], 'english': scored[n].get('english',
                                                                                                         ''),
                      'volume': int(scored[n]['volume']), 'baseline_position': scored[n].get('position'),
                      'serp_position': scored[n].get('serp_position')} for n in want]}
    _json_write(f, data)
    return {'file': str(f), 'market': ctx['mid'], 'tracked': len(want), 'warnings': warnings}


# ---------------------------------------------------------------- 11. document

def pos_text(pos, none='not seen'):
    """A Search Console average position for people: whole numbers (14.2 -> 14), at least 1."""
    return str(max(1, int(round(pos)))) if pos else none


def day_text(iso):
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso or '?')
    return f'{d.day} {MONTHS[d.month - 1]} {d.year}'


def _path_only(url):
    return urlparse(url).path or url if url else ''


ACTION_TEXT = {'keep': 'Keep as it is', 'optimise': 'Improve this page for the search',
               'create page': 'Create a page', 'translate page': 'Translate the page', 'merge': 'Merge the two pages'}


def _yandex(mid):
    return wordstat.used_for(parse_market(mid))


def searches_text(google, yandex=0):
    """Google and Yandex counts measure different things: shown side by side, never added."""
    if not yandex:
        return nice(google)
    return (f'{nice(google)} + ' if google else '') + f'{nice(yandex)} (Yandex)'


def _mk_searches(mk):
    return searches_text(0, mk['searches']) if mk['source'] == 'yandex' else nice(mk['searches'])


def _pages_to_make(rows):
    """Map rows that need a new or translated page, grouped: one entry per page to make."""
    groups = {}
    for r in rows:
        if r['action'] not in ('create page', 'translate page'):
            continue
        if r['action'] == 'translate page':
            key = (r['action'], r['lang'], r['other_language_page'])
            label = f"{lang_name(r['lang'])} version of {_path_only(r['other_language_page'])}"
        else:
            key = (r['action'], r['lang'], GAP_PAGE.get(r['type'], 'page'))
            label = f"{lang_name(r['lang'])} {GAP_PAGE.get(r['type'], 'page').replace('-', ' ')} page"
        g = groups.setdefault(key, {'key': '|'.join(key), 'action': r['action'], 'lang': r['lang'], 'page': label,
                                    'keywords': [], '_rows': [], 'markets': set()})
        g['keywords'].append(r['keyword'])
        g['_rows'].append(r)
        g['markets'].add(r['market'])
    out = []
    for g in groups.values():
        g['markets'] = sorted(g['markets'])
        rs = g.pop('_rows')
        g['searches'] = sum(int(_num(r['volume'])) for r in rs if not _yandex(r['market']))
        g['searches_yandex'] = wordstat.net_total([r for r in rs if _yandex(r['market'])], norm)
        out.append(g)
    return sorted(out, key=lambda g: (g['action'], -max(g['searches'], g['searches_yandex'])))


def hotel_data(domain, slug):
    """Every number the document shows for one hotel, from the files of the steps before."""
    ctx = context(domain, slug)
    hdir, h = ctx['hotel_dir'], ctx['hotel']
    mrows = _csv_read(hdir / 'keyword-map.csv')
    tracked = (_json_read(hdir / 'tracked.json', {}) or {}).get('markets') or {}
    markets_out = []
    for kdir in sorted((hdir / 'keywords').glob('*-*')):
        scored = load_scored(kdir)
        if not scored:
            continue
        mid = kdir.name
        lang, cc = mid.split('-')
        src = _json_read(kdir / 'sources.json', {}) or {}
        brand = sorted([r for r in scored if r['type'] == 'brand'], key=lambda r: -r['volume'])
        b = brand[0] if brand else None
        clicks = sum(q.get('clicks', 0) for q in (src.get('gsc_country') or {}).get('queries') or []) or \
            sum(q.get('clicks', 0) for q in (src.get('gsc_language') or {}).get('queries') or [])
        serp_data = (_json_read(kdir / 'serp.json', {}) or {}).get('results') or {}
        ota_above = []
        for r in brand:
            e = serp_data.get(r['keyword']) or {}
            for side in ('market', 'city'):
                x = e.get(side) or {}
                above = [a for a in x.get('above') or []
                         if any(n in a.get('domain', '') for n in ('booking', 'expedia', 'agoda', 'trip', 'hotels'))]
                if above and (x.get('position') or 99) > 1:
                    ota_above.append({'keyword': r['keyword'], 'from': side, 'position': x.get('position'),
                                      'above': above[0]['domain']})
        markets_out.append({
            'market': mid, 'country': cc, 'country_name': country_name(cc), 'lang': lang, 'lang_name': lang_name(lang),
            'source': 'yandex' if _yandex(mid) else 'google',
            'searches': wordstat.net_total(scored, norm) if _yandex(mid) else sum(int(r['volume']) for r in scored),
            'clicks': int(clicks),
            'brand_keyword': b['keyword'] if b else '', 'brand_position': (b.get('serp_position') or b.get('position'))
            if b else None,
            'top': [{k: r.get(k) for k in ('keyword', 'english', 'type', 'volume', 'position', 'peak', 'score',
                                           'priority', 'why')} for r in scored[:15]],
            'ota_above_brand': ota_above, 'serp_checked': bool(serp_data),
            'data_dates': src.get('data_dates') or {}, 'gsc_country_status': (src.get('gsc_country') or {})
            .get('status', '')})
    for mk in markets_out:
        target = {r['keyword']: r for r in mrows if r['market'] == mk['market']}
        for t in mk['top']:
            m = target.get(t['keyword']) or {}
            t['target_page'] = _path_only(m.get('target_page', ''))
            t['action'] = m.get('action', '')
    conflicts = [r for r in mrows if 'conflict' in r['flags'].split() and 'resolved' not in r['flags']]
    missing = Counter(r['lang'] for r in mrows if 'missing-language' in r['flags'].split())
    return {'slug': slug, 'hotel': h['name'], 'city': h.get('city', ''), 'destination': h.get('destination', ''),
            'markets_in_site_json': [market_id(m) for m in h.get('markets') or []], 'markets': markets_out,
            'pages_to_make': _pages_to_make(mrows), 'conflicts': [{k: r[k] for k in ('market', 'keyword', 'current_page',
                                                                                     'evidence')} for r in conflicts],
            'missing_languages': dict(missing), 'tracked': tracked,
            'map_actions': dict(Counter(r['action'] for r in mrows)), 'keywords_kept': len(mrows)}


NARRATIVE_NEEDS = ('summary (5 to 7 bullet points), a one-line brief per page to make (keys in pages_to_make), and '
                   'the English meaning of every non-English keyword shown (meanings)')


def _missing_meanings(data, meanings):
    out = []
    for mk in data['markets']:
        if mk['lang'] == 'en':
            continue
        for t in mk['top']:
            if plain_english(t['keyword']):
                continue                    # an English search kept in another market is its own meaning
            if not (t.get('english') or meanings.get(t['keyword'])):
                out.append(t['keyword'])
    return sorted(set(out))


def plain_english(text):
    """Latin letters only, with no accents (and digits, spaces, punctuation): read as English as written."""
    s = str(text or '')
    return bool(re.search(r'[A-Za-z]', s)) and all(c.isascii() for c in s)


def lint_narrative(texts):
    """copylint on the words Claude wrote, plus the document's own rules (no em dashes, rounded numbers)."""
    from . import copylint
    units = [{'kind': 'copy', 'text': t, 'where': where} for where, t in texts if t]
    rep = copylint.report_units(units)
    problems = list(rep['problems'])
    for where, t in texts:
        if '—' in str(t):
            problems.append(f'{where}: em dash; use a comma, colon or full stop')
        for n in re.findall(r'\b\d{1,3}(?:,\d{3})+\b|\b\d{4,}\b', str(t)):
            v = int(n.replace(',', ''))
            if v >= 1000 and not 1900 <= v <= 2100 and nice(v) != f'{v:,}':
                problems.append(f'{where}: round {n} (write {nice(v)})')
    return problems, rep['warnings']


def _doc_hotel(data, narr, day):
    """The list-PDF JSON for one hotel (pdf.py: list.html.j2)."""
    meanings = narr.get('meanings') or {}
    briefs = narr.get('briefs') or {}
    en = lambda t: t.get('english') or meanings.get(t['keyword']) or (t['keyword'] if plain_english(t['keyword'])  # noqa: E731
                                                                       else '')
    sources = {m['source'] for m in data['markets']}
    secs = []
    secs.append({'title': 'Summary', 'blocks': [{'ul': narr['summary']}]})
    rows = []
    for mk in sorted(data['markets'], key=lambda m: -m['searches']):
        top = mk['top'][0] if mk['top'] else None
        bp = mk['brand_position']
        rows.append([f"{mk['country_name']}", mk['lang_name'], _mk_searches(mk), nice(mk['clicks']),
                     pos_text(bp), top['keyword'] if top else '',
                     (en(top) if mk['lang'] != 'en' else '') if top else ''])
    secs.append({'title': 'Markets', 'why': 'Where guests search from, in which language, and how much. "Searches '
                 'a month" adds up the searches we kept for this hotel ('
                 + ('Google Ads estimates, rounded).' if 'google' in sources else 'rounded).')
                 + (' Russia is counted on Yandex, in a different way, so do not compare it with the Google '
                    'markets.' if 'yandex' in sources else ''),
                 'blocks': [{'table': {'columns': ['Market', 'Language', 'Searches a month', 'Your clicks (Google)',
                                                   'Your name: position', 'Top opportunity', 'In English'],
                                       'rows': rows}}]})
    for mk in sorted(data['markets'], key=lambda m: -m['searches']):
        cols = ['Search', 'Searches a month', 'You rank now', 'Page that should rank', 'What to do']
        if mk['lang'] != 'en':
            cols.insert(1, 'In English')
        trows = []
        for t in mk['top']:
            pos = t.get('position')
            row = [t['keyword'], nice(t['volume']) + (f" ({t['peak']})" if t.get('peak') else ''),
                   pos_text(pos, 'not yet'), f"`{t['target_page']}`" if t.get('target_page') else 'none yet',
                   ACTION_TEXT.get(t.get('action'), t.get('action') or '')]
            if mk['lang'] != 'en':
                row.insert(1, en(t))
            trows.append(row)
        secs.append({'title': f"Top opportunities: {mk['country_name']} ({mk['lang_name']})",
                     'blocks': [{'table': {'columns': cols, 'rows': trows}}]})
    pm = data['pages_to_make']
    blocks = []
    for action in ('create page', 'translate page'):
        group_ = [g for g in pm if g['action'] == action]
        if not group_:
            continue
        blocks.append({'h3': 'Pages to create' if action == 'create page' else 'Pages to translate'})
        blocks.append({'table': {'columns': ['Page', 'Searches it would serve', 'Searches a month', 'Brief'],
                                 'rows': [[g['page'], ', '.join(g['keywords'][:6]) +
                                           (f" and {len(g['keywords']) - 6} more" if len(g['keywords']) > 6 else ''),
                                           searches_text(g['searches'], g['searches_yandex']), briefs.get(g['key'], '')] for g in group_]}})
    if not blocks:
        blocks = [{'p': 'No new or translated pages are needed for the searches we kept.'}]
    secs.append({'title': 'Pages to create or translate', 'blocks': blocks})
    probs = []
    for c in data['conflicts']:
        probs.append(f"**Two of your pages compete** for \"{c['keyword']}\" ({c['market']}). Google cannot tell which "
                     f"one to show, so both rank lower.")
    for lang, n in sorted(data['missing_languages'].items()):
        probs.append(f'**{lang_name(lang)} pages missing:** {n} searches in {lang_name(lang)} have a page only in '
                     'another language.')
    for mk in data['markets']:
        for o in mk['ota_above_brand']:
            probs.append(f"**A booking site ranks above you for your own name** in {mk['country_name']} "
                         f"(\"{o['keyword']}\": {o['above']} is above you).")
    secs.append({'title': 'Problems found', 'blocks': [{'ul': probs}] if probs else
                 [{'p': 'No competing pages, missing language versions or booking sites above your name were found.'}]})
    trk = []
    for mid, t in sorted(data['tracked'].items()):
        for k in t['keywords']:
            bp = k.get('baseline_position')
            trk.append([mid, k['keyword'], k.get('english') or meanings.get(k['keyword'], ''), k['type'],
                        pos_text(bp)])
    secs.append({'title': 'What we will track', 'why': 'Checked every month against today\'s position (the '
                 'baseline). Position is Google\'s average for the search, from Search Console.',
                 'blocks': [{'table': {'columns': ['Market', 'Search', 'In English', 'Type', 'Today'],
                                       'rows': trk}}] if trk else [{'p': 'No tracked set saved yet.'}]})
    dates = next((m['data_dates'] for m in data['markets'] if m['data_dates']), {})
    serp_any = any(m['serp_checked'] for m in data['markets'])
    area = (data['destination'] or '').replace('-', ' ').title() or "the hotel's area"
    method = [f"Search Console: your own Google data from {day_text(dates.get('from'))} to {day_text(dates.get('to'))}, per "
              'language and, where available, from each market\'s country.',
              *(['Keyword Planner (Google Ads): searches a month in each market\'s country and language. These are '
                 'Google\'s estimates, rounded, averaged over 12 months.'] if 'google' in sources else []),
              *(['Yandex Wordstat (wordstat.yandex.ru): searches in Russia in the last month that contain the words, '
                 'so a short search includes the longer ones. Totals leave out that overlap where we can see it. '
                 'Positions are from Google; we did not check positions on Yandex.'] if 'yandex' in sources else []),
              f"Markets: {', '.join(m['market'] for m in data['markets'])}. They start from the usual guest countries "
              f"for {area} and were confirmed when the site was set up.",
              'Each search was scored by how often it is searched, how well it describes the hotel, and how '
              'close the hotel is to page one.',
              'Exact page-one positions were checked with a paid ranking tool.' if serp_any else
              'Exact page-one positions were not checked (no paid ranking check). Positions are Google\'s averages.',
              'We do not promise rankings: Google decides them.']
    secs.append({'title': 'How this was done', 'blocks': [{'ul': method}]})
    return {'hotel': data['hotel'], 'title': 'Keyword Research', 'date': day, 'sections': secs,
            'subtitle': f"{len(data['markets'])} markets · {data['keywords_kept']} searches kept",
            'footer': 'Prepared by MetaHotels. Questions about this list: reply to the email it came with.'}


def _doc_group(datas, narr, day, group_name):
    secs = [{'title': 'Summary', 'blocks': [{'ul': narr['summary']}]}]
    rows = []
    for d in datas:
        bps = [m['brand_position'] for m in d['markets'] if m['brand_position']]
        rows.append([d['hotel'], str(len(d['markets'])), searches_text(*(
                         sum(m['searches'] for m in d['markets'] if m['source'] == s) for s in ('google', 'yandex'))),
                     f"{sum(1 for b in bps if b <= 1.5)} of {len(d['markets'])}" if d['markets'] else '',
                     str(len(d['pages_to_make']))])
    secs.append({'title': 'Hotels', 'blocks': [{'table': {'columns': ['Hotel', 'Markets', 'Searches a month',
                                                                      'Own name at position 1', 'Pages to make'],
                                                          'rows': rows}}]})
    mids = sorted({m['market'] for d in datas for m in d['markets']})
    heat = [[d['hotel']] + [next((_mk_searches(m) for m in d['markets'] if m['market'] == x), '0')
                            for x in mids] for d in datas]
    secs.append({'title': 'Searches a month by hotel and market', 'blocks': [{'table': {'columns': ['Hotel'] + mids,
                                                                                         'rows': heat}}]})
    shared = Counter(lang for d in datas for lang in d['missing_languages'])
    gaps = [f'No {lang_name(l)} pages for some searches on {n} of {len(datas)} hotels.' for l, n in shared.most_common()
            if n >= 2]
    secs.append({'title': 'Shared gaps', 'blocks': [{'ul': gaps}] if gaps else
                 [{'p': 'No language gap shared by two or more hotels.'}]})
    return {'hotel': group_name, 'title': 'Group Keyword Summary', 'date': day, 'sections': secs,
            'footer': 'Prepared by MetaHotels.'}


def _xlsx(path, datas, day):
    """The Chrome task list: Summary, Opportunities, Keyword map, Pages to create, Tracked, Method."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    head = PatternFill('solid', fgColor='12355B')

    def sheet(name, columns, rows, widths=None):
        ws = wb.create_sheet(name)
        ws.append(columns)
        for c in ws[1]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = head
        for r in rows:
            ws.append([('' if v is None else v) for v in r])
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if isinstance(c.value, str) and script_of(c.value) in ('arabic', 'hebrew'):
                    c.alignment = Alignment(horizontal='right', readingOrder=2, wrap_text=True)
        ws.freeze_panes = 'A2'
        if rows:
            ws.auto_filter.ref = f'A1:{get_column_letter(len(columns))}{len(rows) + 1}'
        for i, col in enumerate(columns, 1):
            w = (widths or {}).get(col) or min(60, max([len(str(col))] + [len(str(r[i - 1])) for r in rows[:200]
                                                                          if i - 1 < len(r)]) + 2)
            ws.column_dimensions[get_column_letter(i)].width = w
        return ws

    summary, opp, kmap, pages, trk = [], [], [], [], []
    for d in datas:
        for m in d['markets']:
            summary.append([d['hotel'], m['market'], m['country_name'], m['lang_name'], m['searches'], m['clicks'],
                            m['brand_keyword'], m['brand_position']])
        hdir = group.hotel_dir(d['domain'], d['slug'])
        for kdir in sorted((hdir / 'keywords').glob('*-*')):
            for r in load_scored(kdir):
                opp.append([d['hotel'], kdir.name, r['keyword'], r.get('english', ''), r['type'], r['intent'],
                            int(r['volume']), r.get('peak', ''), r.get('position'), r['bing_impressions'],
                            r['bing_position'], r['score'], r['priority'], r['why']])
        for r in _csv_read(hdir / 'keyword-map.csv'):
            kmap.append([d['hotel'], r['market'], r['keyword'], r['english'], r['type'], int(_num(r['volume'])),
                         r['priority'], r['current_position'], r['current_page'], r['target_page'], r['action'],
                         r['flags'], r['evidence']])
        for g in d['pages_to_make']:
            pages.append([d['hotel'], g['action'], g['page'], ', '.join(g['markets']), g['searches'], g['searches_yandex'],
                          ', '.join(g['keywords']), (d.get('briefs') or {}).get(g['key'], '')])
        for mid, t in sorted(d['tracked'].items()):
            for k in t['keywords']:
                trk.append([d['hotel'], mid, k['keyword'], k.get('english', ''), k['type'], k['volume'],
                            k.get('baseline_position'), t['baseline_date']])
    sheet('Summary', ['Hotel', 'Market', 'Country', 'Language', 'Searches a month', 'Your clicks', 'Brand search',
                      'Brand position'], summary)
    sheet('Opportunities', ['Hotel', 'Market', 'Keyword', 'In English', 'Type', 'Intent', 'Searches a month', 'Peak',
                            'Position now', 'Bing impressions', 'Bing position', 'Score', 'Priority', 'Why'], opp, {'Why': 70})
    sheet('Keyword map', ['Hotel', 'Market', 'Keyword', 'In English', 'Type', 'Searches a month', 'Priority',
                          'Position now', 'Page now', 'Target page', 'Action', 'Flags', 'Evidence'], kmap)
    sheet('Pages to create', ['Hotel', 'Action', 'Page', 'Markets', 'Searches a month (Google)',
                              'Searches a month (Yandex)', 'Keywords', 'Brief'], pages,
          {'Keywords': 60, 'Brief': 60})
    sheet('Tracked', ['Hotel', 'Market', 'Keyword', 'In English', 'Type', 'Searches a month', 'Baseline position',
                      'Baseline date'], trk)
    sheet('Method', ['Item', 'Detail'], [
        ['Searches a month', 'Google Ads Keyword Planner estimate, 12-month average, for the market\'s country and '
                             'language. Rounded by Google.'],
        ['Searches a month, ru-RU', 'Yandex Wordstat: searches in the last month containing the words. Counts '
                                    'overlap: do not add them up or compare them with Google.'],
        ['Bing impressions', 'How often Bing showed results for the search in the market, about the last 4 weeks. Not '
                             'searches: do not add them to Google. Empty when Bing gave no figure or has no key.'],
        ['Bing position', 'Bing Webmaster average position, last 90 days, whole site and every country.'],
        ['Position', 'Search Console average position (16 months) unless a paid ranking check was run.'],
        ['Score', 'log10(searches + 10) x relevance x chance to win; weights in data/keyword-scoring.json.'],
        ['Priority', 'High = top 20% of scores in the market, medium = next 40%, low = the rest.'],
        ['Generated', day]], {'Detail': 100})
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return str(path)


def build_keyword_document(domain, slug=None, narrative=None, render_pdf=True):
    """The deliverables in <domain>/keyword-research-<date>/. Without narrative: writes keyword-research.json with
    every number and returns what Claude must write (needs). With narrative: lints it, then renders a PDF per
    hotel (+ a group summary when slug is empty on a group site), one XLSX and the JSON.
    narrative: {"hotels": {slug: {"summary": [...], "briefs": {page key: text}, "meanings": {keyword: english}}},
                "group": {"summary": [...]}}"""
    reg = group.load(domain)
    if not reg:
        raise Skip('no site.json: run /hotel-seo-lite initiate-seo first')
    slugs = [slug] if slug else [h['slug'] for h in reg['hotels']]
    day = today()
    out_dir = paths.resolve(domain) / f'keyword-research-{day}'
    datas, skipped = [], []
    for s in slugs:
        try:
            d = hotel_data(domain, s)
        except Skip as e:
            skipped.append(f'{s}: {e}')
            continue
        if not d['markets']:
            skipped.append(f'{s}: no scored markets')
            continue
        d['domain'] = domain
        datas.append(d)
    if not datas:
        raise Skip('nothing to put in the document: ' + '; '.join(skipped))
    is_group = reg['type'] == 'group' and not slug
    group_name = reg['group'].get('name') or languages.host_of(domain)
    doc_json = out_dir / 'keyword-research.json'
    payload = {'generated_on': day, 'domain': domain, 'type': reg['type'], 'hotels': datas,
               'narrative': narrative or {}, 'skipped': skipped}
    if not narrative:
        _json_write(doc_json, payload)
        needs = {d['slug']: {'summary': '5 to 7 bullet points',
                             'briefs': {g['key']: f"{g['page']}: {', '.join(g['keywords'][:5])}"
                                        for g in d['pages_to_make']},
                             'meanings': _missing_meanings(d, {})} for d in datas}
        return {'draft': str(doc_json), 'needs': needs, 'group_summary_needed': is_group,
                'what_to_write': NARRATIVE_NEEDS,
                'next': 'Write the narrative (references/keywords.md, Document), then call build_keyword_document '
                        'again with narrative.'}
    texts, problems = [], []
    for d in datas:
        n = (narrative.get('hotels') or {}).get(d['slug']) or {}
        if not 5 <= len(n.get('summary') or []) <= 7:
            problems.append(f"{d['hotel']}: the summary needs 5 to 7 bullet points")
        miss = _missing_meanings(d, n.get('meanings') or {})
        if miss:
            problems.append(f"{d['hotel']}: English meaning missing for: {', '.join(miss[:15])}")
        missing_briefs = [g['key'] for g in d['pages_to_make'] if not (n.get('briefs') or {}).get(g['key'])]
        if missing_briefs:
            problems.append(f"{d['hotel']}: brief missing for: {', '.join(missing_briefs[:10])}")
        texts += [(f"{d['hotel']} summary {i + 1}", t) for i, t in enumerate(n.get('summary') or [])]
        texts += [(f"{d['hotel']} brief {k}", t) for k, t in (n.get('briefs') or {}).items()]
        d['briefs'] = n.get('briefs') or {}
    if is_group:
        gs = (narrative.get('group') or {}).get('summary') or []
        if not gs:
            problems.append('group summary: bullet points missing')
        texts += [(f'group summary {i + 1}', t) for i, t in enumerate(gs)]
    lint_problems, lint_warnings = lint_narrative(texts)
    problems += lint_problems
    if problems:
        return {'rendered': False, 'problems': problems, 'warnings': lint_warnings,
                'next': 'Fix these in the narrative and call build_keyword_document again.'}
    from . import pdf
    files = []
    docs = []
    for d in datas:
        n = narrative['hotels'][d['slug']]
        doc = _doc_hotel(d, n, day)
        docs.append(doc)
        if render_pdf:
            files.append(pdf.render(doc, out_dir, name=f"Keyword Research - {d['hotel']} - {day}.pdf")['file'])
    if is_group:
        gdoc = _doc_group(datas, narrative['group'], day, group_name)
        docs.append(gdoc)
        if render_pdf:
            files.append(pdf.render(gdoc, out_dir, name=f'Group Keyword Summary - {group_name} - {day}.pdf')['file'])
    for doc in docs:
        pdf.validate(doc)
    name = group_name if is_group else datas[0]['hotel']
    files.append(_xlsx(out_dir / re.sub(r'[<>:"/\\|?*]', '-', f'Keyword Research - {name} - {day}.xlsx'), datas,
                       day))
    payload['documents'] = docs
    files.append(_json_write(doc_json, payload))
    return {'rendered': True, 'files': files, 'warnings': lint_warnings, 'skipped': skipped}
