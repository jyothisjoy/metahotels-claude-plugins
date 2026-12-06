"""Activity: indexing, what Google should and should not index.

check, from the crawl (the site's own HTML pages only), pages.csv, the live sitemap and robots.txt, and the Search
Console data of the snapshot:
- junk Google may index: tag / category / author archives, site search results, URLs with booking or tracking
  parameters (fix: noindex, follow through the SEO plugin when the page is a post, else a plugin setting);
- thin pages (< 150 words) of no particular type, with no keywords and no Search Console clicks (noindex, or add text);
- important pages set to noindex (a page type that matters, keywords in the map, Search Console clicks or
  impressions) (fix: index, follow), or blocked by robots.txt (a robots.txt edit, by hand);
- indexable pages missing from the sitemap, and noindex pages listed in it (one finding per hotel x language);
- pages that return an error but are linked from the site or seen in Search Console (fix: a 301 to the closest live
  page in the same language);
- redirect chains and loops (fix: the first redirect points straight to the final page);
- http / https / www / no-trailing-slash versions of the home page that do not redirect to the site's address;
- URL Inspection results of the snapshot (Google crawled but did not index, chose another canonical, soft 404...).
A page that owns keywords in the keyword map or has Search Console clicks is never proposed for noindex.

draft: the code decides each fix; Claude explains it ("why"), may choose another redirect target in the same
language ({"finding", "target", "why"}), or skips it with a reason.
apply: robots meta through the SEO fields, redirects through the redirect tools; robots.txt, sitemap and server
settings are web-team tasks.
"""
import json
import re
import urllib.robotparser
from collections import defaultdict
from datetime import date
from urllib.parse import urlparse, parse_qs

from ... import group, languages, paths
from ... import indexing as gsc_index
from ... import keyword_research as kr
from .. import capabilities, context
from . import Activity, common, register

NAME = 'indexing'
THIN = 150
NO_SPACES = {'zh', 'ja', 'ko', 'th', 'lo', 'km', 'my'}     # words are not separated: a word count means nothing
FILE = re.compile(r'\.(jpe?g|png|gif|webp|svg|pdf|css|js|ico|mp4|woff2?|xml|txt)$', re.I)
SYSTEM = re.compile(r'^/(cdn-cgi|wp-admin|wp-json|wp-login|xmlrpc|wp-content|wp-includes)/', re.I)  # not pages
PAGED = re.compile(r'/page/\d+/$')
IMPORTANT_TYPES = {'home', 'rooms', 'room', 'dining', 'offers', 'location', 'contact', 'faq', 'about', 'spa',
                   'wedding', 'meetings', 'activities', 'gallery', 'hotels'}
JUNK_PATH = re.compile(r'/(tag|category|author)/|/search/|/feed/|/attachment/', re.I)
JUNK_PARAMS = {'s', 'check_in', 'checkin', 'check_out', 'checkout', 'adults', 'children', 'arrival', 'departure',
               'date_from', 'date_to', 'utm_source', 'utm_medium', 'utm_campaign', 'fbclid', 'gclid', 'replytocom',
               'lang', 'currency', 'rooms', 'nights'}
BAD_COVERAGE = {
    'Crawled - currently not indexed': 'Google read the page but chose not to index it (usually too little unique '
                                       'text, or too like another page)',
    'Discovered - currently not indexed': 'Google knows the page but has not read it yet (few links to it)',
    'Duplicate, Google chose different canonical than user': 'Google treats the page as a copy of another page',
    'Duplicate without user-selected canonical': 'Google treats the page as a copy and the page names no original',
    'Soft 404': 'Google thinks the page is empty or an error page',
    'Page with redirect': 'Google sees a redirect here',
    'Blocked by robots.txt': 'robots.txt stops Google reading the page',
    'Server error (5xx)': 'the server failed when Google visited',
    'Not found (404)': 'Google found an error page here'}
