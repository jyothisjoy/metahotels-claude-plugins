"""Activity: hreflang, the language setup Google reads to show each guest the page in their language.

check, from the crawl and translations.json (the clusters of pages that are the same page in other languages):
- translations not linked: a page in a cluster with no hreflang tags, a tag that names another page than the
  cluster's page in that language (/ar/room/ naming /our-hotels/ as its English page), a tag the other page does not
  return (one-way), a language of the cluster the page does not name. One finding per cluster, fixed by linking the
  cluster's posts as translations of each other (Polylang / WPML) when every page is a post the site resolves.
- hreflang pointing to a page that is not live (error, redirect or noindex); no self-reference; no x-default
  (a setting of the language plugin, one finding for the site);
- canonical pointing to a page in another language (fixed through the SEO plugin's canonical field);
- <html lang> missing or another language; title / H1 not in the page's language (untranslated);
- language switcher links Google cannot follow (no link from a page to its other languages), one finding per hotel.
Pages that exist in some languages only go to the "missing translations" list (not fixed here).

draft: the code decides every fix; Claude explains each finding in plain words ("why") or skips it with a reason.
apply: link_translations and the canonical field; plugin settings are Chrome tasks with the steps.
"""
import json
from collections import defaultdict

from ... import group, languages
from ... import keyword_research as kr
from .. import capabilities
from . import Activity, common, register
from .titles import wrong_language

NAME = 'hreflang'
PLAIN = {
    'hreflang_not_linked': 'Language versions are not linked to each other correctly',
    'hreflang_bad_target': 'A language link points to a page that is not live',
    'hreflang_no_self': 'The page does not list itself among its languages',
    'hreflang_xdefault_missing': 'No default language (x-default) for guests in other languages',
    'hreflang_canonical_other_lang': 'Canonical URL points to a page in another language',
    'hreflang_html_lang': 'The page does not say which language it is in',
    'hreflang_untranslated': 'The page is not translated',
    'hreflang_switcher': 'Google cannot follow the language switcher',
    'hreflang_retired_lang': 'Pages still link to a language that was taken down'}
RULES = ('The code has decided every fix (worklist "suggested" and "manual"). For each finding send '
         '{"finding": <id>, "accept": true, "why": "..."}: one or two plain English sentences for the hotel saying '
         'what goes wrong for guests or Google and what the fix does. No jargon without a few words on what it '
         'means. Leave a finding as it is with {"finding": <id>, "skip": true, "reason": "..."}.')

STEPS = {
    'xdefault': ('add x-default, the page shown to guests whose language the site does not have. WPML: WPML > '
                 'Languages > SEO Options, choose the x-default language. Polylang: a developer adds it with the '
                 'pll_rel_hreflang_attributes filter, pointing to the {default} page'),
    'self': ('the language plugin prints the other languages but not this page: check the page is assigned to '
             '{lang} in Polylang / WPML and that no SEO plugin setting removes the hreflang tags'),
    'bad': ('in Polylang / WPML, link the live {lang} page as the translation of this page (or remove the link) '
            'so the {lang} language link stops pointing to {target} ({why})'),
    'html': ('the theme prints <html lang="{got}">: it should take the language from Polylang / WPML. Check the page '
             'is assigned to {lang}; if it is, the theme header has a fixed lang attribute for the developer to fix'),
    'untranslated': ('translate the title and heading of this {lang} page (they are in another language), or '
                     'unpublish the page until it is translated'),
    'switcher': ('{n} pages link to none of their other languages in the HTML: the language switcher is built by '
                 'JavaScript or hidden. Use the language plugin\'s switcher widget or menu item, which prints '
                 'normal links'),
    'unresolved': ('{pages} {verb} not a WordPress post (an archive or another system\'s page): set its language '
                   'pages in the language plugin\'s settings for archives, or by the developer'),
    'retired': ('{lang} pages already redirect, but {n} pages still name them as their {lang} version: in Polylang '
                '(Languages) deactivate or delete {lang} (its posts stay as drafts), or in WPML hide the language; '
                'then purge the cache. If {lang} is coming back, translate the pages instead'),
    'already': ('the posts are already linked in the language plugin, but the pages show other links: purge the '
                'cache, then check the theme or SEO plugin does not print its own hreflang tags')}


