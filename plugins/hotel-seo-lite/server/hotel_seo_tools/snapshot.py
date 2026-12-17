"""initiate-seo: collect every free data source for a site once and save it, so later steps read files, not APIs.

Run after the crawl, save_group and partition_crawl. The unit is hotel x language. Per hotel (the snapshot root for a
single-hotel site, hotels/<slug>/ in a group):
  gsc/<lang>/   Search Console, 16 months: queries, pages, query-page, months, countries, devices
  gsc/all/      the same for the hotel in every language (the hotel's total)
  ga4/<lang>/   GA4, 12 months: summary, months, channels, sources, landing-pages, devices, countries, AI assistants
  ga4/all/      the same for the hotel in every language
  index/<lang>/ URL Inspection on a sample (home, rooms, then 3 more page types; at most 15 URLs)
  gbp/          Business Profile (linked by website host if not linked yet): report, photos, amenities
  places/       coordinates (profile, else geocoded) and nearby places
  totals-check.json  per-language Search Console / GA4 totals against the hotel's all/ totals
Site-wide (site/ in a group, the root for a single hotel): URL inspection of every crawled URL and Bing Webmaster.
Each language slice is exact: Search Console and GA4 are filtered with anchored regexes (the default language at "/"
excludes the other language folders), so /hotels/x/ never counts /ar/hotels/x/. Keyword research is not done here
(the keywords command); Serper (paid credits) is never called here.

Output: <domain>/snapshot-<date>/... and manifest.json (manifest_version 2): for every hotel x language and source
"ok" with its files, "skipped" with the reason in plain words, or "error" with the message. read_manifest() also
reads the older layout (one gsc/ ga4/ keywords/ per hotel).
"""
import json
import re
import traceback
from collections import Counter
from datetime import date, timedelta
from urllib.parse import quote, urlparse

import requests

from . import bing, ga4, gbp, geo, group, indexing, paths

MANIFEST_VERSION = 2
GSC_MONTHS = 16
GA4_MONTHS = 12
GSC_DIMS = {'queries': ['query'], 'pages': ['page'], 'query-page': ['query', 'page'], 'months': ['date'],
            'countries': ['country'], 'devices': ['device']}
GA4_BREAKDOWNS = {'months': ['yearMonth'], 'channels': ['sessionDefaultChannelGroup'],
                  'sources': ['sessionSource', 'sessionMedium'], 'landing-pages': ['landingPage'],
                  'devices': ['deviceCategory'], 'countries': ['country']}
GA4_METRICS = ['sessions', 'engagedSessions', 'totalUsers', 'keyEvents', 'ecommercePurchases', 'purchaseRevenue']
INDEX_SAMPLE = 15             # URL Inspection: at most this many URLs per hotel x language
INDEX_FIRST = ['home', 'rooms', 'room']
INDEX_MORE_TYPES = 3
GSC_REGEX_MAX = 4000          # Search Console answers a longer page regex (about 4,096) with HTTP 500, not an error
TOLERANCE = 0.02              # totals check: language slices may differ from all/ by 2% (rounding, (not set))


# ---------------------------------------------------------------- helpers

def _host(u):
    return urlparse(u if '//' in u else '//' + u).netloc.lower().replace('www.', '')


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
    return str(path)


def _months_back(today, months):
    return today - timedelta(days=round(months * 30.44))


class Skip(Exception):
    """A source that is not set up or does not apply: recorded as skipped, not as an error."""


# ---------------------------------------------------------------- exact slice filters

def _alts(path):
    """Forms of one path without its trailing slash, as written and percent-encoded (Search Console and GA4 can
    report a translated slug either way)."""
    p = path.rstrip('/')
    enc = quote(p, safe='/')
    return {p, enc, re.sub(r'%[0-9A-F]{2}', lambda m: m.group(0).lower(), enc)} if p else {''}


def _alt(parts):
    return parts[0] if len(parts) == 1 else '(?:' + '|'.join(parts) + ')'


