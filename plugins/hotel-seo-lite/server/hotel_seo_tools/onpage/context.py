"""Shared inputs per page x language, for every on-page activity.

For each page of the hotel (pages.csv, from initiate-seo): its translation cluster (the same page in the other
languages), page type, current values (from the site's MCP when it can read them, else the crawl), hotel facts, and
keywords:
- from keyword-map.csv (keywords command): the keywords whose target page is this URL, with type, volume, priority
  and current position, plus the hotel's brand as people search it in that language;
- when keyword research has not run for the language's market: the page's top Search Console queries in that
  language (keyword_source "search-console-only"), with a warning for the document;
- when the language has no market at all: the default-language page's keywords, to be phrased naturally in that
  language (flagged in "why").
"""
import csv
import json
from collections import defaultdict

from .. import facts, group, languages, paths
from .. import keyword_research as kr
from . import capabilities

WARN_SC = 'Keyword research not run for {mid}; using current Search Console queries only.'
WARN_NO_MARKET = ('{lang} has no market in site.json; its pages use the {default} keywords, written naturally in '
                  '{lang}.')


def _snapshot_dir(domain, slug, reg):
    root = paths.resolve(domain)
    snaps = sorted((p for p in root.glob('snapshot-*') if (p / 'manifest.json').exists()), key=lambda p: p.name)
    if not snaps:
        return None
    return snaps[-1] if reg['type'] == 'single' else snaps[-1] / 'hotels' / slug


def crawl_values(crawl_dir):
    """{url: {title, description, h1}} from crawl.json (what the public page showed when crawled)."""
    f = paths.resolve(crawl_dir) / 'crawl.json'
    if not f.exists():
        return {}
    data = json.loads(f.read_text(encoding='utf-8'))
    out = {}
    for u in data.get('urls') or []:
        h1 = u.get('h1')
        out[u['url']] = {'title': (u.get('title') or '').strip(), 'description': (u.get('meta_description') or '').strip(),
                         'h1': (h1[0] if isinstance(h1, list) and h1 else h1 or '').strip()}
    return out


def _map_rows(hdir):
    f = hdir / 'keyword-map.csv'
    if not f.exists():
        return []
    with open(f, encoding='utf-8-sig', newline='') as fh:
        return list(csv.DictReader(fh))


def _brands(hdir, mids, hotel_name):
    """Brand keywords per language (highest volume first), from scored.csv; the hotel name always included."""
    out = defaultdict(list)
    for mid in mids:
        for r in kr.load_scored(hdir / 'keywords' / mid):
            if r['type'] == 'brand':
                out[mid.split('-')[0]].append((r['volume'], r['keyword']))
    return {lang: [k for _, k in sorted(v, reverse=True)] for lang, v in out.items()}


def _sc_queries(hsnap, lang, url, limit=10):
    rows = kr._json_read(hsnap / 'gsc' / lang / 'query-page.json', []) if hsnap else []
    hits = sorted((r for r in rows or [] if r.get('page') == url and r.get('query')),
                  key=lambda r: -r.get('impressions', 0))[:limit]
    return [{'keyword': r['query'], 'type': 'search-console', 'volume': None, 'priority': '',
             'position': round(r['position'], 1) if r.get('position') else None,
             'impressions': r.get('impressions', 0), 'clicks': r.get('clicks', 0), 'english': ''} for r in hits]


def hotel_facts(domain, hdir):
    """Confirmed facts (hotel-facts.json beside the hotel or the domain) and the text to check claims against."""
    for f in (hdir / 'hotel-facts.json', paths.resolve(domain) / 'hotel-facts.json'):
        if f.exists():
            rows = json.loads(f.read_text(encoding='utf-8')).get('facts') or []
            return [x.get('fact', '') for x in rows if facts.is_confirmed_source(x.get('source', ''))
                    and not x.get('superseded')], str(f)
    return [], ''