def _info(reg):
    return {'languages': reg['languages']['list'], 'default': reg['languages']['default']}


def _clusters(domain):
    c = group.latest_crawl(domain)
    tr = languages.load_or_cluster(c) if c else {}
    out = {}
    for cl in tr.get('clusters') or []:
        out[cl['id']] = {m['lang']: m['url'] for m in cl['members']}
    return out


def _live(rec):
    """'' when the page is live and indexable, else why not."""
    if not rec:
        return 'not found by the crawl'
    st = rec.get('status_code')
    if st and int(st) != 200:
        return f'status {st}'
    if rec.get('redirects'):
        return 'it redirects'
    if 'noindex' in str(rec.get('robots') or '').lower():
        return 'noindex'
    return ''


def _core(t):
    """A title without the site name after its last separator ("Lobby - Nubian Hotels" -> "Lobby")."""
    t = str(t or '').strip()
    for sep in (' | ', ' - ', ' – ', ' · '):
        if sep in t:
            t = t.rsplit(sep, 1)[0]
            break
    return t.strip()


def check(ctx):
    reg = ctx.reg
    info, default = _info(reg), common.lang_of(reg)
    common.share_types(ctx.pages, default)
    recs, links = common.crawl(ctx.domain)
    clusters = _clusters(ctx.domain)
    out_links = defaultdict(set)
    for l in links:
        out_links[l.get('source_url')].add(l.get('target_url'))
    found, cluster_problems = [], defaultdict(list)
    by_url = {p['url']: p for p in ctx.pages}
    no_x, with_tags, switch = 0, 0, defaultdict(list)
    missing = []
    for p in ctx.pages:
        url, rec = p['url'], recs.get(p['url']) or {}
        mem = dict(clusters.get(p['cluster']) or {p['lang']: url})
        tags = {}
        for t in rec.get('hreflang') or []:
            tags.setdefault(languages.norm(t.get('lang')), t.get('url'))
        got = rec.get('lang') or ''
        if not got or languages.norm(got) != p['lang']:
            found.append(common.finding('hreflang_html_lang', p, f'<html lang="{got}"> on a {common.lname(p["lang"])} '
                                        'page', manual=STEPS['html'].format(got=got, lang=common.lname(p['lang']))))
        if p['lang'] != default:
            twin = recs.get(mem.get(default, '')) or {}
            text = f"{_core(rec.get('title'))} {_core(rec.get('h1'))}".strip()
            brands = (p.get('brand_names') or []) + [p.get('group_name') or '']
            twin_t = _core(twin.get('title')) if default == 'en' and len([w for w in text.split() if w.isalpha()]) >= 3 else ''
            why = wrong_language(text, p['lang'], [b for b in brands if b], en_twin=twin_t)
            if text and why:
                found.append(common.finding('hreflang_untranslated', p, why,
                                            manual=STEPS['untranslated'].format(lang=common.lname(p['lang']))))
                missing.append({'hotel': p['hotel'], 'url': url, 'page_type': p['page_type'],
                                'missing': [f"{p['lang']} (not translated)"]})
        canon = str(rec.get('canonical_url') or '')
        if canon and canon.rstrip('/') != url.rstrip('/') and \
                languages.lang_of_path(languages.path_of(canon), info) != p['lang']:
            found.append(common.finding('hreflang_canonical_other_lang', p, f'canonical is {canon}', fix='canonical',
                                        suggested=url, extra={'old': canon}))
        if len(mem) < 2:
            continue
        path = languages.path_of(url)
        if not (set(mem.values()) - {url}) & out_links.get(url, set()):
            switch[p['hotel']].append(path)
        if not tags:
            cluster_problems[p['cluster']].append(f'{path} has no language links')
            continue
        with_tags += 1
        if 'x-default' not in tags:
            no_x += 1
        if url not in tags.values():
            found.append(common.finding('hreflang_no_self', p, 'no hreflang for the page itself',
                                        manual=STEPS['self'].format(lang=common.lname(p['lang']))))
        for lang, target in tags.items():
            if lang == 'x-default' or target == url:
                continue
            bad = _live(recs.get(target))
            tpath = languages.path_of(target or '')
            if bad and bad != 'not found by the crawl':
                found.append(common.finding(
                    'hreflang_bad_target', p, f'{lang} points to {tpath} ({bad})',
                    manual=STEPS['bad'].format(lang=common.lname(lang), target=tpath, why=bad), key_parts=(lang,)))
            elif languages.lang_of_path(tpath, info) != lang or (mem.get(lang) and mem[lang] != target):
                cluster_problems[p['cluster']].append(f'{path} names {tpath} as its {common.lname(lang)} page')
            elif url not in {t.get('url') for t in (recs.get(target) or {}).get('hreflang') or []}:
                cluster_problems[p['cluster']].append(f'{tpath} does not link back to {path}')
        for lang, u in mem.items():
            if lang not in tags and u != url and not _live(recs.get(u)):
                cluster_problems[p['cluster']].append(f'{path} does not name its {common.lname(lang)} page')
    for cl, probs in cluster_problems.items():
        mem = clusters.get(cl) or {}
        good = {l: u for l, u in mem.items() if not _live(recs.get(u))}
        home = by_url.get(good.get(default)) or next((by_url[u] for u in good.values() if u in by_url), None) or \
            next(p for p in ctx.pages if p['cluster'] == cl)
        uniq = list(dict.fromkeys(probs))
        found.append(common.finding('hreflang_not_linked', home, '; '.join(uniq[:4]) + (
            f' (and {len(uniq) - 4} more)' if len(uniq) > 4 else ''), fix='translations',
            suggested=dict(sorted(good.items())), key_parts=(cl,)))
    homes = {}
    for p in ctx.pages:
        if p['page_type'] == 'home' and p['lang'] == default:
            homes.setdefault(p['hotel'], p)
    first = next(iter(homes.values()), ctx.pages[0] if ctx.pages else None)
    if no_x and first:
        found.append(common.finding('hreflang_xdefault_missing', first,
                                    f'{no_x} of {with_tags} pages with language links have no x-default',
                                    manual=STEPS['xdefault'].format(default=common.lname(default))))
    for slug, paths_ in switch.items():
        h = homes.get(slug) or first
        if h:
            found.append(common.finding('hreflang_switcher', h, f'{len(paths_)} pages, for example '
                                        + ', '.join(paths_[:3]), manual=STEPS['switcher'].format(n=len(paths_)),
                                        key_parts=(slug,)))
    found = _retired(found, ctx.pages)
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': missing}