def _pieces(node):
    """Regex alternatives for a prefix tree of path segments ({segment: subtree}, None where a path ends). Segments
    with the same subtree share it ('(?:ar|de)/(?:room/a|...)'), and a subtree that equals the node's other
    alternatives becomes an optional prefix ('(?:(?:ar|de)/)?(?:room/a|...)'): the language folders over the same
    slugs are written once."""
    groups = {}
    for seg, sub in node.items():
        groups.setdefault(() if sub is None else tuple(_pieces(sub)), []).append(re.escape(seg))
    heads = {sub: _alt(sorted(segs)) for sub, segs in groups.items()}

    def piece(sub):
        return heads[sub] + ('/' + _alt(list(sub)) if sub else '')
    for sub in heads:
        if sub and sorted(piece(s) for s in heads if s != sub) == list(sub):
            return [f'(?:{heads[sub]}/)?{_alt(list(sub))}']
    return sorted(piece(s) for s in heads)


def path_regex(include):
    """Paths (starting at the path) that are one of the folders: '^(?:/ar/hotels/x)(?:[/?#]|$)'. Built as a prefix
    tree, so a hotel with many room and facility pages in many languages stays far under Search Console's regex
    length limit. A folder inside another one is left out: the outer folder already matches it."""
    tree = {}
    for form in sorted({f for p in include for f in _alts(p)}, key=len):   # outer folders first
        node, segs = tree, form.split('/')
        for seg in segs[:-1]:
            node = node.setdefault(seg, {})
            if node is None:        # inside a folder already listed
                break
        else:
            node[segs[-1]] = None
    return '^(?:' + '|'.join(_pieces(tree)) + ')(?:[/?#]|$)'


def slice_paths(h, reg, lang=None):
    """(include, exclude) folders for a hotel x language slice (lang=None: the hotel in every language). exclude:
    the other languages' folders that sit inside an included folder (for the default language at "/": every other
    language folder)."""
    reg = group.upgrade(reg)
    include = list(h['paths'].get(lang, [])) if lang else group.all_paths(h)
    keep = {lang} if lang else set(h['paths'])
    exclude = sorted({l['prefix'] for l in reg['languages']['list']
                      if l['code'] not in keep and l['prefix'] != '/' and any(l['prefix'].startswith(p)
                                                                             for p in include)})
    return include, exclude


def slice_filters(site_host, include, exclude):
    """The Search Console and GA4 filters for one slice. Search Console matches the full page URL (anchored on the
    site origin, http/https and www. allowed); GA4 matches the landing page path. Both None for the whole site."""
    if not include or (include == ['/'] and not exclude):
        return {'gsc': None, 'ga4': None, 'include': '', 'exclude': ''}
    origin = r'^https?://(?:www\.)?' + re.escape(site_host)
    inc_path = path_regex(include)
    exc_path = path_regex(exclude) if exclude else ''
    gsc_inc = origin + inc_path[1:]
    gsc_exc = origin + exc_path[1:] if exc_path else ''
    gsc = [{'dimension': 'page', 'operator': 'includingRegex', 'expression': gsc_inc}]
    if gsc_exc:
        gsc.append({'dimension': 'page', 'operator': 'excludingRegex', 'expression': gsc_exc})

    def ga4_rx(rx):
        return {'filter': {'fieldName': 'landingPage',
                           'stringFilter': {'matchType': 'PARTIAL_REGEXP', 'value': rx, 'caseSensitive': False}}}
    g = ga4_rx(inc_path)
    if exc_path:
        g = {'andGroup': {'expressions': [g, {'notExpression': ga4_rx(exc_path)}]}}
    return {'gsc': [{'groupType': 'and', 'filters': gsc}], 'ga4': g, 'include': gsc_inc, 'exclude': gsc_exc}


# ---------------------------------------------------------------- Search Console

def _gsc_session():
    s = indexing._session()
    if s is None:
        raise Skip('no Search Console sign-in (run hotel-seo-auth)')
    return s


