"""Activity: redirections, addresses that end in "page not found" and redirects that go wrong.

check gathers every address the site should answer but does not, from:
- the crawl: error pages (4xx / 5xx) on the site's own host, and the pages that link to them;
- Search Console: pages of the snapshot with clicks or impressions, and URL Inspection rows "Not found (404)";
- the 404 log of the site (Rank Math 404 Monitor or the Redirection plugin, through the site's MCP
  redirects-404-log, read_404_log here): addresses visitors and crawlers keep asking for, not yet redirected;
- the live sitemap: addresses it lists that answer with an error.
An address not in the crawl is checked with one request (redirects not followed, at most MAX_PROBES a day); one that
answers 200 or already redirects is left alone. One finding per address, with every source as evidence:
- broken address (rd_broken_linked / rd_broken_search / rd_404_log / rd_sitemap_broken, the strongest source
  first): fix, a 301 to the live page in the same language whose address is most like it, else the nearest live
  parent page, else the language's home;
- redirect chains (fix: the first redirect points straight to the final page) and loops (a task);
- a redirect rule whose target is broken (fix: the rule points to a live page instead);
- a sample rule left in the redirect plugin ("/source URL" > "/target URL/"): a Chrome task to delete it.
Files, attack probes (wp-login.php, .env...) and WordPress system paths are left out.

draft: the code decides each fix; Claude explains it ("why"), may choose another target, a live page in the same
language ({"finding", "target", "why"}; the worklist lists "alternatives"), or leaves an address as it is with a
reason (spam left by a hack, a page that should stay gone: a 404 is the right answer for those).
apply: redirects-create (Redirection, Rank Math or Yoast Premium, whichever the site uses), on_existing "update"
when the rule exists. A redirect made by the server or theme, and a loop, are tasks.
"""
import json
import re
from collections import defaultdict
from urllib.parse import unquote, urlparse

from ... import group, languages
from ... import keyword_research as kr
from .. import capabilities
from . import Activity, common, indexing, register

NAME = 'redirections'
MAX_PROBES = 300
LOG_MIN_HITS = 2                 # one stray hit in the 404 log is noise
LOG_DAYS = 180
MAX_RULES_READ = 2000
SIMILAR = 0.5                    # weighted share of the old address's words a page covers: "most like it"
PROBE_PHP = re.compile(r'/(wp-login|xmlrpc|wp-config|wp-cron|phpinfo|info|setup-config|install|adminer|shell|'
                       r'eval-stdin|wlwmanifest|alfa|wso|c99|r57)\.php$', re.I)
DOT_PATH = re.compile(r'^/\.|/\.(env|git|aws|ssh)', re.I)
STOP = {'the', 'and', 'www', 'index', 'page', 'pages', 'html', 'htm', 'php', 'asp', 'aspx', 'default'}
ORDER = ('rd_broken_linked', 'rd_broken_search', 'rd_404_log', 'rd_sitemap_broken')
PLAIN = {
    'rd_broken_linked': 'A broken page is still linked from the site',
    'rd_broken_search': 'A broken page still gets visits from Google',
    'rd_404_log': 'Visitors keep landing on a page that does not exist',
    'rd_sitemap_broken': 'The sitemap lists a broken page',
    'rd_redirect_chain': 'A redirect goes through more than one step',
    'rd_redirect_loop': 'Redirects go round in a loop',
    'rd_redirect_to_broken': 'A redirect sends visitors to a broken page',
    'rd_placeholder_rule': 'A sample redirect rule was left in the redirect plugin'}
# a rule nobody meant: an example left from setting up the plugin ("/source URL" > "/target URL/")
PLACEHOLDER = re.compile(r'\s|%20|\b(?:source|target)[-_ ]?(?:url|link|page|path)\b|\bexample\b|'
                         r'\bsample\b|\byour[-_]?(?:url|page)\b', re.I)