RETIRED_MIN = 5


def _retired(found, pages):
    """Many pages whose link to one language points to a redirect: that language was retired (its pages already
    redirect). One task per language instead of one per page: take the language out of the language plugin (or
    hide it) so the links stop."""
    by = defaultdict(list)
    for f in found:
        if f['code'] == 'hreflang_bad_target' and f['detail'].endswith('(it redirects)'):
            by[f['detail'].split(' points to ')[0]].append(f)
    out = [f for f in found if not (f['code'] == 'hreflang_bad_target' and
                                    len(by.get(f['detail'].split(' points to ')[0], [])) >= RETIRED_MIN and
                                    f['detail'].endswith('(it redirects)'))]
    for lang, fs in by.items():
        if len(fs) < RETIRED_MIN:
            continue
        first = next((p for p in pages if p['url'] == fs[0]['url']), None) or fs[0]
        out.append(common.finding(
            'hreflang_retired_lang', first, f'{len(fs)} pages link to {common.lname(lang)} pages that redirect: the '
            'language looks retired', key_parts=(lang,),
            manual=STEPS['retired'].format(lang=common.lname(lang), n=len(fs)),
            extra={'pages': sorted({f['url'] for f in fs})[:50]}))
    return out


def worklist(chk):
    return common.worklist(chk, PLAIN)