def find_gsc_property(host):
    s = _gsc_session()
    r = s.get('https://www.googleapis.com/webmasters/v3/sites', timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f'Search Console {r.status_code}: {r.text[:150]}')
    sites = [x['siteUrl'] for x in r.json().get('siteEntry', []) if x.get('permissionLevel') != 'siteUnverifiedUser']
    for cand in (f'sc-domain:{host}', f'https://{host}/', f'https://www.{host}/', f'http://{host}/',
                 f'http://www.{host}/'):
        if cand in sites:
            return cand
    return ''


def gsc_rows(prop, start, end, dims, filter_groups=None):
    """Every Search Console row for the period (paged), with the slice's filter groups (None = the whole property)."""
    for grp in filter_groups or []:
        for f in grp.get('filters', []):
            if len(f.get('expression', '')) > GSC_REGEX_MAX:
                raise RuntimeError(
                    f'page filter too long for Search Console: {len(f["expression"])} characters (its limit is about '
                    f'4,096; a longer one fails with HTTP 500). This slice lists too many separate paths in site.json.')
    s = _gsc_session()
    url = ('https://www.googleapis.com/webmasters/v3/sites/' + requests.utils.quote(prop, safe='') +
           '/searchAnalytics/query')
    rows, start_row = [], 0
    while True:
        body = {'startDate': str(start), 'endDate': str(end), 'dimensions': dims, 'rowLimit': 25000,
                'startRow': start_row}
        if filter_groups:
            body['dimensionFilterGroups'] = filter_groups
        r = s.post(url, json=body, timeout=180)
        if r.status_code != 200:
            raise RuntimeError(f'Search Console {r.status_code}: {r.text[:200]}')
        got = r.json().get('rows', [])
        rows += got
        if len(got) < 25000:
            break
        start_row += 25000
    return [{**dict(zip(dims, x.get('keys', []))), 'clicks': x.get('clicks', 0), 'impressions': x.get('impressions', 0),
             'ctr': round(x.get('ctr', 0), 4), 'position': round(x.get('position', 0), 1)} for x in rows]


def _gsc_prop(h, site_host, reg):
    prop = h.get('gsc_property') or reg['group'].get('gsc_property') or find_gsc_property(site_host)
    if not prop:
        raise Skip(f'no Search Console property for {site_host} visible to the signed-in account')
    return prop


def _gsc(prop, flt, out, today, meta):
    start, end = _months_back(today, GSC_MONTHS), today - timedelta(days=3)
    files = [_write(out / f'{name}.json', gsc_rows(prop, start, end, dims, flt['gsc']))
             for name, dims in GSC_DIMS.items()]
    files.append(_write(out / 'property.json', {'property': prop, 'filter': flt['gsc'], 'from': start, 'to': end,
                                                **meta}))
    return files, prop


# ---------------------------------------------------------------- GA4

def _ga4_prop(h, site_host, reg):
    prop = h.get('ga4_property') or reg['group'].get('ga4_property')
    if not prop:
        prop, why = ga4.find_property(site_host)
        if not prop:
            raise Skip(why)
    return prop


def _ga4(prop, flt, out, today, meta):
    start, end = _months_back(today, GA4_MONTHS), today - timedelta(days=1)
    f = flt['ga4']
    files = [_write(out / 'summary.json', ga4.period(prop, start, end, f))]
    for name, dims in GA4_BREAKDOWNS.items():
        files.append(_write(out / f'{name}.json', ga4.report(prop, start, end, dims, GA4_METRICS, f)))
    ai = ga4.report(prop, start, end, ['yearMonth', 'sessionSource', 'landingPage'], GA4_METRICS, f, ga4.AI_FILTER)
    for r in ai:
        r['assistant'] = ga4.ai_label(r['sessionSource'])
    files.append(_write(out / 'ai-assistants.json', ai))
    files.append(_write(out / 'property.json', {'property': prop, 'filter': f, 'from': start, 'to': end, **meta}))
    return files


# ---------------------------------------------------------------- URL Inspection sample

