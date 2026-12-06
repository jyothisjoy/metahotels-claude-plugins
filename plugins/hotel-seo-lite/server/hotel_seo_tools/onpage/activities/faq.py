"""Activity: faq, questions guests ask, answered on the site.

check:
- faq_missing: a hotel has no FAQ in a language (no FAQ page and no page with 3 or more questions, as headings or in an accordion);
  the details say when other languages have one;
- faq_stale: an FAQ answer with a price, a year or a date (prices and dates go out of date);
- faq_unanswered: question keywords (keyword map type "question") whose words are nowhere on the site.
FAQs shown without FAQPage structured data are the `schema` activity's (schema_faq_missing).

draft: 8 to 15 questions for a missing FAQ, or the unanswered questions, from the brief: question keywords, review
topics, the hotel facts and the usual hotel topics (check-in and check-out, breakfast, parking, airport transfer,
pets, children). {"finding", "faq": [{"q": "...", "a": "..."}], "why"}. Answers from facts only, else [CONFIRM]
(never written until confirmed). For a stale answer: {"finding", "old": "<the sentence, word for word>",
"new": "...", "why"}.
apply: a new draft FAQ page (never published); a stale sentence through replace-text. Once the FAQ is live, the
`schema` activity adds its FAQPage data.
"""
import html as _html
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from ... import group
from ... import keyword_research as kr
from ... import paths
from .. import capabilities
from . import Activity, common, register
from .internal_links import _hotel_home
from .titles import DATE, claims, wrong_language
from ...copylint import PRICE

NAME = 'faq'
MIN_Q, MAX_Q = 8, 15
TOPICS = ('check-in and check-out times', 'breakfast and meals', 'parking', 'airport transfer', 'pets',
          'children and family', 'Wi-Fi', 'pools and beach', 'cancellation and payment')
QMARK = ('?', '؟', '？')
PLAIN = {
    'faq_missing': 'No FAQ in this language',
    'faq_stale': 'An FAQ answer goes out of date',
    'faq_unanswered': 'Questions guests search for are not answered'}
RULES = ('Write in the language of the finding ("write_in"), natively. For faq_missing send {"finding": <id>, '
         '"faq": [{"q": "...", "a": "..."}], "why": "..."} with 8 to 15 questions guests really ask: the question '
         'keywords first, then the review topics and the usual hotel topics in the brief. For faq_unanswered, one '
         'question and answer per keyword. Answers of 1 to 3 sentences, from "facts_on_site" and "hotel_facts" only; '
         'anything else gets [CONFIRM] (never written until the hotel confirms it). No prices, "best" or dates. '
         'For faq_stale send {"finding": <id>, "old": "<the sentence, word for word>", "new": "...", "why": "..."}: '
         'the same answer without the price or date. Leave one with {"finding": <id>, "skip": true, "reason": "..."}.')
STEPS = {
    'draft': ('a new draft "{title}" holds the questions and answers: put them on the hotel\'s FAQ page (or create '
              'one, linked from the menu or footer), check them, publish, then run `schema` to add the FAQPage data'),
}


def _pages_html(domain, pages):
    from .. import verify

    def one(p):
        return p['url'], common.page_html(domain, p['url'], verify.fetch)
    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, pages))


def _plain(fragment):
    return re.sub(r'\s+', ' ', _html.unescape(re.sub(r'<[^>]+>', ' ', fragment))).strip()


def _qa(page):
    """[(question, answer)]: accordion items (<details><summary>, Elementor's FAQ widgets) and headings that end in
    a question mark, each with the text up to the next heading."""
    out = []
    for m in re.finditer(r'<details[^>]*>\s*<summary[^>]*>(.*?)</summary>(.*?)</details>', page or '', re.S | re.I):
        q, a = _plain(m.group(1)), _plain(m.group(2))
        if q.endswith(QMARK):
            out.append((q, a[:600]))
    pp = common.parse(page or '')
    qs = [t for _, t, _ in pp['headings'] if t and t.strip().endswith(QMARK)]
    text = pp['text']
    for i, q in enumerate(qs):
        a0 = text.find(q)
        if a0 < 0:
            continue
        a0 += len(q)
        nxt = [text.find(x, a0) for x in qs[i + 1:]]
        a1 = min([x for x in nxt if x > 0] or [a0 + 600])
        out.append((q, text[a0:a1].strip()[:600]))
    return out


def _w(text):
    return set(re.findall(r'\w+', str(text).casefold()))


