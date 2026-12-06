"""Activity: headings, the H1 to H6 structure of each page.

check, from the public page (fetched once a day, in parallel):
- no H1, or more than one H1 (often card titles marked as H1);
- an H1 used on other pages in the same language too;
- an H1 without the page's main keyword (when the keyword map gives the page keywords);
- headings in another language than the page;
- skipped levels (H2 then H4) and headings used for styling (very long, no words, or the same heading on most
  pages of a language, such as a "Best rates guaranteed" banner).

draft: {"finding", "h1": "...", "h2": [{"old": "<an H2 on the page>", "new": "..."}] (at most 4), "why"}: a new H1
built on the main keyword in the page's language, and better H2s where they help. Structure findings (several H1,
no H1, skipped levels, styling) are web-team tasks: accept them, with an "h1" to put in the document when the page
has none or several.
apply: replace-text on the post (one heading's text becomes the new text); a heading level or a new heading is a
task for the web team (Elementor: the heading widget's HTML Tag).
"""
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from ... import facts
from ... import keyword_research as kr
from .. import capabilities
from . import Activity, common, register
from .titles import claims, stuffing, wrong_language

NAME = 'headings'
H1_MIN, H1_MAX = 3, 70
MAX_H2 = 4
PLAIN = {
    'h_missing_h1': 'The page has no main heading (H1)',
    'h_multiple_h1': 'The page has more than one main heading (H1)',
    'h_h1_duplicate': 'The same main heading is used on other pages',
    'h_h1_keyword': 'The main heading does not say what guests search for',
    'h_wrong_lang': 'Headings in another language',
    'h_skipped': 'Heading levels are skipped',
    'h_styling': 'Headings used for styling, not structure'}
PAGED = re.compile(r'/page/\d+/?$')
REWRITE = ('h_h1_duplicate', 'h_h1_keyword', 'h_wrong_lang')
RULES = ('Write in the page\'s language, natively, from the page\'s keywords ("keywords", the first is the main '
         'one) and its current headings ("headings"). For a rewrite finding send {"finding": <id>, "h1": "...", '
         '"h2": [{"old": "<an H2 on the page, word for word>", "new": "..."}], "why": "..."}: an H1 of 3 to 70 '
         'characters that says what the page is, with the main keyword used naturally, different from the other '
         'pages\' H1s; at most 4 H2s, only where they help. No prices, "best" or dates without a source. For a '
         'structure finding (no H1, several H1s, skipped levels, styling) send {"finding": <id>, "accept": true, '
         '"why": "..."}, with an "h1" when the page has no H1 or several. Leave one with {"finding": <id>, '
         '"skip": true, "reason": "..."}.')
STEPS = {
    'missing': ('add one H1 at the top of the page{h1}. In Elementor, set the page title widget\'s HTML Tag to H1'),
    'multiple': ('keep one H1{h1} and change the others ({others}) to H2 or H3. In Elementor: the heading widget > '
                 'HTML Tag'),
    'skipped': 'change {pairs} so the levels go one step at a time (Elementor: the heading widget > HTML Tag)',
    'styling': ('these are styled text, not headings: {items}. Change their HTML Tag to div or p (Elementor: the '
                'heading widget > HTML Tag) and keep the style'),
    'repeated': 'the H1 text "{old}" appears {n} times on the page, so it cannot be changed alone: change it by hand',
    'template': ('{items}: these headings are in the theme\'s header or footer, on every page. Make them '
                 'styled text, not headings (Elementor: Templates > Theme Builder > the header or footer > the '
                 'heading widget > HTML Tag: div or p)'),
    'theme': 'the theme prints this H1 (it is not in the page content): change the page title or the theme template'}


def _headings(domain, pages):
    from .. import verify

    def one(p):
        return p['url'], common.parse(common.page_html(domain, p['url'], verify.fetch))
    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, pages))


def _words(s):
    return {w for w in kr.norm(s).split() if len(w) > 2}