def index_sample(rows, limit=INDEX_SAMPLE):
    """Indexable pages of one hotel x language to inspect: home, rooms and room pages first, then the 3 most common
    other page types, taken in turn, up to limit."""
    rows = [r for r in rows if str(r.get('indexable')).lower() == 'true']
    by_type = {}
    for r in sorted(rows, key=lambda r: (len(r['url']), r['url'])):
        by_type.setdefault(r['page_type'], []).append(r['url'])
    picked = []
    for t in INDEX_FIRST:
        picked += by_type.get(t, [])[:max(1, limit // 5) if t == 'room' else limit]
    others = [t for t, _ in Counter({t: len(v) for t, v in by_type.items()
                                     if t not in INDEX_FIRST and t != 'other'}).most_common(INDEX_MORE_TYPES)]
    queues = [list(by_type[t]) for t in others]
    while len(picked) < limit and any(queues):
        for q in queues:
            if q and len(picked) < limit:
                picked.append(q.pop(0))
    return list(dict.fromkeys(picked))[:limit]


# ---------------------------------------------------------------- Business Profile and places

def _gbp(domain, h, site_host, out, reg):
    ok, why = gbp.configured()
    if not ok:
        raise Skip(why)
    linked = gbp.hotel_location(domain, h['slug'])
    if not linked.get('location'):
        found, ambiguous = False, ''
        first = group.default_paths(h, reg)[0]
        for key in (site_host + (first if first != '/' else ''), h['name']):
            try:
                gbp.link_hotel(domain, h['slug'], key)
                found = True
                break
            except gbp.GbpError as e:
                if 'matches 0 profiles' not in str(e):
                    ambiguous = str(e)
        if not found:
            if ambiguous:
                raise gbp.GbpError(ambiguous + ' Ask the user which one, gbp_link it, then run collect_snapshot again.')
            raise Skip(f'the signed-in account manages no Business Profile for {h["name"]} ({site_host})')
    loc = gbp.resolve_hotel(domain, h['slug'])
    rep = gbp.report(loc, out_dir=str(out), site=site_host)
    files = [_write(out / 'report.json', rep)]
    from . import gbp_lodging, gbp_media
    files.append(_write(out / 'photos.json', gbp_media.photos(loc, account=gbp.hotel_location(domain, h['slug'])
                                                              .get('account', ''))))
    files.append(_write(out / 'amenities.json', gbp_lodging.amenities(loc)))
    return files, rep


def _site_place(domain, h):
    """(lat, lon, address text) from the hotel's own Hotel / LodgingBusiness structured data in the latest crawl,
    home page first; (None, None, '') when it has none."""
    try:
        crawl = group.latest_crawl(domain)
        data = json.loads((crawl / 'crawl.json').read_text(encoding='utf-8')) if crawl else {}
    except (OSError, ValueError):
        return None, None, ''
    homes = [p for ps in (h.get('paths') or {}).values() for p in (ps if isinstance(ps, list) else [ps])]
    urls = sorted(data.get('urls') or [], key=lambda u: 0 if any(
        str(u.get('url', '')).rstrip('/').endswith(p.rstrip('/')) for p in homes) else 1)
    lat = lon = None
    adr = ''

    def walk(n):
        if isinstance(n, list):
            for x in n:
                yield from walk(x)
        elif isinstance(n, dict):
            yield n
            for x in n.get('@graph') or []:
                yield from walk(x)

    for u in urls[:200]:
        for n in walk(u.get('json_ld') or []):
            types = n.get('@type') if isinstance(n.get('@type'), list) else [n.get('@type')]
            if not set(map(str, types)) & {'Hotel', 'LodgingBusiness', 'Resort', 'Motel', 'BedAndBreakfast'}:
                continue
            g = n.get('geo') or {}
            if isinstance(g, dict) and g.get('latitude') not in (None, ''):
                try:
                    lat, lon = float(g['latitude']), float(g['longitude'])
                except (TypeError, ValueError):
                    pass
            a = n.get('address')
            if isinstance(a, dict) and not adr:
                adr = ', '.join(str(a[k]) for k in ('streetAddress', 'addressLocality', 'addressRegion',
                                                    'addressCountry') if isinstance(a.get(k), str) and a[k].strip())
            elif isinstance(a, str) and not adr:
                adr = a
            if lat is not None:
                return lat, lon, adr
    return lat, lon, adr


def _places(h, gbp_report, out, domain=''):
    """Coordinates from the profile's address, else the hotel's own structured data (geo, then address), else its
    name and city, else the city alone (marked approximate); then nearby places."""
    addr = ((gbp_report or {}).get('listing') or {}).get('address') or ''
    g = geo.geocode(addr) if addr else {}
    tried = [addr] if addr else []
    if not g.get('found') and domain:
        lat, lon, site_adr = _site_place(domain, h)
        if lat is not None:
            g = {'found': True, 'lat': lat, 'lon': lon, 'source': 'the site\'s Hotel structured data (geo)'}
        elif site_adr:
            tried.append(site_adr)
            g = geo.geocode(site_adr)
            if g.get('found'):
                g['source'] = 'the site\'s Hotel structured data (address)'
    if not g.get('found'):
        for q, approx in ((' '.join(x for x in (h['name'], h.get('city'), h.get('country')) if x), False),
                          (', '.join(x for x in (h.get('city'), h.get('country')) if x), True)):
            if not q:
                continue
            tried.append(q)
            g = geo.geocode(q)
            if g.get('found'):
                if approx:
                    g['approximate'] = True
                    g['source'] = 'the city only: the hotel itself could not be found, distances are rough'
                break
    if not g.get('found'):
        raise Skip(f'could not place {h["name"]} on the map (tried: {"; ".join(tried)})')
    files = [_write(out / 'location.json', g)]
    files.append(_write(out / 'nearby.json', geo.nearby(g['lat'], g['lon'])))
    return files


# ---------------------------------------------------------------- totals check

def _sum_gsc(f):
    rows = json.loads(f.read_text(encoding='utf-8')) if f.exists() else None
    if rows is None:
        return None
    return {'clicks': sum(r.get('clicks', 0) for r in rows), 'impressions': sum(r.get('impressions', 0) for r in rows)}


def _sum_ga4(f):
    if not f.exists():
        return None
    s = json.loads(f.read_text(encoding='utf-8'))
    return {'sessions': (s.get('all') or {}).get('sessions') or 0}


def totals_check(hdir, codes):
    """Do the language slices add up to the hotel's all/ totals (daily Search Console rows, GA4 sessions)?"""
    out = {}
    for src, rel, fn in (('search_console', 'months.json', _sum_gsc), ('ga4', 'summary.json', _sum_ga4)):
        total = fn(hdir / ('gsc' if src == 'search_console' else 'ga4') / 'all' / rel)
        parts = {c: fn(hdir / ('gsc' if src == 'search_console' else 'ga4') / c / rel) for c in codes}
        parts = {c: v for c, v in parts.items() if v is not None}
        if total is None or not parts:
            continue
        row = {'all': total, 'languages': parts, 'ok': True}
        for k, v in total.items():
            s = sum(p.get(k, 0) for p in parts.values())
            row[f'{k}_sum_of_languages'] = s
            if v and abs(s - v) / v > TOLERANCE:
                row['ok'] = False
                row['note'] = ('the languages do not add up to the hotel total: some pages of the hotel are outside '
                               'its language folders (or GA4 landing page "(not set)")')
        out[src] = row
    return out


# ---------------------------------------------------------------- manifest

def read_manifest(path):
    """A snapshot manifest in the v2 shape. Older manifests (one gsc/ ga4/ keywords/ per hotel) are read as one
    'all' slice per hotel with no language slices; their extra sources (keyword_volumes) stay under sources."""
    m = json.loads(paths.resolve(path).read_text(encoding='utf-8'))
    if m.get('manifest_version') == MANIFEST_VERSION:
        return m
    m = dict(m, manifest_version=1, hotels=dict(m.get('hotels') or {}))
    for slug, h in m['hotels'].items():
        src = dict(h.get('sources') or {})
        allslice = {k: src.pop(k) for k in ('search_console', 'ga4') if k in src}
        paths_ = h.get('paths') or ['/']
        m['hotels'][slug] = dict(h, sources=src, all=allslice, languages={},
                                 paths=paths_ if isinstance(paths_, dict) else {'?': paths_})
    m.setdefault('languages', None)
    return m


def _status_count(node, counts):
    if isinstance(node, dict):
        if 'status' in node and isinstance(node['status'], str):
            counts[node['status']] = counts.get(node['status'], 0) + 1
            return
        for v in node.values():
            _status_count(v, counts)


def _not_ok(node, prefix, out):
    if isinstance(node, dict):
        if isinstance(node.get('status'), str):
            if node['status'] != 'ok':
                out[prefix] = node.get('reason') or node.get('error')
            return
        for k, v in node.items():
            if k in ('files', 'paths', 'markets', 'totals_check'):
                continue
            _not_ok(v, f'{prefix}/{k}' if prefix else k, out)


# ---------------------------------------------------------------- run

def collect(domain, crawl_dir, progress=None):
    """Every source for every hotel x language of the saved site (site.json), then site-wide ones. Never raises for
    one source: each lands in the manifest as ok / skipped / error."""
    say = progress or (lambda m: None)
    reg = group.load(domain)
    if not reg:
        raise ValueError(f'no site.json in {domain}: run detect_hotels and save_group first')
    crawl = paths.resolve(crawl_dir)
    rows = group.page_rows(crawl)
    if not rows:
        raise ValueError(f'no pages.csv in {crawl}: run partition_crawl first')
    today = date.today()
    root = paths.resolve(domain) / f'snapshot-{today.isoformat()}'
    site_host = _host(reg['group'].get('site') or domain)
    manifest = {'manifest_version': MANIFEST_VERSION, 'domain': domain, 'site': site_host, 'date': today.isoformat(),
                'crawl_dir': str(crawl), 'pages_csv': str(crawl / 'pages.csv'),
                'translations': str(crawl / 'translations.json'), 'type': reg['type'],
                'languages': reg['languages'], 'hotels': {}, 'site_wide': {}}

    def run(bucket, name, fn):
        say(f'{name}...')
        try:
            res = fn()
            files = res[0] if isinstance(res, tuple) else res
            bucket[name] = {'status': 'ok', 'files': files}
            return res
        except Skip as e:
            bucket[name] = {'status': 'skipped', 'reason': str(e)}
        except Exception as e:  # noqa: BLE001 - one failing source must not stop the others
            bucket[name] = {'status': 'error', 'error': f'{type(e).__name__}: {e}',
                            'trace': traceback.format_exc(limit=2)}
        return None

    def lazy(fn):
        """A property lookup done once per hotel; a Skip is re-raised for every slice that needs it."""
        box = {}

        def get():
            if 'v' not in box:
                try:
                    box['v'] = fn()
                except Exception as e:  # noqa: BLE001
                    box['v'] = e
            if isinstance(box['v'], Exception):
                raise box['v']
            return box['v']
        return get

    gsc_props = set()
    codes_all = [l['code'] for l in reg['languages']['list']]
    for h in reg['hotels']:
        slug = h['slug']
        hdir = root if reg['type'] == 'single' else root / 'hotels' / slug
        b = manifest['hotels'][slug] = {'name': h['name'], 'paths': h['paths'], 'destination': h.get('destination'),
                                        'markets': h.get('markets'), 'sources': {}, 'all': {}, 'languages': {}}
        say(f'{h["name"]}:')
        gprop = lazy(lambda h=h: _gsc_prop(h, site_host, reg))
        aprop = lazy(lambda h=h: _ga4_prop(h, site_host, reg))
        own_gsc, own_ga4 = bool(h.get('gsc_property')), bool(h.get('ga4_property'))

        # the hotel in every language
        inc, exc = slice_paths(h, reg)
        flt = slice_filters(site_host, inc, exc)
        meta = {'slice': 'all', 'include_paths': inc, 'exclude_paths': exc}
        g = run(b['all'], 'search_console',
                lambda: _gsc(gprop(), slice_filters('', [], []) if own_gsc else flt, hdir / 'gsc' / 'all', today,
                             meta))
        if g:
            gsc_props.add(g[1])
        run(b['all'], 'ga4', lambda: _ga4(aprop(), slice_filters('', [], []) if own_ga4 else flt,
                                          hdir / 'ga4' / 'all', today, meta))

        # one slice per language
        for code in codes_all:
            lb = b['languages'][code] = {}
            if code not in h['paths']:
                reason = 'this hotel has no pages in this language'
                for name in ('search_console', 'ga4', 'index_sample'):
                    lb[name] = {'status': 'skipped', 'reason': reason}
                continue
            inc, exc = slice_paths(h, reg, code)
            flt = slice_filters(site_host, inc, exc)
            meta = {'slice': code, 'include_paths': inc, 'exclude_paths': exc}
            run(lb, 'search_console',
                lambda: _gsc(gprop(), flt, hdir / 'gsc' / code, today, meta))
            run(lb, 'ga4', lambda: _ga4(aprop(), flt, hdir / 'ga4' / code, today, meta))

            def _index(code=code):
                sample = index_sample([r for r in rows if r['hotel'] == slug and r['lang'] == code])
                if not sample:
                    raise Skip('no indexable pages of this hotel in this language in the crawl')
                prop = gprop()
                out = hdir / 'index' / code
                res = indexing.inspect_all(prop, f'https://{site_host}/', str(out), extra_urls=sample,
                                           sitemaps=False)
                if not res.get('checked', True):
                    raise Skip(res.get('reason') or 'URL Inspection is not available')
                return [_write(out / 'summary.json', dict(res, sample=sample))]
            run(lb, 'index_sample', _index)

        gb = run(b['sources'], 'business_profile', lambda: _gbp(domain, h, site_host, hdir / 'gbp', reg))
        run(b['sources'], 'places', lambda: _places(h, gb[1] if gb else None, hdir / 'places', domain))
        check = totals_check(hdir, [c for c in codes_all if c in h['paths']])
        if check:
            b['totals_check'] = check
            _write(hdir / 'totals-check.json', check)

    sw = manifest['site_wide']
    sdir = root if reg['type'] == 'single' else root / 'site'

    def _index_all():
        if not gsc_props:
            raise Skip('no Search Console property found')
        prop = reg['group'].get('gsc_property') or sorted(gsc_props)[0]
        res = indexing.inspect_all(prop, f'https://{site_host}/', str(sdir / 'index'), crawl_dir=str(crawl))
        return [_write(sdir / 'index' / 'summary.json', res)]

    def _bing():
        ok, why = bing.configured()
        if not ok:
            raise Skip(why)
        return [_write(sdir / 'bing' / 'report.json', bing.report(site_host, str(sdir / 'bing')))]

    run(sw, 'index_status', _index_all)
    run(sw, 'bing', _bing)
    sw['serper'] = {'status': 'skipped', 'reason': 'paid credits: run serp_check when you need exact rankings'}
    sw['crawl'] = {'status': 'ok', 'files': [str(crawl), str(crawl / 'pages.csv'), str(crawl / 'translations.json')]}

    counts = {}
    _status_count({'h': manifest['hotels'], 's': sw}, counts)
    manifest['counts'] = counts
    manifest['manifest'] = _write(root / 'manifest.json', manifest)
    not_ok = {}
    _not_ok(manifest['hotels'], '', not_ok)
    _not_ok(sw, 'site', not_ok)
    mismatched = {slug: [k for k, v in (b.get('totals_check') or {}).items() if not v.get('ok')]
                  for slug, b in manifest['hotels'].items()}
    return {'manifest': manifest['manifest'], 'counts': counts, 'not_ok': not_ok,
            'totals_not_adding_up': {k: v for k, v in mismatched.items() if v}}