PLAIN = {
    'idx_junk_indexable': 'A page Google should not index is open to indexing',
    'idx_thin': 'A very short page is open to indexing',
    'idx_important_noindex': 'An important page is hidden from Google (noindex)',
    'idx_robots_blocked': 'An important page is blocked by robots.txt',
    'idx_not_in_sitemap': 'Pages missing from the sitemap',
    'idx_sitemap_noindex': 'The sitemap lists pages that are hidden from Google',
    'idx_broken_linked': 'A broken page is still linked or seen by Google',
    'idx_redirect_chain': 'A redirect goes through more than one step',
    'idx_duplicate_host': 'Another version of the site address does not redirect',
    'idx_google_not_indexed': 'Google has not indexed an important page'}
RULES = ('The code has decided every fix (worklist "suggested" and "manual"). Send {"finding": <id>, "accept": '
         'true, "why": "..."}: one or two plain English sentences for the hotel saying what goes wrong and what the '
         'fix does. For a broken page you may choose another redirect target, a live page in the same language: '
         '{"finding": <id>, "target": "<url>", "why": "..."}. Never noindex a page that guests search for. Leave a '
         'finding as it is with {"finding": <id>, "skip": true, "reason": "..."}.')

STEPS = {
    'archive': ('set {what} to noindex in the SEO plugin (Rank Math: Titles & Meta > {where} > Robots Meta: No Index; '
                'Yoast: Settings > {where} > Show in search results: off)'),
    'robots_txt': 'edit robots.txt (Rank Math: General Settings > Edit robots.txt) and remove the rule "{rule}"',
    'sitemap': ('{n} not in the sitemap, for example {ex}. In the SEO plugin\'s sitemap settings '
                'check the post type is included and these pages are not excluded'),
    'sitemap_noindex': ('{n} in the sitemap set to noindex, for example {ex}. Take them out of the sitemap '
                        '(the SEO plugin does this when the page is noindex through its own field) or make them '
                        'indexable'),
    'chain': 'change the redirect from {src} so it goes straight to {final} (now {hops} steps)',
    'loop': 'the redirects from {src} go round in a loop: change one of them to point to a live page',
    'host': ('{variant} answers with {got} instead of a permanent (301) redirect to {site}: set it in the hosting, '
             'Cloudflare or the .htaccess file'),
    'google': ('{why}. Improve the page (more unique text, links from other pages), then ask Google to index it '
               'again in Search Console (URL Inspection > Request indexing)'),
    'not_post': 'this page is not a WordPress post, so its robots setting is a plugin or theme setting'}


# ---------------------------------------------------------------- inputs

def _n(n, word):
    return f'{n} {word}' + ('' if n == 1 else 's')


def _today_cache(domain, name, make):
    d = paths.resolve(domain) / 'onpage' / '_pages' / date.today().isoformat()
    f = d / name
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    data = make()
    d.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return data


def sitemap_urls(site):
    return gsc_index._sitemap_urls(site)


def robots_txt(site):
    from .. import verify
    return verify.fetch(site.rstrip('/') + '/robots.txt') or ''


def probe(url):
    """(status, Location) of one request, redirects not followed."""
    import requests
    try:
        r = requests.get(url, allow_redirects=False, timeout=15, headers={'User-Agent': 'Mozilla/5.0'})
        return r.status_code, r.headers.get('Location', '')
    except requests.RequestException as e:
        return 0, str(e)[:80]


def _traffic(domain, reg):
    """{url: {clicks, impressions}} from every snapshot Search Console pages file."""
    out = defaultdict(lambda: {'clicks': 0, 'impressions': 0})
    root = paths.resolve(domain)
    snaps = sorted(root.glob('snapshot-*'))
    if not snaps:
        return out
    for f in snaps[-1].rglob('gsc/*/pages.json'):
        if f.parent.name == 'all':
            continue
        try:
            rows = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        for r in rows if isinstance(rows, list) else rows.get('rows') or []:
            u = r.get('page') or (r.get('keys') or [''])[0]
            if u:
                out[u]['clicks'] += int(r.get('clicks') or 0)
                out[u]['impressions'] += int(r.get('impressions') or 0)
    return out


