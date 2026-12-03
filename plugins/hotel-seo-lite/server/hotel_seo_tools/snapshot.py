"""initiate-seo: collect every free data source for a site once and save it, so later steps read files, not APIs.

Run after the crawl, save_group and partition_crawl. Per hotel (one hotel = the whole site for a single-hotel site):
  gsc/        Search Console, 16 months: by query, page, query+page, month, country, device (+ the property used)
  ga4/        GA4, last 12 months: totals / organic / AI assistants, by month, channel, source, landing page, device,
              country (+ the property used)
  gbp/        Business Profile (linked by website host if not linked yet): report, photos, amenities
  places/     coordinates (profile, else geocoded) and nearby places (competitor hotels, landmarks)
  keywords/   Keyword Planner volumes for the top Search Console queries
Site-wide (once): Search Console URL inspection for every crawled URL (index_status) and Bing Webmaster.
Serper (paid credits) is never called here.

Output: <domain>/snapshot-<date>/... and the manifest <domain>/snapshot-<date>/manifest.json: for every source
"ok" with its files, "skipped" with the reason (not set up, no property), or "error" with the message.
"""
import json
import re
import traceback
from datetime import date, timedelta
from urllib.parse import urlparse

import requests

from . import bing, ga4, gbp, geo, group, indexing, keywords, paths

GSC_MONTHS = 16
GA4_MONTHS = 12
GSC_DIMS = {'queries': ['query'], 'pages': ['page'], 'query-page': ['query', 'page'], 'months': ['date'],
            'countries': ['country'], 'devices': ['device']}
GA4_BREAKDOWNS = {'months': ['yearMonth'], 'channels': ['sessionDefaultChannelGroup'],
                  'sources': ['sessionSource', 'sessionMedium'], 'landing-pages': ['landingPage'],
                  'devices': ['deviceCategory'], 'countries': ['country']}
GA4_METRICS = ['sessions', 'engagedSessions', 'totalUsers', 'keyEvents', 'ecommercePurchases', 'purchaseRevenue']
KEYWORD_QUERIES = 300        # top Search Console queries (by impressions) sent to Keyword Planner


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


def gsc_rows(prop, start, end, dims, prefixes=None):
    """Every Search Console row for the period (paged), limited to the hotel's path prefixes."""
    s = _gsc_session()
    url = ('https://www.googleapis.com/webmasters/v3/sites/' + requests.utils.quote(prop, safe='') +
           '/searchAnalytics/query')
    rows = []
    for prefix in ([None] if not prefixes or prefixes == ['/'] else list(prefixes)):
        start_row = 0
        while True:
            body = {'startDate': str(start), 'endDate': str(end), 'dimensions': dims, 'rowLimit': 25000,
                    'startRow': start_row}
            if prefix:
                body['dimensionFilterGroups'] = [{'filters': [
                    {'dimension': 'page', 'operator': 'contains', 'expression': prefix}]}]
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


# ---------------------------------------------------------------- per source

def _gsc(h, site_host, reg, out, today):
    prop = h.get('gsc_property') or reg['group'].get('gsc_property') or find_gsc_property(site_host)
    if not prop:
        raise Skip(f'no Search Console property for {site_host} visible to the signed-in account')
    own = bool(h.get('gsc_property'))
    prefixes = None if own else h['paths']
    start, end = _months_back(today, GSC_MONTHS), today - timedelta(days=3)
    files = [_write(out / f'{name}.json', gsc_rows(prop, start, end, dims, prefixes)) for name, dims in GSC_DIMS.items()]
    files.append(_write(out / 'property.json', {'property': prop, 'path_filter': prefixes, 'from': start, 'to': end}))
    return files, prop


def _ga4(h, site_host, reg, out, today):
    prop = h.get('ga4_property') or reg['group'].get('ga4_property')
    if not prop:
        prop, why = ga4.find_property(site_host)
        if not prop:
            raise Skip(why)
    prefixes = None if h.get('ga4_property') else h['paths']
    start, end = _months_back(today, GA4_MONTHS), today - timedelta(days=1)
    files = [_write(out / 'summary.json', ga4.period(prop, start, end, prefixes))]
    for name, dims in GA4_BREAKDOWNS.items():
        files.append(_write(out / f'{name}.json', ga4.report(prop, start, end, dims, GA4_METRICS, prefixes)))
    ai = ga4.report(prop, start, end, ['yearMonth', 'sessionSource', 'landingPage'], GA4_METRICS, prefixes,
                    ga4.AI_FILTER)
    for r in ai:
        r['assistant'] = ga4.ai_label(r['sessionSource'])
    files.append(_write(out / 'ai-assistants.json', ai))
    files.append(_write(out / 'property.json', {'property': prop, 'path_filter': prefixes, 'from': start, 'to': end}))
    return files, prop