def _review_topics(domain, reg, slug):
    try:
        hdir = group.hotel_dir(domain, slug, reg)
    except Exception:  # noqa: BLE001 - no hotel folder
        return []
    runs = sorted((hdir / 'gbp' / 'reviews').glob('*/insights-data.json')) if hdir else []
    if not runs:
        return []
    d = json.loads(runs[-1].read_text(encoding='utf-8'))
    tops = sorted((d.get('topics') or {}).values(), key=lambda t: -int(t.get('mentions') or 0))
    return [f"{t.get('label')} ({t.get('mentions')} mentions)" for t in tops[:8]]


def _questions(ctx, slug, lang):
    return [r['keyword'] for r in ctx.map_rows(slug) if r.get('type') == 'question' and r.get('lang') == lang]


def check(ctx):
    common.share_types(ctx.pages, common.lang_of(ctx.reg))
    reg = ctx.reg
    hotels = common.hotels(reg)
    html = _pages_html(ctx.domain, ctx.pages)       # read once a day, shared with headings and rooms

    def asks(p):
        return p['page_type'] == 'faq' or len(_qa(html.get(p['url']))) >= 3
    faq_pages = [p for p in ctx.pages if asks(p)]
    have = defaultdict(set)                        # hotel -> languages with an FAQ
    for p in faq_pages:
        have[p['hotel']].add(p['lang'])
    langs = sorted({p['lang'] for p in ctx.pages})
    default = common.lang_of(reg)
    words = set().union(*(_w(common.parse(h)['text']) for h in html.values())) if html else set()
    found = []
    for slug in hotels:
        for lg in langs:
            ps = [p for p in ctx.pages if p['lang'] == lg and p['hotel'] == slug]
            home = _hotel_home(reg, slug, lg, [p for p in ctx.pages if p['lang'] == lg]) if ps else None
            if home and home['hotel'] != slug and not any(p['url'] == home['url'] for p in ps):
                home = None
            home = home or next(iter(ps), None)
            if not home:
                continue
            extra = {'to_hotel': hotels[slug].get('name', slug), 'review_topics': _review_topics(ctx.domain, reg, slug),
                     'questions_searched': _questions(ctx, slug, lg)}
            if lg not in have[slug]:
                other = sorted(have[slug])
                found.append(common.finding('faq_missing', home, f'{hotels[slug].get("name", slug)} has no FAQ in '
                                            f'{common.lname(lg)}' + (f' (it has one in {", ".join(map(common.lname, other))})'
                                                                     if other else ''),
                                            fix='draft', key_parts=(slug,), extra=extra))
            else:
                missing = [q for q in extra['questions_searched'] if len(_w(q) & words) < 0.7 * len(_w(q))]
                if missing:
                    page = next(p for p in faq_pages if p['hotel'] == slug and p['lang'] == lg)
                    found.append(common.finding('faq_unanswered', page, ', '.join(f'"{q}"' for q in missing[:6]),
                                                fix='draft', key_parts=(slug,), extra={**extra, 'unanswered': missing}))
    year = date.today().year
    for p in faq_pages:
        for q, a in _qa(html.get(p['url'])):
            why = []
            if PRICE.search(a):
                why.append('a price')
            ys = [int(y) for y in re.findall(r'\b(?:19|20)\d{2}\b', a)]
            if ys or DATE.search(a):
                why.append(f'the year {max(ys)}' if ys and max(ys) < year else 'a date')
            if why:
                found.append(common.finding('faq_stale', p, f'"{q[:80]}": {" and ".join(why)}', fix='text',
                                            key_parts=(q,), extra={'question': q, 'answer': a}))
    for f in found:
        f['default_lang'] = default
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': []}


def _ctx(f, p):
    out = {'write_in': common.lname(f['lang']), 'hotel_facts': (p.get('facts') or [])[:40]}
    if f['code'] == 'faq_stale':
        return {**out, 'question': f.get('question'), 'answer': f.get('answer')}
    return {**out, 'hotel': f.get('to_hotel'), 'questions_searched': f.get('questions_searched') or [],
            'unanswered': f.get('unanswered') or [], 'review_topics': f.get('review_topics') or [],
            'usual_topics': list(TOPICS), 'facts_on_site': 'search the site text for each fact (onpage_check corpus)'}


def worklist(chk):
    return common.worklist(chk, PLAIN, _ctx)


# ---------------------------------------------------------------- drafts