def _inspection(domain):
    """{url: inspection row} from the latest snapshot's URL Inspection files."""
    import csv
    root = paths.resolve(domain)
    snaps = sorted(root.glob('snapshot-*'))
    out = {}
    if not snaps:
        return out
    for f in sorted(snaps[-1].rglob('index_status.csv')):
        with open(f, encoding='utf-8-sig', newline='') as fh:
            for r in csv.DictReader(fh):
                if r.get('url') and (r['url'] not in out or r.get('inspected', '') > out[r['url']].get('inspected', '')):
                    out[r['url']] = r
    return out


def _mapped(ctx, slug):
    return {r['target_page'] for r in ctx.map_rows(slug) if r.get('action') != 'merge'}


def _final(recs, url, limit=10):
    """[url, hop, hop, ...] following the crawl's redirects; a repeated URL ends it (a loop)."""
    seen = [url]
    cur = url
    for _ in range(limit):
        r = recs.get(cur) or {}
        nxt = ''
        for h in r.get('redirects') or []:
            if h.get('url') and h['url'] != cur:
                nxt = h['url']
        loc = r.get('redirect_url') or r.get('location') or nxt
        if not loc or loc == cur:
            break
        seen.append(loc)
        if loc in seen[:-1]:
            break
        cur = loc
    return seen


def _closest(url, lang, live, info):
    """The nearest live parent page in the same language, else the language's home."""
    path = languages.path_of(url).strip('/').split('/')
    host = url.split('/', 3)[:3]
    for i in range(len(path) - 1, 0, -1):
        cand = '/'.join(host) + '/' + '/'.join(path[:i]) + '/'
        if cand in live and live[cand] == lang:
            return cand
    pre = next((l['prefix'] for l in info['languages'] if l['code'] == lang), '/')
    return '/'.join(host) + pre


# ---------------------------------------------------------------- check