RULES = ('The code has decided every fix (worklist "suggested", with "alternatives": other live pages in the same '
         'language, most alike first). Send {"finding": <id>, "accept": true, "why": "..."}: one or two plain English '
         'sentences for the hotel saying what goes wrong and what the redirect does. To send an address somewhere '
         'else, a live page in the same language: {"finding": <id>, "target": "<url>", "why": "..."}. Pick the page '
         'a guest who clicked the old address wanted (an old room page to that room or the rooms page, an old offer '
         'to the offers page), not the home page when a closer page exists. Leave an address as it is with '
         '{"finding": <id>, "skip": true, "reason": "..."} when a 404 is the right answer: spam left by a hack '
         '(addresses in another script or full of product names), test or attack addresses, a page removed on '
         'purpose that nobody links to.')
STEPS = {
    'loop': 'the redirects from {src} go round in a loop ({chain}): change one of them to point to a live page',
    'placeholder': 'delete redirect rule {id} ("{src}" > "{tgt}") in the redirect plugin (Redirection: Tools > '
                   'Redirection, or Rank Math > Redirections): it is a sample, not a real page',
    'server': 'the redirect is not in the redirect plugin (the server, Cloudflare or the theme makes it): change it '
              'there'}


# ---------------------------------------------------------------- inputs (patched in tests)

def probe(url):
    return indexing.probe(url)


def sitemap_urls(site):
    return indexing.sitemap_urls(site)


def _src(u):
    """The address as a redirect source: the decoded path, as the site has it ('/old.html', '/rooms/')."""
    return unquote(urlparse(u).path or '/') or '/'


def _skip(u, host):
    """Files, probes and system paths: not pages anyone should be redirected from."""
    p = urlparse(u)
    if languages.host_of(u) != languages.host_of(host):
        return True
    path = p.path or '/'
    return path == '/' or bool(indexing.FILE.search(path) or indexing.SYSTEM.search(path) or PROBE_PHP.search(path)
                               or DOT_PATH.search(path))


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


def _stem(w):
    """hiking, hikes, hiked > hik; trails > trail: so an address and a page about the same thing meet."""
    for suf in ('ings', 'ing', 'ies', 'es', 'ed', 'ers', 'er', 's'):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w[:-1] if len(w) > 4 and w.endswith('e') else w


def _tokens(u, lang='', title=''):
    path = re.sub(r'\.(html?|php|aspx?)$', '', _src(u).lower())
    toks = {t for t in re.split(r'[\W_]+', path + ' ' + str(title or '').lower()) if len(t) > 2 and not t.isdigit()}
    return {_stem(t) for t in toks - STOP - {lang}}


def _closest(url, lang, live, info):
    """The nearest live parent page in the same language, else the language's home."""
    path = languages.path_of(url).strip('/').split('/')
    host = url.split('/', 3)[:3]
    for i in range(len(path) - 1, 0, -1):
        cand = '/'.join(host) + '/' + '/'.join(path[:i]) + '/'
        if live.get(cand) == lang:
            return cand, 'the nearest page above it'
    pre = next((l['prefix'] for l in info['languages'] if l['code'] == lang), '/')
    return '/'.join(host) + pre, 'the home page in that language'


def _targets(url, lang, live, info, titles=None):
    """(best target, why that one, [alternatives]): the live page in the same language most like the address, by the
    words of its address and its title (stemmed: hiking / hike / hikes, trail / trails)."""
    import math
    toks = _tokens(url, lang)
    titles = titles or {}
    cands = {c: _tokens(c, lang, titles.get(c, '')) for c, lg in live.items() if lg == lang and c != url}
    n = max(len(cands), 1)
    # a word on every page (the hotel's name, the city) says little: words weigh by how rare they are
    w = {x: math.log((n + 1) / (1 + sum(x in ct for ct in cands.values()))) + 0.05 for x in toks}
    total = sum(w.values()) or 1
    scored = []
    for cand, ct in cands.items():
        if toks and ct:
            s = sum(w[x] for x in toks & ct) / total   # weighted share of the old address's words the page covers
            if s > 0:
                scored.append((-s, len(cand), cand))
    scored.sort()
    alts = [c for _, _, c in scored[:4]]
    if scored and -scored[0][0] >= SIMILAR:
        return scored[0][2], 'the live page whose address is most like it', alts
    best, why = _closest(url, lang, live, info)
    return best, why, [a for a in alts if a != best][:3]