def pages(domain, hotel=None, lang=None, prefix=None, caps=None, live=True):
    """Page contexts for the scope, plus the warnings the document must show. caps: capabilities (read through the
    site's MCP when live and it can read SEO fields)."""
    reg = group.load(domain)
    if not reg:
        raise FileNotFoundError(f'no site.json in {paths.resolve(domain)}: run /hotel-seo-lite initiate-seo first')
    crawl = group.latest_crawl(domain)
    if not crawl or not (crawl / 'pages.csv').exists():
        raise FileNotFoundError('no pages.csv: run /hotel-seo-lite initiate-seo first')
    rows = group.page_rows(crawl)
    tr = languages.load_or_cluster(crawl)
    members = defaultdict(list)
    for cl in tr.get('clusters') or []:
        for m in cl['members']:
            members[cl['id']].append({'lang': m['lang'], 'url': m['url']})
    cvals = crawl_values(crawl)
    default = reg['languages']['default']
    hotels = {h['slug']: h for h in reg['hotels']}
    if reg['type'] == 'group':        # pages of the group itself (home, contact...): branded with the group name
        mk = []
        for h in reg['hotels']:
            mk += [m for m in h.get('markets') or [] if m not in mk]
        hotels['group'] = {'slug': 'group', 'name': reg['group'].get('name') or languages.host_of(domain),
                           'markets': mk}
    warnings, out = [], []
    per_hotel = {}
    for slug, h in hotels.items():
        if hotel and slug != hotel:
            continue
        hdir = paths.resolve(domain) if slug == 'group' else group.hotel_dir(domain, slug, reg)
        mids = [kr.market_id(m) for m in h.get('markets') or []]
        mrows = _map_rows(hdir)
        mapped_markets = {r['market'] for r in mrows}
        f_list, f_file = hotel_facts(domain, hdir)
        per_hotel[slug] = {'hdir': hdir, 'mids': mids, 'map': mrows, 'mapped': mapped_markets,
                           'brands': _brands(hdir, [m for m in mids if (hdir / 'keywords' / m).exists()], h['name']),
                           'snap': (_snapshot_dir(domain, slug, reg) if slug != 'group' else
                                    _snapshot_dir(domain, 'group', dict(reg, type='single'))),
                           'facts': f_list, 'facts_file': f_file}
    by_url = {}
    for r in rows:
        if r['hotel'] not in per_hotel:
            continue
        if str(r.get('status')) not in ('200', '') or str(r.get('indexable')).lower() == 'false':
            continue
        by_url[r['url']] = r
    warned = set()
    in_scope = None
    if prefix:      # a path prefix picks pages in any language, then the whole translation cluster of each
        lp = [l['prefix'] for l in reg['languages']['list']]
        hit = {u for u in by_url if languages.path_of(u).startswith(prefix)
               or languages.strip_prefix(languages.path_of(u), lp).startswith(prefix)}
        cls = {by_url[u].get('cluster') for u in hit if by_url[u].get('cluster')}
        in_scope = hit | {u for u, r in by_url.items() if r.get('cluster') in cls}
    for url, r in by_url.items():
        if lang and r['lang'] != lang:
            continue
        if in_scope is not None and url not in in_scope:
            continue
        ph, h = per_hotel[r['hotel']], hotels[r['hotel']]
        lmids = [m for m in ph['mids'] if m.split('-')[0] == r['lang']]
        kws, source, note = [], 'keyword-map', ''
        if lmids and any(m in ph['mapped'] for m in lmids):
            for m in ph['map']:
                if m['target_page'] == url and m['lang'] == r['lang'] and m['action'] != 'merge':
                    kws.append({'keyword': m['keyword'], 'type': m['type'], 'volume': int(kr._num(m['volume'])),
                                'priority': m['priority'], 'position': kr._maybe(m['current_position']),
                                'score': kr._num(m['score']), 'english': m.get('english', ''), 'market': m['market']})
        elif lmids:
            source = 'search-console-only'
            kws = _sc_queries(ph['snap'], r['lang'], url)
            for mid in lmids:
                if (r['hotel'], mid) not in warned:
                    warned.add((r['hotel'], mid))
                    warnings.append(WARN_SC.format(mid=mid) + (f' ({h["name"]})' if reg['type'] == 'group' else ''))
        else:
            source = 'default-language'
            note = f'no {languages.NAMES.get(r["lang"], r["lang"])} market: keywords from the {default} page'
            if (r['hotel'], r['lang']) not in warned:
                warned.add((r['hotel'], r['lang']))
                warnings.append(WARN_NO_MARKET.format(lang=languages.NAMES.get(r['lang'], r['lang']),
                                                      default=languages.NAMES.get(default, default)))
            twin = next((m['url'] for m in members.get(r['cluster'], []) if m['lang'] == default), '')
            kws = [{'keyword': m['keyword'], 'type': m['type'], 'volume': int(kr._num(m['volume'])),
                    'priority': m['priority'], 'position': None, 'score': kr._num(m['score']),
                    'english': m.get('english', ''), 'market': m['market'], 'from_lang': default}
                   for m in ph['map'] if twin and m['target_page'] == twin]
        kws.sort(key=lambda k: (-(k.get('score') or 0), -(k.get('volume') or 0), -(k.get('impressions') or 0)))
        brands = ph['brands'].get(r['lang']) or []
        cv = cvals.get(url, {})
        out.append({'hotel': r['hotel'], 'hotel_name': h['name'], 'group_name': reg['group'].get('name', ''),
                    'is_group_page': r['hotel'] == 'group', 'lang': r['lang'], 'url': url,
                    'path': languages.path_of(url), 'cluster': r.get('cluster') or url, 'page_type': r['page_type'],
                    'h1': cv.get('h1') or r.get('h1', ''), 'shown_title': cv.get('title') or r.get('title', ''),
                    'shown_description': cv.get('description', ''), 'seo_title': None, 'seo_description': None,
                    'post_id': None, 'post_type': '', 'value_source': 'crawl',
                    'cluster_members': [m for m in members.get(r.get('cluster'), []) if m['url'] != url],
                    'keywords': kws, 'keyword_source': source, 'keyword_note': note,
                    'brand': brands[0] if brands else h['name'], 'brand_names': sorted({h['name'], *brands}),
                    'facts': ph['facts'], 'facts_file': ph['facts_file']})
    if live and caps and caps.get('connected') and capabilities.supported(caps, 'read_seo_meta'):
        try:
            res = capabilities.resolve_urls(caps, [p['url'] for p in out])
            seo = capabilities.read_seo(caps, {v['post_id'] for v in res.values()})
            for p in out:
                hit = res.get(p['url'])
                if hit:
                    p['post_id'], p['post_type'] = hit['post_id'], hit['post_type']
                    vals = seo.get(hit['post_id'])
                    if vals is not None:
                        p['seo_title'], p['seo_description'] = vals['title'], vals['description']
                        p['value_source'] = 'site'
        except Exception as e:  # noqa: BLE001 - the crawl values still work
            warnings.append(f'Could not read current values from the site ({str(e)[:120]}); used the crawl.')
    return out, warnings


def site_corpus(domain):
    """Text the site itself shows (crawl titles, descriptions, H1s, and site_text.json when present), for fact checks."""
    crawl = group.latest_crawl(domain)
    if not crawl:
        return ''
    parts = [f"{v['title']} {v['description']} {v['h1']}" for v in crawl_values(crawl).values()]
    st = crawl / 'site_text.json'
    if st.exists():
        parts += list(json.loads(st.read_text(encoding='utf-8')).values())
    # the pages as read from the public site today (re-read after 2 hours or after a change): a fact made live
    # since the crawl (a room size added in Chrome) counts without a new crawl
    from .activities import common
    d = common.html_cache_dir(domain)
    for f in sorted(d.glob('*.html')) if d.exists() else []:
        try:
            parts.append(common.parse(f.read_text(encoding='utf-8'))['text'])
        except (OSError, ValueError):
            continue
    return facts.norm(' \n '.join(map(str, parts)))
