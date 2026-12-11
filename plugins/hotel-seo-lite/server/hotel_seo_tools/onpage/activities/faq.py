"""Activity: faq, questions guests ask, answered on the site.

check:
- faq_missing: a hotel has no FAQ in a language (no FAQ page and no page with 3 or more questions, as headings or in an accordion);
  the details say when other languages have one;
- faq_stale: an FAQ answer with a price, a year or a date (prices and dates go out of date);
- faq_unanswered: question keywords (keyword map type "question") whose words are nowhere on the site;
- faq_topics_missing: an FAQ that leaves out the usual hotel topics (check-in / check-out, cancellation, breakfast,
  airport transfer, extra beds and children, parking, pets): the questions to add are drafted;
- faq_schema_differs: FAQPage structured data with questions not on the page, in another language, or a different
  number of them (fixed where the data is printed, then `schema`).
The FAQ is read from the page's main part (never the header or footer): <details>, JetKit / Elementor / other accordion
widgets, and question headings. check.json keeps the questions found per page (faq_found).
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
    'faq_unanswered': 'Questions guests search for are not answered',
    'faq_topics_missing': 'The FAQ leaves out questions guests usually ask',
    'faq_schema_differs': 'The FAQ structured data does not match the questions on the page'}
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


# Accordion widgets: (question element, answer element) class patterns. JetKit (jkit-accordion), Elementor
# accordion / toggle / nested accordion, Essential Addons, Gutenberg / generic "faq" blocks.
_ACC_Q = re.compile(r'<(?P<t>span|div|h[1-6]|button|a|p)[^>]*class="[^"]*(?:\btitle\b|tab-title|accordion-title|'
                    r'toggle-title|faq-question|accordion-header|e-n-accordion-item-title-text|eael-accordion-header|'
                    r'schema-faq-question)[^"]*"[^>]*>(?P<q>.*?)</(?P=t)>', re.S | re.I)
_ACC_A = re.compile(r'<div[^>]*class="[^"]*(?:card-body|tab-content|accordion-content|toggle-content|faq-answer|'
                    r'panel-body|accordion-body|e-n-accordion-item-content|eael-accordion-content|'
                    r'schema-faq-answer)[^"]*"[^>]*>(?P<a>.*?)</div>', re.S | re.I)
_ACC_WRAP = re.compile(r'class="[^"]*(?:jkit-accordion|elementor-accordion|elementor-toggle|e-n-accordion|'
                       r'eael-adv-accordion|schema-faq|wp-block-yoast-faq|rank-math-faq)', re.I)


def main_part(page):
    """The page without the site header and footer (Elementor theme-builder templates, <header>, <footer>), so a
    footer accordion ("Quick Links / Rooms / Contact") is never read as the FAQ."""
    s = page or ''
    m = re.search(r'<[^>]+data-elementor-type="footer"', s)
    if m:
        s = s[:m.start()]
    m = re.search(r'<[^>]+data-elementor-type="(?:wp-page|wp-post|single-page|single-post|single|page)"', s)
    if m:
        s = s[m.start():]
    s = re.sub(r'<footer\b.*?</footer>', ' ', s, flags=re.S | re.I)
    s = re.sub(r'<header\b.*?</header>', ' ', s, flags=re.S | re.I)
    return s


def _accordion(s):
    """[(question, answer)] from accordion widgets: each question element with the next answer element after it."""
    if not _ACC_WRAP.search(s):
        return []
    qs = [(m.start(), _plain(m.group('q'))) for m in _ACC_Q.finditer(s)]
    ans = [(m.start(), m.group('a')) for m in _ACC_A.finditer(s)]
    out = []
    for i, (pos, q) in enumerate(qs):
        nxt = qs[i + 1][0] if i + 1 < len(qs) else len(s)
        a = next((x for p, x in ans if pos < p < nxt), None)
        if q and a is not None:
            out.append((q, _plain(a)[:600]))
    # an accordion is an FAQ when most of its items are questions
    if out and sum(q.endswith(QMARK) for q, _ in out) * 2 >= len(out):
        return out
    return []


def _qa(page):
    """[(question, answer)] in the page's main part: accordion widgets (<details><summary>, JetKit, Elementor and
    other FAQ / accordion widgets) and headings that end in a question mark, each with the text up to the next
    heading."""
    s = main_part(page)
    out = []
    for m in re.finditer(r'<details[^>]*>\s*<summary[^>]*>(.*?)</summary>(.*?)</details>', s, re.S | re.I):
        q, a = _plain(m.group(1)), _plain(m.group(2))
        if q.endswith(QMARK):
            out.append((q, a[:600]))
    seen = {q for q, _ in out}
    out += [(q, a) for q, a in _accordion(s) if q not in seen]
    seen = {q for q, _ in out}
    pp = common.parse(s)
    qs = [t for _, t, _ in pp['headings'] if t and t.strip().endswith(QMARK) and t not in seen]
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


def _faq_schema(page):
    """The questions of the page's FAQPage structured data (any language)."""
    qs = []
    for n in common.parse(page or '')['json_ld']:
        for _, node in common.nodes([n]):
            if 'FAQPage' in (node.get('@type') if isinstance(node.get('@type'), list) else [node.get('@type')]):
                for q in node.get('mainEntity') or []:
                    if isinstance(q, dict) and q.get('name'):
                        qs.append(_plain(str(q['name'])))
    return qs