def _probe_all(domain, urls):
    """{url: [status, Location]} for urls, one request each, kept for the day."""
    f = common.html_cache_dir(domain) / 'probes.json'
    probed = json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}
    new = [u for u in urls if u not in probed]
    for u in new:
        probed[u] = list(probe(u))
    if new:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(probed, ensure_ascii=False), encoding='utf-8')
    return probed


def read_404_log(caps, cache_domain):
    """[{url (path), hits, last_seen, referer}] not yet redirected, from the site's 404 log; [] and a reason when the
    site cannot give it."""
    if not caps or not capabilities.supported(caps, 'read_404_log'):
        reason = ((caps or {}).get('operations') or {}).get('read_404_log', {}).get('reason') or \
            'the site\'s WordPress MCP is not connected'
        return [], f'404 log not read: {reason}'
    params = set(caps['operations']['read_404_log'].get('params') or [])
    args = {k: v for k, v in (('unredirected_only', True), ('days', LOG_DAYS), ('min_hits', LOG_MIN_HITS),
                              ('per_page', 500), ('page', 1)) if not params or k in params}

    def make():
        res = capabilities.read_call(caps, 'read_404_log', args)
        st = res.get('structured') or {}
        if res.get('is_error') or (isinstance(st, dict) and st.get('success') is False):
            return {'error': str((st.get('error') if isinstance(st, dict) else '') or res.get('text', ''))[:200],
                    'rows': []}
        rows = st.get('urls') if isinstance(st, dict) and isinstance(st.get('urls'), list) else \
            capabilities._rows(st)
        return {'error': '', 'rows': [{'url': r.get('url', ''), 'hits': int(r.get('hits') or 0),
                                       'last_seen': str(r.get('last_seen') or ''), 'referer': r.get('referer', '')}
                                      for r in rows if isinstance(r, dict) and r.get('url')]}
    try:
        got = indexing._today_cache(cache_domain, '404log.json', make)
    except Exception as e:  # noqa: BLE001 - a log that cannot be read is a warning, not a failed check
        return [], f'404 log not read: {str(e)[:160]}'
    if got.get('error'):
        return [], f'404 log not read: {got["error"]}'
    return [r for r in got['rows'] if r['hits'] >= LOG_MIN_HITS], ''