def check(ctx):
    reg = ctx.reg
    info = {'languages': reg['languages']['list'], 'default': reg['languages']['default']}
    common.share_types(ctx.pages, info['default'])
    recs, links = common.crawl(ctx.domain)
    crawl_dir = group.latest_crawl(ctx.domain)
    rows = {r['url']: r for r in group.page_rows(crawl_dir)}
    scope_h = {p['hotel'] for p in ctx.pages}
    scope_l = {p['lang'] for p in ctx.pages}
    host = common.site_host(ctx.domain)
    for u, rec in recs.items():          # error and redirect pages are not in pages.csv: placed by their path
        if u in rows or languages.host_of(u) != languages.host_of(host) or FILE.search(urlparse(u).path) or                 SYSTEM.search(urlparse(u).path):
            continue
        st = str(rec.get('status_code') or '')
        if not st.startswith(('3', '4', '5')):
            continue
        lang = languages.lang_of_path(languages.path_of(u), info)
        near = max((r for r in rows.values() if r['lang'] == lang and
                    languages.path_of(u).startswith(languages.path_of(r['url']))),
                   key=lambda r: len(languages.path_of(r['url'])), default=None)
        rows[u] = {'url': u, 'hotel': (near or next(iter(rows.values()), {})).get('hotel', ''), 'lang': lang,
                   'cluster': u, 'page_type': 'other', 'status': st, 'indexable': 'False'}
    in_scope = {u: r for u, r in rows.items() if r['hotel'] in scope_h and r['lang'] in scope_l
                and not SYSTEM.search(urlparse(u).path)}
    by_url = {p['url']: p for p in ctx.pages}
    site = 'https://' + common.site_host(ctx.domain) + '/'
    traffic = _traffic(ctx.domain, reg)
    mapped = set()
    for slug in scope_h:
        mapped |= _mapped(ctx, slug)
    inlinks = defaultdict(set)
    for l in links:
        if l.get('placement') != 'image' and l.get('is_internal', True):
            inlinks[l.get('target_url')].add(l.get('source_url'))
    sm = set(_today_cache(ctx.domain, 'sitemap.json', lambda: sitemap_urls(site)))
    rp = urllib.robotparser.RobotFileParser()
    rtxt = _today_cache(ctx.domain, 'robots.json', lambda: robots_txt(site))
    rp.parse(str(rtxt).splitlines())
    insp = _inspection(ctx.domain)
    found = []

    def page_of(u):
        if u in by_url:
            return by_url[u]
        r = in_scope.get(u) or {}
        return {'hotel': r.get('hotel', ''), 'lang': r.get('lang', ''), 'url': u, 'cluster': r.get('cluster') or u,
                'page_type': r.get('page_type') or 'other', 'post_id': None, 'hotel_name': r.get('hotel', '')}

    def wanted(u, ptype):
        """Why the page matters ('' when it does not)."""
        t = traffic.get(u) or {}
        if u in mapped:
            return 'it has keywords in the keyword map'
        if t.get('clicks'):
            return f"{t['clicks']} Search Console clicks"
        if ptype in IMPORTANT_TYPES:
            return f'a {ptype} page'
        if t.get('impressions', 0) >= 50:
            return f"{t['impressions']} Search Console impressions"
        return ''

    live = {}
    for u, r in in_scope.items():
        rec = recs.get(u) or {}
        st = str(r.get('status') or rec.get('status_code') or '')
        robots = str(rec.get('robots') or '').lower()
        if st == '200' and 'noindex' not in robots:
            live[u] = r['lang']
    not_in_sm, noindex_in_sm = defaultdict(list), defaultdict(list)
    for u, r in in_scope.items():
        rec = recs.get(u) or {}
        st = str(r.get('status') or rec.get('status_code') or '')
        robots = str(rec.get('robots') or '').lower()
        p = page_of(u)
        why_imp = wanted(u, p['page_type'])
        q = parse_qs(urlparse(u).query)
        if st == '200' and 'noindex' not in robots:
            junk = ''
            m = JUNK_PATH.search(languages.path_of(u))
            if m:
                junk = f'{m.group(0).strip("/")} page'
            elif set(k.lower() for k in q) & JUNK_PARAMS:
                junk = 'URL with parameters ' + ', '.join(sorted(set(k.lower() for k in q) & JUNK_PARAMS))
            if junk and not (u in mapped or (traffic.get(u) or {}).get('clicks')):
                found.append(common.finding('idx_junk_indexable', p, junk, fix='robots', suggested='noindex, follow',
                                            extra={'old': robots}))
            elif not junk and p['lang'] not in NO_SPACES and p['page_type'] in ('other', '') and not why_imp and \
                    0 < int(rec.get('word_count') or 0) < THIN:
                found.append(common.finding('idx_thin', p, f"{rec.get('word_count')} words", fix='robots',
                                            suggested='noindex, follow', extra={'old': robots}))
            if sm and u not in sm and not q and not PAGED.search(languages.path_of(u)):
                not_in_sm[(p['hotel'], p['lang'])].append(languages.path_of(u))
            if not rp.can_fetch('Googlebot', u) and why_imp:
                rule = next((ln.strip() for ln in str(rtxt).splitlines() if ln.strip().lower().startswith('disallow')
                             and languages.path_of(u).startswith(ln.split(':', 1)[1].strip() or '~')), 'Disallow')
                found.append(common.finding('idx_robots_blocked', p, f'blocked by "{rule}" ({why_imp})',
                                            manual=STEPS['robots_txt'].format(rule=rule)))
        elif st == '200' and 'noindex' in robots:
            if why_imp and not JUNK_PATH.search(languages.path_of(u)):
                found.append(common.finding('idx_important_noindex', p, f'noindex, but {why_imp}', fix='robots',
                                            suggested='index, follow', extra={'old': robots}))
            if u in sm:
                noindex_in_sm[(p['hotel'], p['lang'])].append(languages.path_of(u))
        elif st.startswith(('4', '5')):
            src = sorted(x for x in inlinks.get(u, ()) if x in rows)
            seen = (traffic.get(u) or {}).get('impressions', 0)
            if src or seen:
                tgt = _closest(u, r['lang'], live, info)
                found.append(common.finding('idx_broken_linked', p, f'status {st}, ' + (
                    f'linked from {len(src)} pages, for example {languages.path_of(src[0])}' if src else
                    f'{seen} Search Console impressions'), fix='redirect', suggested=tgt,
                    extra={'source': languages.path_of(u)}))
        chain = _final(recs, u)
        if len(chain) > 2 or (len(chain) > 1 and chain[-1] in chain[:-1]):
            src = languages.path_of(u)
            if chain[-1] in chain[:-1]:
                found.append(common.finding('idx_redirect_chain', p, 'redirect loop: ' + ' > '.join(
                    languages.path_of(x) for x in chain), manual=STEPS['loop'].format(src=src)))
            else:
                found.append(common.finding('idx_redirect_chain', p, ' > '.join(languages.path_of(x) for x in chain),
                                            fix='redirect', suggested=chain[-1],
                                            extra={'source': src, 'old': chain[1]}))
        ir = insp.get(u)
        if ir and ir.get('coverage') in BAD_COVERAGE and why_imp and st == '200' and 'noindex' not in robots:
            found.append(common.finding('idx_google_not_indexed', p, f"{ir['coverage']} ({why_imp})",
                                        manual=STEPS['google'].format(why=BAD_COVERAGE[ir['coverage']])))
    homes = {}
    for p in ctx.pages:
        if p['page_type'] == 'home':
            homes.setdefault((p['hotel'], p['lang']), p)
    def home_of(h, lg):
        if (h, lg) in homes:
            return homes[(h, lg)]
        pre = next((l['prefix'] for l in info['languages'] if l['code'] == lg), '/')
        root = site.rstrip('/') + pre
        if root in in_scope:
            return page_of(root)
        return page_of(min((u for u, r in in_scope.items() if r['hotel'] == h and r['lang'] == lg),
                           key=lambda u: len(languages.path_of(u))))

    for (h, lg), lst in not_in_sm.items():
        hp = home_of(h, lg)
        found.append(common.finding('idx_not_in_sitemap', hp, _n(len(lst), 'page'), manual=STEPS['sitemap'].format(
            n=_n(len(lst), 'indexable page'), ex=', '.join(lst[:3])), key_parts=(h, lg)))
    for (h, lg), lst in noindex_in_sm.items():
        hp = home_of(h, lg)
        found.append(common.finding('idx_sitemap_noindex', hp, _n(len(lst), 'page'), manual=STEPS[
            'sitemap_noindex'].format(n=_n(len(lst), 'page'), ex=', '.join(lst[:3])), key_parts=(h, lg)))
    first = homes.get((next(iter(scope_h), ''), info['default'])) or (ctx.pages[0] if ctx.pages else None)
    if first:
        variants = [f'http://{host}/', f"https://{'' if host.startswith('www.') else 'www.'}{host.removeprefix('www.')}/",
                    site + 'index.php']
        for v in _today_cache(ctx.domain, 'hosts.json', lambda: [[v, *probe(v)] for v in variants]):
            url_v, stv, loc = v
            ok = stv == 301 and loc and languages.host_of(loc) == languages.host_of(site) and loc.startswith('https')
            if stv and not ok and stv != 404:
                got = f'{stv} to {loc}' if loc else f'status {stv}'
                found.append(common.finding('idx_duplicate_host', first, f'{url_v}: {got}',
                                            manual=STEPS['host'].format(variant=url_v, got=got, site=site),
                                            key_parts=(url_v,)))
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': []}


