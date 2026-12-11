"""Activity: internal-links, the links between the site's own pages.

check, from the crawl's links (menus, footers and page text; image links count only for reaching a page):
- orphan pages: an indexable page no other page in its language links to;
- important pages more than 3 clicks from the language's home page (counted along links in the same language);
- a hotel's home page with no link to its rooms, dining, offers or location page; a group home with no link to a
  hotel's home page;
- links in page text to a page in another language (outside the language switcher): fix, the same page in the
  link's own language;
- links to a redirect (fix: the final page) or to an error page (a Chrome task);
- link text that says nothing ("click here", "read more") and links with no text (a Chrome task).

draft: for a page that needs links, Claude picks up to 3 existing phrases on other pages of the same language and
turns each into a link: {"finding", "links": [{"source": url, "phrase": "exact text on that page"}]}. The phrase
must be on the source page once, word for word, not already a link, and should carry the target page's keyword in
that language. Nothing else on the page changes. The other fixes are decided by the code (accept or skip).
apply: replace-text on the source post (the phrase becomes the same phrase inside a link; a link's address becomes
the right one). Menus and footers are Chrome tasks.
"""
import re
from collections import defaultdict, deque

from ... import group, languages
from ... import keyword_research as kr
from .. import capabilities
from . import Activity, common, register
from .indexing import IMPORTANT_TYPES, SYSTEM

NAME = 'internal-links'
MAX_LINKS = 3
MAX_DEPTH = 3
HOME_TARGETS = ('rooms', 'dining', 'offers', 'location')
GENERIC = {'click here', 'read more', 'more', 'here', 'learn more', 'find out more', 'details', 'more info',
           'mehr', 'hier', 'weiterlesen', 'mehr erfahren', 'en savoir plus', 'ici', 'lire la suite', 'plus',
           'leer más', 'aquí', 'más', 'ver más', 'scopri di più', 'qui', 'leggi di più', 'подробнее', 'здесь',
           'читать далее', 'далее', 'اقرأ المزيد', 'المزيد', 'هنا', '了解更多', '更多', '点击这里', '查看更多'}
PLAIN = {
    'link_orphan': 'No page in this language links to this page',
    'link_deep': 'An important page is more than 3 clicks from the home page',
    'link_home_missing': 'The hotel\'s home page does not link to a main page',
    'link_group_missing': 'The group home page does not link to a hotel',
    'link_cross_lang': 'A link in the text goes to a page in another language',
    'link_to_redirect': 'A link goes through a redirect',
    'link_to_broken': 'A link goes to an error page',
    'link_generic': 'Link text that says nothing about the page it opens',
    'link_no_text': 'Links with no text'}
NEEDS_LINKS = ('link_orphan', 'link_deep', 'link_home_missing', 'link_group_missing')
RULES = ('For a page that needs links (worklist "candidates"), turn up to 3 existing phrases on other pages of the '
         'same language into links: {"finding": <id>, "links": [{"source": "<url>", "phrase": "..."}], "why": '
         '"..."}. Copy the phrase word for word from a candidate\'s "sentences" (2 to 8 words, on that page once, '
         'not already a link), and pick one that says what the target page is, best with its keyword ("keywords") '
         'in that language. Nothing else is changed. When "source" is given (a home page), use that page. Other '
         'findings: {"finding": <id>, "accept": true, "why": "..."}. Leave one with {"finding": <id>, "skip": true, '
         '"reason": "..."}.')
STEPS = {
    'broken': 'change or remove the link to {target} ({why}) on this page',
    'generic': ('rewrite the link text {anchors} so it says what the linked page is, for example the room or '
                'restaurant name'),
    'no_text': ('{n} links on this page have no text (an icon or a picture without a description): give each a '
                'text or an image description that says where it goes'),
    'nav': 'the link is in the {where}: change it in Appearance > Menus or the theme\'s {where} template',
    'prefix': 'other links on this page start with the same address, so only wp-admin (Claude in Chrome) can change this one safely'}


def _live_rows(domain):
    rows = {r['url']: r for r in group.page_rows(group.latest_crawl(domain))}
    return rows, {u for u, r in rows.items() if str(r.get('status')) == '200' and
                  str(r.get('indexable')).lower() != 'false'}