def check(ctx):
    common.share_types(ctx.pages, common.lang_of(ctx.reg))
    parsed = _headings(ctx.domain, ctx.pages)
    recs, _ = common.crawl(ctx.domain)
    found = []
    n_lang, h_count = Counter(), defaultdict(Counter)
    all_hs = {}
    for p in ctx.pages:
        pp = parsed.get(p['url'])
        if pp and pp['text']:
            hs = [(lvl, t) for lvl, t, _ in pp['headings'] if t]
        else:
            h1 = (recs.get(p['url']) or {}).get('h1')
            hs = [(1, h1)] if h1 else []
        all_hs[p['url']] = hs
        n_lang[p['lang']] += 1
        for x in set(hs):
            h_count[p['lang']][x] += 1
    # headings of the theme's header and footer: on most pages of a language, listed once per language
    template = {lg: {x for x, n in c.items() if n >= max(3, int(n_lang[lg] * 0.6))} for lg, c in h_count.items()}
    h1s_by_lang = defaultdict(Counter)
    for p in ctx.pages:
        if PAGED.search(p['url']):
            continue
        own = {t for lvl, t in all_hs[p['url']] if lvl == 1 and (lvl, t) not in template[p['lang']]}
        if len(own) == 1:              # card titles marked H1 on a list page are not that page's H1
            h1s_by_lang[p['lang']][kr.norm(own.pop())] += 1
    homes = {}
    for p in ctx.pages:
        if p['page_type'] == 'home':
            homes.setdefault(p['lang'], p)
        elif p['lang'] not in homes:
            homes[p['lang']] = p
    for lg, tpl in template.items():
        if tpl and lg in homes:
            items = ', '.join(f'H{lvl} "{t[:50]}"' for lvl, t in sorted(tpl)[:6])
            found.append(common.finding('h_styling', homes[lg], f'on every page: {items}', key_parts=('template',),
                                        manual=STEPS['template'].format(items=items)))
    for p in ctx.pages:
        hs = [x for x in all_hs[p['url']] if x not in template[p['lang']]]
        h1 = [t for lvl, t in hs if lvl == 1]
        brands = p.get('brand_names') or []
        extra = {'headings': [list(x) for x in hs][:20], 'h1_now': h1[0] if len(h1) == 1 else '',
                 'title': p.get('shown_title') or ''}
        if not h1:
            found.append(common.finding('h_missing_h1', p, 'no H1 on the page', extra=extra))
        elif len(h1) > 1:
            found.append(common.finding('h_multiple_h1', p, f'{len(h1)} H1s: ' + ', '.join(f'"{t}"' for t in h1[:5]),
                                        extra=extra))
        elif not PAGED.search(p['url']):
            kws = [k['keyword'] for k in p.get('keywords') or []]
            if h1s_by_lang[p['lang']][kr.norm(h1[0])] > 1:
                found.append(common.finding('h_h1_duplicate', p, f'"{h1[0]}" is the H1 of '
                                            f'{h1s_by_lang[p["lang"]][kr.norm(h1[0])]} pages', fix='text', extra=extra))
            elif kws and p.get('keyword_source') == 'keyword-map' and \
                    not (_words(kws[0]) - _words(' '.join(brands))) & _words(h1[0]):
                found.append(common.finding('h_h1_keyword', p, f'"{h1[0]}" has none of "{kws[0]}"', fix='text',
                                            extra=extra))
        wrong = [t for lvl, t in hs if lvl <= 2 and len(t.split()) >= 2 and wrong_language(t, p['lang'], brands)]
        if wrong:
            found.append(common.finding('h_wrong_lang', p, ', '.join(f'"{t}"' for t in wrong[:4]), fix='text',
                                        extra={**extra, 'wrong': wrong[:6]}))
        pairs, prev = [], 0
        for lvl, t in hs:
            if prev and lvl > prev + 1:
                pairs.append(f'H{prev} then H{lvl} "{t[:40]}"')
            prev = lvl
        if pairs:
            found.append(common.finding('h_skipped', p, '; '.join(pairs[:3]),
                                        manual=STEPS['skipped'].format(pairs='; '.join(pairs[:3]))))
        styled = sorted({t for lvl, t in hs if lvl > 1 and (len(t) > 120 or not re.search(r'[^\W\d_]', t))})
        if styled:
            found.append(common.finding('h_styling', p, ', '.join(f'"{t[:50]}"' for t in styled[:4]),
                                        manual=STEPS['styling'].format(items=', '.join(f'"{t[:50]}"'
                                                                                       for t in styled[:4]))))
    for f in found:
        if f['code'] in ('h_missing_h1', 'h_multiple_h1'):
            f['manual'] = 'structure'
        f['others'] = sorted(k for k, n in h1s_by_lang[f['lang']].items() if n)
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': []}


def _ctx(f, p):
    return {'headings': f.get('headings') or [], 'h1_now': f.get('h1_now', ''), 'title': f.get('title', ''),
            'keywords': [k.get('keyword') if isinstance(k, dict) else k for k in p.get('keywords') or []][:5]}


def worklist(chk):
    return common.worklist(chk, PLAIN, _ctx)


# ---------------------------------------------------------------- drafts

def _check_h1(h1, f, ctx, page):
    errs, warns = [], []
    h1 = str(h1 or '').strip()
    if not H1_MIN <= len(h1) <= H1_MAX:
        errs.append(f'H1 of {H1_MIN} to {H1_MAX} characters ({len(h1)})')
    brands = (page or {}).get('brand_names') or []
    why = wrong_language(h1, f['lang'], brands)
    if why:
        errs.append('H1: ' + why)
    errs += common.lint(h1, 'H1')
    errs += [f'H1: {x}' for x in claims(h1, ctx.corpus, ctx.confirmed(page or {}))]
    st = stuffing(kr.norm(h1), brands)
    if st:
        errs.append(f'H1 repeats "{st[0]}"')
    if kr.norm(h1) in set(f.get('others') or []) and kr.norm(h1) != kr.norm(f.get('h1_now', '')):
        errs.append('another page in this language already has this H1')
    kws = [k['keyword'] for k in (page or {}).get('keywords') or []]
    if kws and not (_words(kws[0]) - _words(' '.join(brands))) & _words(h1):
        warns.append(f'the H1 has none of the main keyword "{kws[0]}"')
    return errs, warns