def _gbp(domain, h, site_host, out):
    ok, why = gbp.configured()
    if not ok:
        raise Skip(why)
    linked = gbp.hotel_location(domain, h['slug'])
    if not linked.get('location'):
        found, ambiguous = False, ''
        for key in (site_host + (h['paths'][0] if h['paths'] != ['/'] else ''), h['name']):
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


def _places(h, gbp_report, out):
    """Coordinates from the profile's address (else the hotel name and city), then nearby places."""
    addr = ((gbp_report or {}).get('listing') or {}).get('address') or ''
    tries = [q for q in (addr, ' '.join(x for x in (h['name'], h.get('city'), h.get('country')) if x)) if q]
    g = next((r for r in (geo.geocode(q) for q in tries) if r.get('found')), None)
    if not g:
        raise Skip(f'could not place {h["name"]} on the map (tried: {"; ".join(tries)})')
    files = [_write(out / 'location.json', g)]
    files.append(_write(out / 'nearby.json', geo.nearby(g['lat'], g['lon'])))
    return files


def _keywords(h, gsc_dir, out):
    ok, why = keywords.configured()
    if not ok:
        raise Skip(why)
    qfile = gsc_dir / 'queries.json'
    if not qfile.exists():
        raise Skip('no Search Console queries to look up')
    rows = sorted(json.loads(qfile.read_text(encoding='utf-8')), key=lambda r: -r['impressions'])
    qs = [r['query'] for r in rows if len(r['query']) <= 80 and len(r['query'].split()) <= 10][:KEYWORD_QUERIES]
    if not qs:
        raise Skip('Search Console has no queries for this hotel yet')
    res = keywords.volumes(qs, out_dir=str(out), countries=(h.get('country') or 'AE',))
    return [_write(out / 'gsc-query-volumes.json', res)]


# ---------------------------------------------------------------- run

def collect(domain, crawl_dir, progress=None):
    """Every source for every hotel of the saved site (site.json), then site-wide ones. Never raises for one source:
    each lands in the manifest as ok / skipped / error."""
    say = progress or (lambda m: None)
    reg = group.load(domain)
    if not reg:
        raise ValueError(f'no site.json in {domain}: run detect_hotels and save_group first')
    today = date.today()
    root = paths.resolve(domain) / f'snapshot-{today.isoformat()}'
    site_host = _host(reg['group'].get('site') or domain)
    manifest = {'domain': domain, 'site': site_host, 'date': today.isoformat(), 'crawl_dir': str(paths.resolve(crawl_dir)),
                'type': reg['type'], 'hotels': {}, 'site_wide': {}}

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

    gsc_props = set()
    for h in reg['hotels']:
        slug = h['slug']
        hdir = root if reg['type'] == 'single' else root / 'hotels' / slug
        b = manifest['hotels'][slug] = {'name': h['name'], 'paths': h['paths'], 'sources': {}}
        src = b['sources']
        say(f'{h["name"]}:')
        g = run(src, 'search_console', lambda: _gsc(h, site_host, reg, hdir / 'gsc', today))
        if g:
            gsc_props.add(g[1])
        run(src, 'ga4', lambda: _ga4(h, site_host, reg, hdir / 'ga4', today))
        gb = run(src, 'business_profile', lambda: _gbp(domain, h, site_host, hdir / 'gbp'))
        run(src, 'places', lambda: _places(h, gb[1] if gb else None, hdir / 'places'))
        run(src, 'keyword_volumes', lambda: _keywords(h, hdir / 'gsc', hdir / 'keywords'))

    sw = manifest['site_wide']
    sdir = root if reg['type'] == 'single' else root / 'site'

    def _index():
        if not gsc_props:
            raise Skip('no Search Console property found')
        prop = reg['group'].get('gsc_property') or sorted(gsc_props)[0]
        res = indexing.inspect_all(prop, f'https://{site_host}/', str(sdir / 'index'), crawl_dir=crawl_dir)
        return [_write(sdir / 'index' / 'summary.json', res)]

    def _bing():
        ok, why = bing.configured()
        if not ok:
            raise Skip(why)
        return [_write(sdir / 'bing' / 'report.json', bing.report(site_host, str(sdir / 'bing')))]

    run(sw, 'index_status', _index)
    run(sw, 'bing', _bing)
    sw['serper'] = {'status': 'skipped', 'reason': 'paid credits: run serp_check when you need exact rankings'}
    sw['crawl'] = {'status': 'ok', 'files': [str(paths.resolve(crawl_dir))]}

    counts = {}
    for bucket in [b['sources'] for b in manifest['hotels'].values()] + [sw]:
        for v in bucket.values():
            counts[v['status']] = counts.get(v['status'], 0) + 1
    manifest['counts'] = counts
    manifest['manifest'] = _write(root / 'manifest.json', manifest)
    return {'manifest': manifest['manifest'], 'counts': counts,
            'not_ok': {f'{k}/{n}': v.get('reason') or v.get('error')
                       for k, b in list(manifest['hotels'].items()) + [('site', {'sources': sw})]
                       for n, v in b['sources'].items() if v['status'] != 'ok'}}