def _depths(rows, links, info):
    """{url: clicks from its language's home page} along links in the same language."""
    graph = defaultdict(set)
    for l in links:
        s, t = l.get('source_url'), l.get('target_url')
        if s in rows and t in rows and rows[s]['lang'] == rows[t]['lang']:
            graph[s].add(t)
    out = {}
    for l in info['languages']:
        root = next((u for u, r in rows.items() if r['lang'] == l['code'] and languages.path_of(u) == l['prefix']),
                    None)
        if not root:
            continue
        out[root] = 0
        q = deque([root])
        while q:
            u = q.popleft()
            for v in graph[u]:
                if v not in out:
                    out[v] = out[u] + 1
                    q.append(v)
    return out


def _hotel_home(reg, slug, lang, ps):
    """The hotel's own home page in a language: its path in site.json, else its home-type page nearest the root
    that is not the language's root (in a group, that is the group's home)."""
    h = next((x for x in reg.get('hotels') or [] if x['slug'] == slug), {})
    want = set((h.get('paths') or {}).get(lang) or [])
    hit = next((p for p in ps if languages.path_of(p['url']) in want), None)
    if hit:
        return hit
    homes = sorted((p for p in ps if p['page_type'] == 'home'), key=lambda p: len(languages.path_of(p['url'])))
    if reg.get('type') == 'group':
        homes = [p for p in homes if languages.path_of(p['url']).strip('/').count('/') > 0 or
                 len(languages.path_of(p['url']).strip('/')) > 2]
    return homes[0] if homes else None