def check_one(d, f, ctx):
    return ['the fix is decided by the code: send {"finding": ..., "accept": true, "why": "..."} or skip it'], []


def _links_text(m):
    return 'Link as translations: ' + ', '.join(f'{common.lname(l)} {languages.path_of(u)}' for l, u in m.items())


def build_items(d, f, ctx):
    caps, why = ctx.caps, d.get('why', '')
    if f['code'] == 'hreflang_canonical_other_lang':
        pid = f.get('post_id')
        connected = caps and caps.get('connected')
        if connected and not pid:
            pid = (capabilities.resolve_urls(caps, [f['url']]).get(f['url']) or {}).get('post_id')
        old = f.get('old', '')
        if connected and pid and capabilities.supported(caps, 'read_seo_meta'):
            row = common._seo_rows(caps, [pid]).get(int(pid))
            if row is not None:
                old = common._seo_value(row, 'canonical')
        return [common.item(f, 'canonical', old, f['suggested'], why, caps,
                            checks={'post_id': pid} if pid else None)]
    if f['code'] != 'hreflang_not_linked':
        return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, caps)]
    want = f.get('suggested') or {}
    reason = common.supported_kind(caps, 'translations')
    if reason:
        return [common.item(f, 'translations', '', _links_text(want), why, caps)]
    res = capabilities.resolve_urls(caps, list(want.values()))
    ids = {l: (res.get(u) or {}).get('post_id') for l, u in want.items()}
    lost = [languages.path_of(want[l]) for l, v in ids.items() if not v]
    if lost or len(ids) < 2:
        return [common.item(f, 'translations', '', _links_text(want), why, caps, manual=STEPS['unresolved'].format(
            pages=', '.join(lost) or 'the other pages', verb='is' if len(lost) == 1 else 'are'))]
    pid = ids.get(f['lang']) or next(iter(ids.values()))
    new = json.dumps({l: int(v) for l, v in ids.items()}, sort_keys=True)
    try:
        old = common._translations(caps, pid)
    except LookupError:
        old = ''
    if old == new:
        return [common.item(f, 'translations', old, _links_text(want), why, caps, manual=STEPS['already'],
                            checks={'post_id': pid})]
    return [common.item(f, 'translations', old, new, why, caps, checks={'post_id': pid, 'urls': want})]


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def _method(chk, c):
    c['method'] = [
        f"Checked the language links (hreflang) of {len(chk['pages'])} pages on "
        f"{kr.day_text(chk['generated_on'])}, as the crawl read them.",
        'Pages that are the same page in other languages were grouped from the language links and the URL paths.',
        'Linking the language versions of a page is done through the language plugin (Polylang or WPML), with '
        'every language of the page in one change, so no link is lost.',
        'A canonical URL that points to another language is set back to the page itself.',
        'Plugin and theme settings (x-default, the language switcher, the page language) are tasks for the web '
        'team, with the steps.']
    return c['method']


register(Activity(
    name=NAME, label='Language setup (hreflang)', operations=('link_translations', 'write_seo_meta'),
    needs_keywords=False, check=check, worklist=worklist, validate=validate, to_items=to_items, rules=RULES,
    fields=('translations', 'canonical'), plain=PLAIN, status_label='Language setup problems', unit='page',
    **common.hooks(), doc={**common.DOC, 'method': _method,
                           'changes_why': 'Each block is one page, with every language side by side. Problems of '
                                          'several language versions are listed once, on the main-language page.'}))