def check_one(d, f, ctx):
    page = next((p for p in ctx.pages if p['url'] == f['url']), None) or {}
    errs, warns = [], []
    brands = page.get('brand_names') or []
    if f['code'] == 'faq_stale':
        old, new = str(d.get('old') or ''), str(d.get('new') or '').strip()
        if not old or old not in (f.get('answer') or ''):
            errs.append('"old" must be a sentence of the answer, word for word')
        if not new:
            errs.append('"new" is missing')
        if PRICE.search(new) or DATE.search(new):
            errs.append('the new answer still has a price or a date')
        errs += common.lint(new, 'new')
        errs += claims(new, ctx.corpus, ctx.confirmed(page))
        return errs, warns
    qa = d.get('faq')
    if not isinstance(qa, list) or not qa:
        return ['"faq": [{"q": "...", "a": "..."}]'], []
    lo = 1 if f['code'] == 'faq_unanswered' else MIN_Q
    if not lo <= len(qa) <= MAX_Q:
        errs.append(f'{lo} to {MAX_Q} questions ({len(qa)})')
    seen = set()
    for x in qa:
        q, a = str(x.get('q') or '').strip(), str(x.get('a') or '').strip()
        if not q.endswith(QMARK):
            errs.append(f'"{q[:40]}" is not a question')
        if kr.norm(q) in seen:
            errs.append(f'"{q[:40]}" is asked twice')
        seen.add(kr.norm(q))
        if not a or len(a) > 600:
            errs.append(f'"{q[:30]}": an answer of 1 to 3 sentences')
        for part in (q, a):
            why = wrong_language(part, f['lang'], brands)
            if why:
                errs.append(f'"{part[:30]}": {why}')
                break
            errs += common.lint(part, 'FAQ')
        errs += claims(a, ctx.corpus, ctx.confirmed(page))
    if f['code'] == 'faq_unanswered':
        asked = ' '.join(kr.norm(str(x.get('q') or '')) for x in qa)
        left = [k for k in f.get('unanswered') or [] if not set(kr.norm(k).split()) & set(asked.split())]
        if left:
            warns.append('not answered: ' + ', '.join(f'"{k}"' for k in left[:4]))
    if any('[CONFIRM' in str(x.get('a')) for x in qa):
        warns.append('[CONFIRM] answers: this FAQ waits until the hotel confirms them')
    return errs, warns


def _html_of(qa):
    e = lambda s: _html.escape(str(s or '').strip(), quote=False)  # noqa: E731
    return '\n'.join(f'<h3>{e(x["q"])}</h3>\n<p>{e(x["a"])}</p>' for x in qa)


def build_items(d, f, ctx):
    why = d.get('why', '')
    caps = ctx.caps
    if f['code'] == 'faq_stale':
        pid = f.get('post_id')
        if not pid and caps and caps.get('connected'):
            pid = (capabilities.resolve_urls(caps, [f['url']]).get(f['url']) or {}).get('post_id')
        return [common.item(f, 'text', d['old'], d['new'].strip(), why, caps, checks={'post_id': pid})]
    title = f'FAQ - {f.get("to_hotel") or f["hotel"]} ({f["lang"]}, new)'
    content = _html_of(d['faq'])
    it = common.item(f, 'draft', '', content, why, caps, checks={'title': title, 'post_type': 'page', 'post_id': None},
                     confirm='[CONFIRM' in content)
    it['post_id'] = None
    it['checks']['todo'] = STEPS['draft'].format(title=title)
    return [it]


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def _method(chk, c):
    c['method'] = [
        f"Looked for FAQs on every hotel's pages in every language on {kr.day_text(chk['generated_on'])}: a page of "
        'type FAQ, or a page with 3 or more questions as headings.',
        'Answers with a price, a year or a date are listed: they go out of date.',
        'Question keywords from the keyword map are checked against the site text.',
        'New questions are answered from facts on the site and in the hotel facts only; anything else is marked '
        '[CONFIRM] and waits for the hotel. New FAQs are saved as drafts, never published directly.']
    return c['method']


register(Activity(
    name=NAME, label='FAQ', operations=('create_post', 'write_content'), needs_keywords=False, check=check,
    worklist=worklist, validate=validate, to_items=to_items, rules=RULES, fields=('draft', 'text'), plain=PLAIN,
    status_label='FAQ problems', unit='FAQ', **common.hooks(), doc={**common.DOC, 'method': _method}))