def check(ctx):
    reg = ctx.reg
    info = {'languages': reg['languages']['list'], 'default': reg['languages']['default']}
    common.share_types(ctx.pages, info['default'])
    recs, links = common.crawl(ctx.domain)
    rows, live = _live_rows(ctx.domain)
    host = languages.host_of(common.site_host(ctx.domain))
    for u, rec in recs.items():          # redirect and error pages are not in pages.csv
        st = str(rec.get('status_code') or '')
        if u not in rows and languages.host_of(u) == host and st.startswith(('3', '4', '5')) and                 not SYSTEM.search(languages.path_of(u)):
            rows[u] = {'url': u, 'hotel': '', 'lang': languages.lang_of_path(languages.path_of(u), info),
                       'cluster': '', 'page_type': 'other', 'status': st}
    # the crawl keeps the final status of a redirected address (200) and the hop as the address itself; its
    # inlinks_3xx.csv has the real first hop and where it ends
    hops = {}
    crawl_dir = group.latest_crawl(ctx.domain)
    f3 = crawl_dir / 'inlinks_3xx.csv' if crawl_dir else None
    if f3 and f3.exists():
        import csv
        with open(f3, encoding='utf-8-sig', newline='') as fh:
            for r in csv.DictReader(fh):
                if str(r.get('first_hop_status') or '').startswith('3') and r.get('target_url'):
                    hops[r['target_url']] = r.get('redirects_to') or ''
    for u, fin in hops.items():
        if u in rows:
            rows[u] = {**rows[u], 'status': '301'}
        elif languages.host_of(u) == host:
            rows[u] = {'url': u, 'hotel': '', 'lang': languages.lang_of_path(languages.path_of(u), info),
                       'cluster': '', 'page_type': 'other', 'status': '301'}
    by_url = {p['url']: p for p in ctx.pages}
    depth = _depths(rows, links, info)
    inl = defaultdict(set)
    out_l = defaultdict(list)
    for l in links:
        s, t = l.get('source_url'), l.get('target_url')
        if s in rows and t in rows and s != t:
            out_l[s].append(l)
            if l.get('placement') != 'image' and rows[s]['lang'] == rows[t]['lang']:
                inl[t].add(s)
    clusters = defaultdict(dict)
    for u, r in rows.items():
        if r.get('cluster'):
            clusters[r['cluster']][r['lang']] = u
    found = []
    for p in ctx.pages:
        u = p['url']
        if SYSTEM.search(languages.path_of(u)):
            continue
        if not inl.get(u) and p['page_type'] != 'home':
            found.append(common.finding('link_orphan', p, 'no links from other pages in this language',
                                        fix='links'))
        elif p['page_type'] in IMPORTANT_TYPES and depth.get(u, 99) > MAX_DEPTH and inl.get(u) and                 not re.search(r'/page/\d+/$', languages.path_of(u)):
            d = depth.get(u)
            found.append(common.finding('link_deep', p, f'{d} clicks from the home page' if d is not None
                                        else 'not reachable from the home page by links', fix='links'))
        generic, no_text = [], 0
        for l in out_l.get(u, []):
            t, place = l['target_url'], l.get('placement', 'body')
            tr = rows.get(t) or {}
            st = str(tr.get('status') or '')
            anchor = str(l.get('anchor_text') or '').strip()
            if place == 'body' and tr.get('lang') and tr['lang'] != p['lang']:
                twin = clusters.get(tr.get('cluster'), {}).get(p['lang'])
                found.append(common.finding(
                    'link_cross_lang', p, f'links to {languages.path_of(t)} ({common.lname(tr["lang"])})',
                    fix='swap' if twin else 'manual', suggested=twin,
                    manual='' if twin else f'there is no {common.lname(p["lang"])} version of '
                                           f'{languages.path_of(t)}: link another page or remove the link',
                    extra={'old': t, 'placement': place}, key_parts=(t,)))
            elif st.startswith('3'):
                final = (recs.get(t) or {}).get('redirects') or []
                final = hops.get(t) or next((h['url'] for h in reversed(final) if h.get('url') and h['url'] != t), '')
                found.append(common.finding('link_to_redirect', p, f'{languages.path_of(t)} redirects'
                                            + (f' to {languages.path_of(final)}' if final else ''),
                                            fix='swap' if final else 'manual', suggested=final or None,
                                            manual='' if final else STEPS['broken'].format(target=t, why='a redirect'),
                                            extra={'old': t, 'placement': place}, key_parts=(t,)))
            elif st.startswith(('4', '5')):
                found.append(common.finding('link_to_broken', p, f'{languages.path_of(t)} returns {st}',
                                            manual=STEPS['broken'].format(target=languages.path_of(t),
                                                                          why=f'status {st}'), key_parts=(t,)))
            if place == 'body':
                if kr.norm(anchor) in GENERIC:
                    generic.append(anchor)
                elif anchor in ('', '(no text)'):
                    no_text += 1
        if generic:
            found.append(common.finding('link_generic', p, ', '.join(f'"{a}"' for a in sorted(set(generic))),
                                        manual=STEPS['generic'].format(anchors=', '.join(
                                            f'"{a}"' for a in sorted(set(generic))))))
        if no_text >= 3:
            found.append(common.finding('link_no_text', p, f'{no_text} links', manual=STEPS['no_text'].format(n=no_text)))
    # home pages and the main pages they should link to
    by_hl = defaultdict(list)
    for p in ctx.pages:
        by_hl[(p['hotel'], p['lang'])].append(p)
    for (h, lg), ps in by_hl.items():
        home = _hotel_home(reg, h, lg, ps)
        if not home:
            continue
        linked = {l['target_url'] for l in out_l.get(home['url'], []) if l.get('placement') != 'image'}
        for t in HOME_TARGETS:
            cands = sorted((p for p in ps if p['page_type'] == t), key=lambda p: depth.get(p['url'], 99))
            if cands and not any(c['url'] in linked for c in cands):
                found.append(common.finding('link_home_missing', cands[0], f'the {t} page is not linked from '
                                            f'{languages.path_of(home["url"])}', fix='links',
                                            extra={'source': home['url']}, key_parts=(home['url'],)))
    if reg.get('type') == 'group':
        for lg in {p['lang'] for p in ctx.pages}:
            pre = next((l['prefix'] for l in info['languages'] if l['code'] == lg), '/')
            ghome = next((p for p in ctx.pages if p['lang'] == lg and languages.path_of(p['url']) == pre), None)
            if not ghome:
                continue
            linked = {l['target_url'] for l in out_l.get(ghome['url'], []) if l.get('placement') != 'image'}
            for (h, lg2), ps in by_hl.items():
                if lg2 != lg or h == 'group':
                    continue
                hh = _hotel_home(reg, h, lg, ps)
                if hh and hh['url'] not in linked and hh['url'] != ghome['url']:
                    found.append(common.finding('link_group_missing', hh, f'not linked from '
                                                f'{languages.path_of(ghome["url"])}', fix='links',
                                                extra={'source': ghome['url']}, key_parts=(ghome['url'],)))
    for f in found:
        if f['code'] in NEEDS_LINKS:
            f['already'] = sorted(inl.get(f['url'], ()))
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': []}