def check_one(d, f, ctx):
    page = next((p for p in ctx.pages if p['url'] == f['url']), None)
    errs, warns = [], []
    if f['code'] in ('h_skipped', 'h_styling'):
        if d.get('accept'):
            return [], []
        return ['a task for the web team: send {"finding": ..., "accept": true, "why": "..."}'], []
    if f['code'] in ('h_missing_h1', 'h_multiple_h1'):
        if not d.get('h1'):
            return ['send {"finding": ..., "accept": true, "h1": "...", "why": "..."}'], []
        return _check_h1(d['h1'], f, ctx, page)
    if d.get('h1'):
        e, w = _check_h1(d['h1'], f, ctx, page)
        errs += e
        warns += w
    h2 = d.get('h2') or []
    if len(h2) > MAX_H2:
        errs.append(f'at most {MAX_H2} H2s')
    now = {t for lvl, t in f.get('headings') or [] if lvl == 2}
    for x in h2:
        old, new = str(x.get('old') or ''), str(x.get('new') or '').strip()
        if old not in now:
            errs.append(f'"{old[:40]}" is not an H2 on the page')
        why = wrong_language(new, f['lang'], (page or {}).get('brand_names') or [])
        if why:
            errs.append(f'H2 "{new[:30]}": {why}')
        errs += common.lint(new, 'H2')
        errs += [f'H2: {c}' for c in claims(new, ctx.corpus, ctx.confirmed(page or {}))]
        if not 2 <= len(new) <= 90:
            errs.append(f'H2 "{new[:30]}": 2 to 90 characters')
    if not d.get('h1') and not h2:
        errs.append('send an "h1", "h2" changes, or skip the finding')
    if f['code'] == 'h_wrong_lang':
        fixed = {x.get('old') for x in h2} | ({f.get('h1_now')} if d.get('h1') else set())
        left = [t for t in f.get('wrong') or [] if t not in fixed]
        if left:
            warns.append('still in another language: ' + ', '.join(f'"{t[:30]}"' for t in left[:3]))
    return errs, warns


# ---------------------------------------------------------------- items

def _text_item(f, old, new, why, ctx, level):
    from .. import verify
    caps = ctx.caps
    text = common.parse(common.page_html(ctx.domain, f['url'], verify.fetch))['text']
    pid = f.get('post_id')
    if not pid and caps and caps.get('connected'):
        pid = (capabilities.resolve_urls(caps, [f['url']]).get(f['url']) or {}).get('post_id')
    manual = ''
    n = text.count(old) if text else 1
    if n > 1:
        manual = STEPS['repeated'].format(old=old[:40], n=n)
    elif pid and caps and capabilities.supported(caps, 'find_text') and level == 1:
        try:
            if not common._find(caps, old, pid):
                manual = STEPS['theme']
        except LookupError:
            pass
    return common.item(f, 'text', old, new, why, caps, manual=manual,
                       checks={'heading': level, 'post_id': pid})


def build_items(d, f, ctx):
    why = d.get('why', '')
    if f['code'] in ('h_missing_h1', 'h_multiple_h1'):
        h1 = f' "{d["h1"]}"' if d.get('h1') else ''
        others = ', '.join(f'"{t}"' for lvl, t in f.get('headings') or [] if lvl == 1)
        todo = STEPS['missing' if f['code'] == 'h_missing_h1' else 'multiple'].format(h1=h1, others=others)
        return [common.item(f, 'manual', '', todo, why, ctx.caps)]
    if f['code'] in ('h_skipped', 'h_styling'):
        return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, ctx.caps)]
    out = []
    if d.get('h1') and f.get('h1_now'):
        out.append(_text_item(f, f['h1_now'], d['h1'].strip(), why, ctx, 1))
    for x in d.get('h2') or []:
        out.append(_text_item(f, x['old'], x['new'].strip(), why, ctx, 2))
    return out


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def public_value(page, it):
    """The heading the public page shows at that level: the new text, the old one, or None."""
    if not page:
        return None
    lvl = (it.get('checks') or {}).get('heading')
    if not lvl:
        return common.public_value(page, it)
    hs = {t for l, t, _ in common.parse(page)['headings'] if l == lvl}
    return it['new'] if it['new'] in hs else it['old'] if it['old'] in hs else None


def _method(chk, c):
    c['method'] = [
        f"Read the headings of {len(chk['pages'])} public pages on {kr.day_text(chk['generated_on'])}.",
        'Each page should have one H1 that says what the page is, with its main keyword in that language, and '
        'headings that go one level at a time.',
        'A heading\'s text is changed in the page content and nothing else; heading levels and new headings are '
        'tasks for the web team.',
        'Headings that appear on most pages (banners) or are not real headings are listed as styling.']
    return c['method']


register(Activity(
    name=NAME, label='Headings', operations=('write_content',), needs_keywords=True, check=check,
    worklist=worklist, validate=validate, to_items=to_items, rules=RULES, fields=('text',), plain=PLAIN,
    status_label='Heading problems', unit='heading', **{**common.hooks(), 'public_value': public_value},
    doc={**common.DOC, 'method': _method}))