def worklist(chk):
    return common.worklist(chk, PLAIN)


# ---------------------------------------------------------------- drafts and items

def check_one(d, f, ctx):
    if f['code'] == 'idx_broken_linked' and d.get('target'):
        t = str(d['target'])
        rows = {r['url']: r for r in group.page_rows(group.latest_crawl(ctx.domain))}
        r = rows.get(t)
        recs, _ = common.crawl(ctx.domain)
        if not r:
            return [f'{t} is not a page of this site the crawl found'], []
        if r['lang'] != f['lang']:
            return [f'{t} is in {common.lname(r["lang"])}: the redirect must stay in {common.lname(f["lang"])}'], []
        if str(r.get('status')) != '200' or 'noindex' in str((recs.get(t) or {}).get('robots') or '').lower():
            return [f'{t} is not a live, indexable page'], []
        return [], []
    return ['the fix is decided by the code: send {"finding": ..., "accept": true, "why": "..."}, a "target" for '
            'a broken page, or skip it'], []


def _pid(f, caps):
    if f.get('post_id'):
        return f['post_id']
    if caps and caps.get('connected'):
        return (capabilities.resolve_urls(caps, [f['url']]).get(f['url']) or {}).get('post_id')
    return None


def build_items(d, f, ctx):
    caps, why = ctx.caps, d.get('why', '')
    if f['fix'] == 'robots':
        pid = _pid(f, caps)
        old = f.get('old', '')
        if not pid:
            where = 'Taxonomies' if f['code'] == 'idx_junk_indexable' else 'Misc Pages'
            manual = STEPS['archive'].format(what=f['detail'], where=where) if f['code'] == 'idx_junk_indexable' \
                else STEPS['not_post']
            return [common.item(f, 'robots', old, f['suggested'], why, caps,
                                manual=manual if caps and caps.get('connected') else '')]
        if capabilities.supported(caps, 'read_seo_meta'):
            row = common._seo_rows(caps, [pid]).get(int(pid))
            if row is not None:
                old = common._seo_value(row, 'robots')
        return [common.item(f, 'robots', old, f['suggested'], why, caps, checks={'post_id': pid})]
    if f['fix'] == 'redirect':
        new = str(d.get('target') or f['suggested'])
        old = f.get('old', '') if f['code'] == 'idx_redirect_chain' else ''
        if caps and caps.get('connected') and capabilities.supported(caps, 'list_redirects'):
            try:
                old = common._redirect_target(caps, f['source'])
            except LookupError:
                pass
        it = common.item(f, 'redirect', old, new, why, caps, target_id=f['source'])
        if f['code'] == 'idx_redirect_chain' and not old and not it['manual']:
            it.update(manual=True, manual_reason='the redirect is not in the redirect plugin (the server or theme '
                                                 'makes it): change it there')
        return [it]
    return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, caps)]


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def _method(chk, c):
    c['method'] = [
        f"Checked {len(chk['pages'])} pages on {kr.day_text(chk['generated_on'])}: the crawl, the live sitemap and "
        'robots.txt, Search Console clicks and impressions, and the URL Inspection results of the snapshot.',
        'A page with keywords in the keyword map or with Search Console clicks is never proposed for noindex.',
        'A broken page that is still linked or seen by Google is redirected (301) to the closest live page in the '
        'same language.',
        'Noindex is set through the SEO plugin\'s robots field, with "follow" kept so links on the page still count.',
        'robots.txt, sitemap and server settings are tasks for the web team, with the steps.']
    return c['method']


register(Activity(
    name=NAME, label='Indexing', operations=('write_seo_meta', 'write_redirect'), needs_keywords=False,
    check=check, worklist=worklist, validate=validate, to_items=to_items, rules=RULES,
    fields=('robots', 'redirect'), plain=PLAIN, status_label='Indexing problems', unit='page',
    **common.hooks(), doc={**common.DOC, 'method': _method,
                           'changes_why': 'Each block is one page. Site-wide problems are listed once, on the home '
                                          'page.'}))