# The usual hotel FAQ topics, with words that show the FAQ covers them, per language (any one word is enough).
TOPIC_WORDS = {
    'check-in and check-out': {'en': ('check-in', 'check in', 'check-out', 'checkout'), 'ar': ('تسجيل',),
                               'ru': ('заезд', 'выезд'), 'de': ('check-in', 'anreise', 'abreise'),
                               'fr': ('arrivée', 'départ', 'check-in'), 'es': ('entrada', 'salida', 'check-in'),
                               'zh': ('入住', '退房')},
    'cancellation': {'en': ('cancel',), 'ar': ('إلغاء',), 'ru': ('отмен',), 'de': ('storn',), 'fr': ('annul',),
                     'es': ('cancel',), 'zh': ('取消',)},
    'breakfast': {'en': ('breakfast',), 'ar': ('إفطار', 'فطور'), 'ru': ('завтрак',), 'de': ('frühstück',),
                  'fr': ('petit-déjeuner', 'petit déjeuner'), 'es': ('desayuno',), 'zh': ('早餐',)},
    'airport transfer': {'en': ('transfer', 'airport', 'shuttle'), 'ar': ('مطار', 'نقل'), 'ru': ('трансфер',
                         'аэропорт'), 'de': ('transfer', 'flughafen'), 'fr': ('transfert', 'aéroport'),
                         'es': ('traslado', 'aeropuerto'), 'zh': ('接送', '机场')},
    'extra beds and children': {'en': ('extra bed', 'child', 'kids', 'baby', 'cot'), 'ar': ('سرير إضافي', 'أطفال'),
                                'ru': ('дополнительн', 'дет'), 'de': ('zustellbett', 'kinder'),
                                'fr': ('lit supplémentaire', 'enfant'), 'es': ('cama supletoria', 'niño'),
                                'zh': ('加床', '儿童')},
    'parking': {'en': ('parking',), 'ar': ('موقف', 'مواقف'), 'ru': ('парков',), 'de': ('park',),
                'fr': ('parking', 'stationnement'), 'es': ('aparcamiento', 'parking', 'estacionamiento'),
                'zh': ('停车',)},
    'pets': {'en': ('pet', 'dog'), 'ar': ('حيوان',), 'ru': ('животн',), 'de': ('haustier', 'hund'),
             'fr': ('animaux', 'animal'), 'es': ('mascota',), 'zh': ('宠物',)},
}


def missing_topics(qa, lang):
    text = ' '.join(f'{q} {a}' for q, a in qa).casefold()
    return [t for t, words in TOPIC_WORDS.items() if lang in words and not any(w in text for w in words[lang])]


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
    faq_found = {}
    for p in faq_pages:
        qa = _qa(html.get(p['url']))
        faq_found[p['url']] = [{'q': q, 'a': a} for q, a in qa]
        gaps = missing_topics(qa, p['lang']) if len(qa) >= 3 else []
        if gaps:
            found.append(common.finding('faq_topics_missing', p, ', '.join(gaps), fix='draft',
                                        key_parts=(p['url'],), extra={'missing_topics': gaps,
                                                                      'faq_now': [q for q, _ in qa]}))
        sq = _faq_schema(html.get(p['url']))
        if sq:
            shown = {kr.norm(q) for q, _ in qa}
            not_shown = [q for q in sq if kr.norm(q) not in shown]
            other_lang = [q for q in sq if wrong_language(q, p['lang'], p.get('brand_names') or [])]
            if not_shown or other_lang or len(sq) != len(qa):
                bits = []
                if other_lang:
                    bits.append(f'{len(other_lang)} of its questions are in another language')
                if not_shown:
                    bits.append(f'{len(not_shown)} are not on the page (e.g. "{not_shown[0][:60]}")')
                if len(sq) != len(qa):
                    bits.append(f'it lists {len(sq)} questions, the page shows {len(qa)}')
                found.append(common.finding(
                    'faq_schema_differs', p, '; '.join(bits), fix='manual', key_parts=(p['url'],),
                    manual='make the FAQPage data list exactly the questions shown on the page, in this language '
                           '(run `schema` after fixing the FAQ, or set it where the SEO plugin or the widget prints it)',
                    extra={'schema_questions': sq}))
        for q, a in qa:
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
    pages = common.to_pages(ctx.pages, found, PLAIN)
    for pg in pages:            # what the check read as the FAQ, so a wrong widget shows in check.json
        if pg['url'] in faq_found:
            pg['faq_found'] = faq_found[pg['url']]
    return {'pages': pages, 'missing_translations': []}


def _ctx(f, p):
    out = {'write_in': common.lname(f['lang']), 'hotel_facts': (p.get('facts') or [])[:40]}
    if f['code'] == 'faq_stale':
        return {**out, 'question': f.get('question'), 'answer': f.get('answer')}
    if f['code'] == 'faq_topics_missing':
        return {**out, 'hotel': f.get('to_hotel'), 'missing_topics': f.get('missing_topics') or [],
                'faq_now': f.get('faq_now') or [],
                'facts_on_site': 'search the site text for each fact (onpage_check corpus)'}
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
    lo = 1 if f['code'] in ('faq_unanswered', 'faq_topics_missing') else MIN_Q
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
    if f['code'] == 'faq_topics_missing':
        asked = ' '.join(f"{x.get('q', '')} {x.get('a', '')}" for x in qa)
        left = missing_topics([(asked, '')], f['lang'])
        left = [x for x in left if x in (f.get('missing_topics') or [])]
        if left:
            warns.append('still not covered: ' + ', '.join(left))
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