# ---------------------------------------------------------------- worklist: candidate source pages and sentences

def _sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?。！？؟])\s+|\n+', text) if 12 <= len(s.strip()) <= 300]


def _context(domain, ctx_pages=None):
    from .. import verify
    rows, live = _live_rows(domain)
    recs, links = common.crawl(domain)
    linked, inl = defaultdict(set), defaultdict(set)
    for l in links:
        linked[l.get('source_url')].add(l.get('target_url'))
        s_, t_ = l.get('source_url'), l.get('target_url')
        if l.get('placement') != 'image' and s_ != t_ and s_ in rows and t_ in rows and \
                rows[s_]['lang'] == rows[t_]['lang']:
            inl[t_].add(s_)
    by_url = {p['url']: p for p in ctx_pages or []}
    reg = group.load(domain) or {}
    brand = {w for n in [h.get('name', '') for h in reg.get('hotels') or []] + [(reg.get('group') or {}).get('name', '')]
             for w in kr.norm(n).split()} | {'hotel', 'hotels', 'resort', 'page'}
    texts = {}

    def text_of(u):
        if u not in texts:
            texts[u] = _sentences(common.parse(common.page_html(domain, u, verify.fetch))['text'])
        return texts[u]

    def context_of(f, p):
        if f['code'] not in NEEDS_LINKS:
            return {}
        kws = [k['keyword'] for k in (p.get('keywords') or by_url.get(f['url'], {}).get('keywords') or [])][:5]
        title = re.split(r' [|\-–·] ', str((recs.get(f['url']) or {}).get('title') or ''))[0]
        words = {w for t in kws + [title, languages.path_of(f['url']).replace('-', ' ').replace('/', ' ')]
                 for w in kr.norm(t).split() if len(w) > 3} - brand
        if f.get('source'):
            pool = [f['source']]
        else:      # pages in the same language that are linked themselves and do not link here yet
            pool = [u for u, r in rows.items() if u in live and r['lang'] == f['lang'] and u != f['url']
                    and inl.get(u) and f['url'] not in linked.get(u, ()) and not SYSTEM.search(languages.path_of(u))
                    and r['hotel'] in (f['hotel'], 'group')]
            pool.sort(key=lambda u: -len(set(kr.norm(str((recs.get(u) or {}).get('title') or '')).split()) & words))
            pool = pool[:15]
        seen = defaultdict(int)
        for u in pool:
            for sn in set(text_of(u)):
                seen[sn] += 1
        cands = []
        for u in pool:
            body = [sn for sn in text_of(u) if seen[sn] < 3 or len(pool) < 3]     # menu and footer text: no
            hits = [sn for sn in body if words & set(kr.norm(sn).split())][:3]
            if hits or f.get('source'):
                cands.append({'source': u, 'sentences': hits or body[:3]})
            if len(cands) >= 5:
                break
        return {'keywords': kws, 'candidates': cands, 'source': f.get('source', '')}
    return context_of


def worklist(chk):
    return common.worklist(chk, PLAIN, _context(chk['domain'], chk.get('pages')))


# ---------------------------------------------------------------- drafts and items