def read_rules(caps, cache_domain):
    """Plain redirect rules of the site's redirect plugin: [{id, source, target, code, enabled}]."""
    if not caps or not capabilities.supported(caps, 'list_redirects'):
        return []

    def make():
        out = []
        for page in range(1, MAX_RULES_READ // 200 + 1):
            res = capabilities.read_call(caps, 'list_redirects', {'per_page': 200, 'page': page, 'regex': False})
            st = res.get('structured') or {}
            rows = st.get('redirects') if isinstance(st, dict) and isinstance(st.get('redirects'), list) else []
            out += [{'id': r.get('id'), 'source': str(r.get('source') or ''), 'target': str(r.get('target') or ''),
                     'code': int(r.get('code') or 301), 'enabled': r.get('enabled', True) is not False}
                    for r in rows if not r.get('regex')]
            if len(rows) < 200:
                break
        return out
    try:
        return indexing._today_cache(cache_domain, 'redirect-rules.json', make)
    except Exception:  # noqa: BLE001
        return []


# ---------------------------------------------------------------- check

def check(ctx):
    reg = ctx.reg
    info = {'languages': reg['languages']['list'], 'default': reg['languages']['default']}
    common.share_types(ctx.pages, info['default'])
    recs, links = common.crawl(ctx.domain)
    rows = {r['url']: r for r in group.page_rows(group.latest_crawl(ctx.domain))}
    scope_h = {p['hotel'] for p in ctx.pages}
    scope_l = {p['lang'] for p in ctx.pages}
    host = common.site_host(ctx.domain)
    site = 'https://' + host + '/'
    by_url = {p['url']: p for p in ctx.pages}
    warnings = []

    def status_of(u):
        rec = recs.get(u)
        return str(rec.get('status_code') or '') if rec else None

    live = {}
    for u, r in rows.items():
        rec = recs.get(u) or {}
        if str(r.get('status') or rec.get('status_code') or '') == '200' and \
                'noindex' not in str(rec.get('robots') or '').lower():
            live[u] = r['lang']
    titles = {u: (recs.get(u) or {}).get('title') or '' for u in live}

    def place(u):
        """The page a finding is about: from pages.csv, else placed by its path in a hotel and language."""
        if u in by_url:
            return by_url[u]
        r = rows.get(u)
        if r:
            return {'hotel': r['hotel'], 'lang': r['lang'], 'url': u, 'cluster': r.get('cluster') or u,
                    'page_type': r.get('page_type') or 'other', 'post_id': None, 'hotel_name': r['hotel']}
        lang = languages.lang_of_path(languages.path_of(u), info)
        near = max((x for x in rows.values() if x['lang'] == lang and
                    languages.path_of(u).startswith(languages.path_of(x['url']))),
                   key=lambda x: len(languages.path_of(x['url'])), default=None)
        hotel = (near or next(iter(rows.values()), {})).get('hotel', '')
        return {'hotel': hotel, 'lang': lang, 'url': u, 'cluster': u, 'page_type': 'other', 'post_id': None,
                'hotel_name': hotel}

    # ---- evidence per address
    ev = defaultdict(lambda: {'sources': set(), 'linked_from': [], 'clicks': 0, 'impressions': 0, 'log_hits': 0,
                              'log_last': '', 'coverage': ''})
    page_urls = set(rows)
    for l in links:
        t = l.get('target_url') or ''
        if l.get('placement') == 'image' or not l.get('is_internal', True) or l.get('source_url') not in page_urls:
            continue
        st = status_of(t)
        if st and st.startswith(('4', '5')) and not _skip(t, host):
            ev[t]['sources'].add('rd_broken_linked')
            ev[t]['linked_from'].append(l['source_url'])
    traffic = indexing._traffic(ctx.domain, reg)
    for u, t in traffic.items():
        if (t.get('clicks') or t.get('impressions')) and u not in live and not _skip(u, host):
            ev[u]['sources'].add('rd_broken_search')
            ev[u]['clicks'], ev[u]['impressions'] = t.get('clicks', 0), t.get('impressions', 0)
    for u, ir in indexing._inspection(ctx.domain).items():
        if ir.get('coverage') == 'Not found (404)' and not _skip(u, host):
            ev[u]['sources'].add('rd_broken_search')
            ev[u]['coverage'] = ir['coverage']
    log, why_not = read_404_log(ctx.caps, ctx.domain)
    if why_not:
        warnings.append(why_not)
    for r in log:
        u = site.rstrip('/') + '/' + str(r['url']).split('?', 1)[0].lstrip('/')
        if _skip(u, host):
            continue
        e = ev[u]
        e['sources'].add('rd_404_log')
        e['log_hits'] += r['hits']
        e['log_last'] = max(e['log_last'], r['last_seen'][:10])
    try:
        sm = indexing._today_cache(ctx.domain, 'sitemap.json', lambda: sitemap_urls(site))
    except Exception:  # noqa: BLE001
        sm = []
    for u in sm:                              # what the address answers is checked below, for every source
        if u not in live and status_of(u) != '200' and not _skip(u, host):
            ev[u]['sources'].add('rd_sitemap_broken')

    # ---- the redirect plugin's rules, and where each sends visitors
    rules = []
    for rule in read_rules(ctx.caps, ctx.domain):
        if not rule['enabled'] or rule['code'] not in (301, 302, 307, 308) or not rule['target']:
            continue
        t = rule['target'] if rule['target'].startswith('http') else \
            site.rstrip('/') + '/' + rule['target'].lstrip('/')
        if not _skip(t, host):
            rules.append((rule, t))

    # ---- one request for each address the crawl has no status for: broken candidates by importance, then the
    # targets of the rules
    todo = sorted((u for u, e in ev.items() if status_of(u) is None),
                  key=lambda u: (-ev[u]['clicks'], -ev[u]['log_hits'], -ev[u]['impressions'], u))
    todo += sorted({t for _, t in rules if status_of(t) is None} - set(todo))
    if len(todo) > MAX_PROBES:
        warnings.append(f'{len(todo)} addresses to check; the {MAX_PROBES} that matter most were checked today, '
                        'run check again tomorrow for the rest')
    probed = _probe_all(ctx.domain, todo[:MAX_PROBES])

    def answer(u):
        st = status_of(u)
        if st is not None:
            return st
        got = probed.get(u)
        return str(got[0]) if got and got[0] else None

    found = []
    for u, e in ev.items():
        st = answer(u)
        if not st or not st.startswith(('4', '5')):
            continue                            # live, already redirected, or could not be reached
        p = place(u)
        if p['hotel'] not in scope_h or p['lang'] not in scope_l:
            continue
        code = next(c for c in ORDER if c in e['sources'])
        parts = [f'status {st}']
        if e['linked_from']:
            src = sorted(set(e['linked_from']))
            parts.append(f'linked from {indexing._n(len(src), "page")}, for example {languages.path_of(src[0])}')
        if e['clicks'] or e['impressions']:
            parts.append(f"{e['clicks']} Search Console clicks, {e['impressions']} impressions")
        if e['coverage']:
            parts.append(f'URL Inspection: {e["coverage"]}')
        if e['log_hits']:
            parts.append(f"{e['log_hits']} visits in the 404 log, last on {e['log_last']}")
        if 'rd_sitemap_broken' in e['sources']:
            parts.append('listed in the sitemap')
        tgt, why_t, alts = _targets(u, p['lang'], live, info, titles)
        found.append(common.finding(code, p, '; '.join(parts), fix='redirect', suggested=tgt,
                                    extra={'source': _src(u), 'target_reason': why_t, 'alternatives': alts,
                                           'evidence': sorted(e['sources'])}))

    # ---- redirect chains and loops the crawl followed
    for u, rec in recs.items():
        if not str(rec.get('status_code') or '').startswith('3') or _skip(u, host):
            continue
        chain = _final(recs, u)
        loop = chain[-1] in chain[:-1]
        if len(chain) <= 2 and not loop:
            continue
        p = place(u)
        if p['hotel'] not in scope_h or p['lang'] not in scope_l:
            continue
        shown = ' > '.join(languages.path_of(x) for x in chain)
        if loop:
            found.append(common.finding('rd_redirect_loop', p, 'redirect loop: ' + shown,
                                        manual=STEPS['loop'].format(src=_src(u), chain=shown)))
        elif str((recs.get(chain[-1]) or {}).get('status_code') or '') == '200':
            found.append(common.finding('rd_redirect_chain', p, shown, fix='redirect', suggested=chain[-1],
                                        extra={'source': _src(u), 'old': chain[1], 'alternatives': []}))

    # ---- rules of the redirect plugin that send visitors to a broken page
    seen = {f['source'] for f in found if f.get('source')}
    for rule, t in rules:
        if rule['source'] in seen:
            continue
        if PLACEHOLDER.search(str(rule['source'])) or PLACEHOLDER.search(str(rule.get('target') or '')):
            p = place(site.rstrip('/') + '/')
            found.append(common.finding('rd_placeholder_rule', p, f"rule {rule['id']}: {rule['source']} > "
                                        f"{rule.get('target')}", key_parts=(str(rule['id']),), suggested='delete',
                                        manual=STEPS['placeholder'].format(id=rule['id'], src=rule['source'],
                                                                           tgt=rule.get('target'))))
            continue
        st = answer(t)
        if not st or not st.startswith(('4', '5')):
            continue
        u = site.rstrip('/') + '/' + rule['source'].lstrip('/')
        p = place(u)
        if p['hotel'] not in scope_h or p['lang'] not in scope_l:
            continue
        tgt, why_t, alts = _targets(t, p['lang'], live, info, titles)
        found.append(common.finding('rd_redirect_to_broken', p,
                                    f"rule {rule['id']}: {rule['source']} > {languages.path_of(t)} (status {st})",
                                    fix='redirect', suggested=tgt,
                                    extra={'source': rule['source'], 'old': rule['target'], 'target_reason': why_t,
                                           'alternatives': alts}))
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': [], 'warnings': warnings}


def worklist(chk):
    return common.worklist(chk, PLAIN, context_of=lambda f, p: {
        'source': f.get('source', ''), 'target_reason': f.get('target_reason', ''),
        'alternatives': f.get('alternatives', [])})


# ---------------------------------------------------------------- drafts and items

def check_one(d, f, ctx):
    if not d.get('target'):
        return ['send {"finding": ..., "accept": true, "why": "..."}, a "target" (a live page in the same '
                'language), or skip it'], []
    if f['fix'] != 'redirect':
        return ['this is a Chrome task: accept it or skip it'], []
    t = str(d['target'])
    rows = {r['url']: r for r in group.page_rows(group.latest_crawl(ctx.domain))}
    recs, _ = common.crawl(ctx.domain)
    r = rows.get(t)
    if not r:
        return [f'{t} is not a page of this site the crawl found'], []
    if r['lang'] != f['lang']:
        return [f'{t} is in {common.lname(r["lang"])}: the redirect must stay in {common.lname(f["lang"])}'], []
    if str(r.get('status')) != '200' or 'noindex' in str((recs.get(t) or {}).get('robots') or '').lower():
        return [f'{t} is not a live, indexable page'], []
    if _src(t).rstrip('/') == str(f.get('source', '')).rstrip('/'):
        return ['the target is the broken address itself'], []
    return [], []


def build_items(d, f, ctx):
    caps, why = ctx.caps, d.get('why', '')
    if f['fix'] != 'redirect':
        return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, caps)]
    new = str(d.get('target') or f['suggested'])
    old = f.get('old', '') if f['code'] in ('rd_redirect_chain', 'rd_redirect_to_broken') else ''
    if caps and caps.get('connected') and capabilities.supported(caps, 'list_redirects'):
        try:
            old = common._redirect_target(caps, f['source'])
        except LookupError:
            pass
    it = common.item(f, 'redirect', old, new, why, caps, target_id=f['source'])
    if f['code'] == 'rd_redirect_chain' and not old and not it['manual']:
        it.update(manual=True, manual_reason=STEPS['server'])
    return [it]


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def _method(chk, c):
    c['method'] = [
        f"Checked on {kr.day_text(chk['generated_on'])}: error pages in the crawl and the pages linking to them, "
        'Search Console pages with clicks or impressions and URL Inspection "Not found (404)", the site\'s 404 log '
        f'(at least {LOG_MIN_HITS} visits in {LOG_DAYS} days, not yet redirected), the live sitemap, and the rules '
        'of the redirect plugin.',
        'An address the crawl did not reach was checked with one request; one that answers or already redirects is '
        'left alone. Files, attack probes and WordPress system paths are not redirected.',
        'Each broken address gets a permanent (301) redirect to the live page in the same language whose address is '
        'most like it, else the nearest page above it, else the home page in that language.',
        'Redirects are written to the site\'s redirect plugin (Redirection, Rank Math or Yoast Premium). Chains are '
        'shortened to one step; loops and redirects made by the server are Chrome tasks.']
    return c['method']


register(Activity(
    name=NAME, label='Redirections', operations=('write_redirect', 'list_redirects', 'read_404_log'),
    needs_keywords=False, check=check, worklist=worklist, validate=validate, to_items=to_items, rules=RULES,
    fields=('redirect',), plain=PLAIN, status_label='Broken addresses', unit='address',
    **common.hooks(), doc={**common.DOC, 'method': _method,
                           'changes_why': 'Each block is one address that is broken or redirects badly.'}))