def check_one(d, f, ctx):
    if f['code'] not in NEEDS_LINKS:
        return ['this fix is decided by the code: send {"finding": ..., "accept": true, "why": "..."} or skip it'], []
    from .. import verify
    errs, warns = [], []
    ls = d.get('links') or []
    if not ls:
        return ['add "links": up to 3 {"source", "phrase"}'], []
    if len(ls) > MAX_LINKS:
        errs.append(f'at most {MAX_LINKS} links per page')
    rows, live = _live_rows(ctx.domain)
    _, links = common.crawl(ctx.domain)
    linked = defaultdict(set)
    for l in links:
        linked[l.get('source_url')].add(l.get('target_url'))
    kws = [k['keyword'] for p in ctx.pages if p['url'] == f['url'] for k in p.get('keywords') or []]
    for x in ls:
        src, phrase = str(x.get('source') or ''), str(x.get('phrase') or '').strip()
        if f.get('source') and src != f['source']:
            errs.append(f'the link must go on {languages.path_of(f["source"])}')
            continue
        r = rows.get(src)
        if not r or src not in live:
            errs.append(f'{src} is not a live page of the site')
            continue
        if r['lang'] != f['lang']:
            errs.append(f'{languages.path_of(src)} is in {common.lname(r["lang"])}, the page is '
                        f'{common.lname(f["lang"])}')
            continue
        if src == f['url'] or f['url'] in linked.get(src, ()):
            errs.append(f'{languages.path_of(src)} already links to the page')
            continue
        n = len(phrase.split()) if f['lang'] not in ('zh', 'ja', 'th') else max(1, len(phrase) // 2)
        if not 2 <= n <= 8:
            errs.append(f'"{phrase[:40]}": a phrase of 2 to 8 words')
        pp = common.parse(common.page_html(ctx.domain, src, verify.fetch))
        count = pp['text'].count(phrase)
        if count != 1:
            errs.append(f'"{phrase[:40]}" is on {languages.path_of(src)} {count} times, not once')
        if any(phrase in t for _, t in pp['links']):
            errs.append(f'"{phrase[:40]}" is already a link')
        if kws and not any(set(kr.norm(k).split()) & set(kr.norm(phrase).split()) for k in kws):
            warns.append(f'"{phrase[:40]}" has none of the page\'s keywords')
    return errs, warns


def _resolve(caps, url):
    if not caps or not caps.get('connected'):
        return None
    return (capabilities.resolve_urls(caps, [url]).get(url) or {}).get('post_id')


def _on(it, url, lang, pid):
    it.update(url=url, lang=lang, post_id=pid)
    it['checks']['post_id'] = pid
    return it


def build_items(d, f, ctx):
    caps, why = ctx.caps, d.get('why', '')
    if f['code'] in NEEDS_LINKS:
        out = []
        for x in d.get('links') or []:
            src, phrase = x['source'], x['phrase'].strip()
            pid = _resolve(caps, src)
            it = common.item(f, 'text', phrase, f'<a href="{f["url"]}">{phrase}</a>', why, caps,
                             checks={'link': f['url'], 'post_id': pid})
            out.append(_on(it, src, f['lang'], pid))
        return out
    if f['fix'] == 'swap':
        old, new = f['old'], f['suggested']
        _, links = common.crawl(ctx.domain)
        others = {l['target_url'] for l in links if l.get('source_url') == f['url'] and l['target_url'] != old}
        manual = ''
        if f.get('placement') in ('navigation', 'footer'):
            manual = STEPS['nav'].format(where='menu' if f['placement'] == 'navigation' else 'footer')
        elif any(o.startswith(old) for o in others):
            manual = STEPS['prefix']
        pid = f.get('post_id') or _resolve(caps, f['url'])
        return [common.item(f, 'text', old, new, why, caps, manual=manual,
                            checks={'swap': True, 'post_id': pid})]
    return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, caps)]


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def public_value(page, it):
    """A new link: the phrase linked to the target; a changed address: which of the two the page links to."""
    ch = it.get('checks') or {}
    if not page:
        return None
    pp = common.parse(page)
    hrefs = {h for h, _ in pp['links']}
    if ch.get('link'):
        return it['new'] if any(h == ch['link'] and t.strip() == it['old'] for h, t in pp['links']) else it['old']
    if ch.get('swap'):
        return it['new'] if it['new'] in hrefs and it['old'] not in hrefs else it['old'] if it['old'] in hrefs else ''
    return common.public_value(page, it)


def _method(chk, c):
    c['method'] = [
        f"Checked the links of {len(chk['pages'])} pages on {kr.day_text(chk['generated_on'])}, as the crawl read "
        'them: menus, footers and the text of each page.',
        'Clicks from the home page are counted along links in the same language.',
        'A new link turns a phrase already on the page into a link, word for word: nothing else on the page changes.',
        'Link text uses the linked page\'s keyword in that language where the page already has the words.',
        'Menus, footers, empty links and vague link text are Chrome tasks.']
    return c['method']


register(Activity(
    name=NAME, label='Internal links', operations=('write_content',), needs_keywords=True, check=check,
    worklist=worklist, validate=validate, to_items=to_items, rules=RULES, fields=('text',), plain=PLAIN,
    status_label='Link problems', unit='page',
    **{**common.hooks(), 'public_value': public_value},
    doc={**common.DOC, 'method': _method,
         'changes_why': 'Each block is the page that gets the link. "Now" is the phrase as it is, "Proposed" the '
                        'same phrase as a link.'}))
