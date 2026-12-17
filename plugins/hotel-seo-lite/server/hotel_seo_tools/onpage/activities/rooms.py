"""Activity: rooms, the room pages.

check, from the public room pages (page type "room"; list pages such as /room/ and /room/page/2/ are left out):
- room_text: the page's own text (the header and footer every room page shares are taken off) is thin (under 150
  words), copied from another room page (here or at a sister hotel), or misses basics: size, beds, guests, view;
- room_no_booking: no booking button or link;
- room_photos: fewer than 3 photos;
- room_missing_lang: the room has no page in a language the other rooms have.

draft: a brief per room and language comes with the worklist (the room's facts found on the site and in the hotel
facts, its keywords, the other rooms' names); Claude writes {"finding", "h1", "intro", "facts": [...], "special",
"booking_line", "why"} (and "lang" for a missing language). Every fact must be on the site or in the hotel facts,
else marked [CONFIRM]: an item with [CONFIRM] is never applied until the fact is confirmed (add_facts / the facts
sheet) and proposed again.
apply: a new draft post (never published): Claude in Chrome puts the text into the room page; publishing is a separate
approval. Booking buttons and photos are tasks.
"""
import html as _html
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from ... import keyword_research as kr
from ... import languages
from .. import capabilities
from . import Activity, common, register
from .titles import claims, wrong_language

NAME = 'rooms'
THIN = 150
MIN_PHOTOS = 3
SAME = 0.5                      # share of a page's sentences found word for word on another room page
NO_SPACES = {'zh', 'ja', 'ko', 'th', 'lo', 'km', 'my'}
PAGED = re.compile(r'/page/\d+/?$')
# basics, by language: a pattern per fact (languages without one are checked through their default-language twin)
SIZE = re.compile(r'\d+\s*(?:m²|m2|sqm|sq\.?\s?m\b|sq\.?\s?ft|ft²|кв\.?\s?м|м²|м2|平方米|平米|م²|متر مربع)', re.I)
BASICS = {
    'beds': {'en': r'\bbeds?\b|king|queen|twin|double', 'de': r'bett', 'fr': r'\blits?\b', 'it': r'\blett[oi]',
             'es': r'\bcamas?\b', 'ru': r'кроват', 'zh': r'床', 'ar': r'سرير|أسرّة|أسرة'},
    'guests': {'en': r'\d+\s*(?:adults?|guests?|people|persons|children|child)',
               'de': r'\d+\s*(?:erwachsen|person|gäst|kind)', 'fr': r'\d+\s*(?:adultes?|personnes?|enfants?)',
               'it': r'\d+\s*(?:adult|persone|ospiti|bambin)', 'es': r'\d+\s*(?:adultos?|personas?|niños?|huéspedes)',
               'ru': r'\d+\s*(?:взросл|гост|человек|реб[её]н|дет)', 'zh': r'\d+\s*(?:位|名)?(?:成人|成年|人|儿童)',
               'ar': r'\d+\s*(?:بالغ|أشخاص|شخص|ضيوف|أطفال|طفل)|(?:بالغ|أشخاص|ضيوف)'},
    'view': {'en': r'\bviews?\b', 'de': r'blick|aussicht', 'fr': r'\bvue', 'it': r'\bvista', 'es': r'\bvistas?\b',
             'ru': r'\bвид\b|видом', 'zh': r'景', 'ar': r'إطلالة|اطلالة|منظر|يطل|تطل|مطل'},
}
BOOK = re.compile(r'\bbook\b|booking|reserv|buchen|réserv|prenot|забронир|бронир|احجز|حجز|预订|预定|rezerw|boek', re.I)
PLAIN = {
    'room_text': 'The room page needs better text',
    'room_no_booking': 'No booking button on the room page',
    'room_photos': 'Too few room photos',
    'room_missing_lang': 'The room has no page in a language'}
RULES = ('For each room write in the page\'s language (or "lang" for a missing language), natively, from the brief in '
         'the worklist ("facts_on_site", "hotel_facts", "keywords", "now"): {"finding": <id>, "h1": "...", '
         '"intro": "2 to 3 sentences", "facts": ["Size: 30 m²", "Beds: king or twin", "Guests: up to 3 adults and '
         '1 child", "View: garden"], "special": "what makes this room different from the other rooms", '
         '"booking_line": "one line that invites the guest to book", "why": "..."}. The H1 leads with the room\'s '
         'main keyword. 120 to 350 words in all, different from the other rooms\' text. Every fact must be in the '
         'brief; anything else gets [CONFIRM] (never written until the hotel confirms it). No prices, "best" or '
         'dates. Booking button and photo findings: {"finding": <id>, "accept": true, "why": "..."}. Leave one with '
         '{"finding": <id>, "skip": true, "reason": "..."}.')
STEPS = {
    'booking': ('add a "Book now" button to the room page that opens the booking engine on this room (the same '
                'button the other room pages use)'),
    'photos': 'add at least {n} photos of this room (the room, the bed, the bathroom, the view), each with alt text',
    'draft': ('a new draft "{title}" holds the text: copy it into the room page (in Elementor, the text widgets), '
              'check it, then publish the page and delete the draft. Publishing is a separate approval'),
}


def _pages_html(domain, pages):
    from .. import verify

    def one(p):
        return p['url'], common.page_html(domain, p['url'], verify.fetch)
    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, pages))


def _own(texts, n=8, min_run=20):
    """{url: the text without the runs of words most pages in the list share (header, menu, footer)}: any n words
    in a row found on 80% of the pages (at least 3), in runs of 20 words or more, are taken off."""
    toks = {u: t.split() for u, t in texts.items()}
    if len(toks) < 3:
        return dict(texts)
    seen = Counter()
    for t in toks.values():
        seen.update({tuple(t[i:i + n]) for i in range(len(t) - n + 1)})
    many = max(3, int(len(toks) * 0.8))
    out = {}
    for u, t in toks.items():
        keep = [True] * len(t)
        for i in range(len(t) - n + 1):
            if seen[tuple(t[i:i + n])] >= many:
                keep[i:i + n] = [False] * n
        i = 0
        while i < len(t):                  # a short shared phrase is text the rooms share, not a menu: keep it
            if keep[i]:
                i += 1
                continue
            j = i
            while j < len(t) and not keep[j]:
                j += 1
            if j - i < min_run:
                keep[i:j] = [True] * (j - i)
            i = j
        out[u] = ' '.join(w for w, k in zip(t, keep) if k)
    return out


def _sentences(text):
    return {s.strip() for s in re.split(r'(?<=[.!?。！？؟])\s+', text) if len(s.split()) >= 8 or
            (len(s) >= 25 and not re.search(r'\s', s.strip()))}


def _n_words(text, lang):
    return len(text) // 2 if lang in NO_SPACES else len(text.split())


def _photos(page):
    srcs = re.findall(r'(?:src|data-src|data-lazy-src|srcset|url\()\s*=?\s*["\']?([^"\'\s>)]+/uploads/[^"\'\s>),]+'
                      r'\.(?:jpe?g|png|webp|avif))', page or '', re.I)
    return {re.sub(r'-\d+x\d+(?=\.\w+$)', '', s) for s in srcs if not re.search(r'logo|icon|favicon', s, re.I)}


def _missing_basics(text, lang):
    if lang not in BASICS['beds']:
        return None
    out = [] if SIZE.search(text) else ['size']
    out += [k for k, by in BASICS.items() if not re.search(by[lang], text, re.I)]
    return out


def _list_facts(name, text):
    """What the room list page says about this room: the figures (guests, size, beds) in the text after its name."""
    name = str(name or '').strip()
    if len(name) < 4 or not text:
        return []
    out = []
    for m in re.finditer(re.escape(name), text, re.I):
        chunk = text[m.end():m.end() + 260]
        for s in re.split(r'(?<=[.!?。！？؟])\s+|\s{2,}|\n', chunk):
            s = s.strip()
            if not re.search(r'\d', s) or re.search(r'@|\+\d{3}|https?://|[23456789CFGHJMPQRVWX]{4}\+', s):
                continue                        # contact lines of the footer, not facts about the room
            if not any(s in o or o in s for o in out):
                out.append(s[:160])
    return out[:6]


def _is_list(url, urls):
    return bool(PAGED.search(url)) or any(o != url and o.startswith(url) for o in urls)


def check(ctx):
    common.share_types(ctx.pages, common.lang_of(ctx.reg))
    rooms = [p for p in ctx.pages if p['page_type'] == 'room']
    urls = {p['url'] for p in rooms}
    rooms = [p for p in rooms if not _is_list(p['url'], urls)]
    pages = _pages_html(ctx.domain, rooms)
    by_lang = defaultdict(dict)
    for p in rooms:
        by_lang[(p['lang'], p['hotel'])][p['url']] = common.parse(pages.get(p['url']) or '')['text']
    own = {}
    for texts in by_lang.values():          # each hotel has its own menu and footer
        own.update(_own(texts))
    body = dict(own)                        # the page without menu and footer: the brief
    sents = {u: _sentences(t) for u, t in own.items()}
    where = defaultdict(set)                       # sentence -> pages
    for u, ss in sents.items():
        for s in ss:
            where[s].add(u)
    # sentences on 3 or more room pages are the template ("We pride ourselves on..."), not a copied description
    tpl = {s for s, us in where.items() if len(us) >= 3}
    for u in own:
        for s in tpl & sents[u]:
            own[u] = own[u].replace(s, ' ')
        sents[u] -= tpl
    # the room list pages (Accommodation, /rooms/): they often state what a room page leaves out ("sleeps 4")
    lists = [p for p in ctx.pages if p['page_type'] == 'rooms' or (p['page_type'] == 'room' and p['url'] not in
                                                                     {r['url'] for r in rooms})]
    list_text = defaultdict(str)
    for lp, h in _pages_html(ctx.domain, lists).items():
        lpage = next(x for x in lists if x['url'] == lp)
        list_text[(lpage['lang'], lpage['hotel'])] += ' \n ' + common.parse(h or '')['text']
    found = []
    default = common.lang_of(ctx.reg)
    for p in rooms:
        u, lg = p['url'], p['lang']
        text = own.get(u, '')
        problems = []
        n = _n_words(text, lg)
        if n < THIN:
            problems.append(f'thin ({n} words of its own)')
        ss = sents.get(u) or set()
        twins = Counter(o for s in ss for o in where[s] if o != u)
        copy_of = [(o, k) for o, k in twins.most_common(3) if ss and k / len(ss) >= SAME]
        if copy_of:
            problems.append('copied: ' + ', '.join(f'{languages.path_of(o)} ({round(100 * k / len(ss))}%)'
                                                    for o, k in copy_of))
        miss = _missing_basics(text, lg)
        if miss:
            problems.append('missing: ' + ', '.join(miss))
        h1 = next((t for lvl, t, _ in common.parse(pages.get(u) or '')['headings'] if lvl == 1), '')
        extra = {'now': body.get(u, '')[:1500], 'words': n, 'copy_of': [o for o, _ in copy_of], 'missing': miss or [],
                 'h1_now': h1, 'list_facts': _list_facts(h1, list_text.get((lg, p['hotel']), ''))}
        if problems:
            found.append(common.finding('room_text', p, '; '.join(problems), fix='draft', extra=extra))
        page = pages.get(u) or ''
        links = common.parse(page)['links']
        if page and not any(BOOK.search(f'{h} {t}') for h, t in links) and \
                not re.search(r'<(?:button|input)[^>]*>[^<]*?(?:' + BOOK.pattern + ')', page, re.I):
            found.append(common.finding('room_no_booking', p, 'no booking button or link', manual=STEPS['booking']))
        ph = _photos(page)
        if page and len(ph) < MIN_PHOTOS:
            found.append(common.finding('room_photos', p, f'{len(ph)} photo(s)',
                                        manual=STEPS['photos'].format(n=MIN_PHOTOS)))
    # a room without a page in a language the other rooms have
    langs = {p['lang'] for p in rooms}
    clusters = defaultdict(dict)
    for p in rooms:
        if p.get('cluster'):
            clusters[p['cluster']][p['lang']] = p
    for cl, members in clusters.items():
        base = members.get(default) or next(iter(members.values()))
        for lg in sorted(langs - set(members)):
            found.append(common.finding('room_missing_lang', base, f'no {common.lname(lg)} page', fix='draft',
                                        key_parts=(lg,), extra={'to_lang': lg, 'now': body.get(base['url'], '')[:1500],
                                                                'h1_now': ''}))
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': []}


def _ctx(f, p):
    fs = [x for x in p.get('facts') or []]
    lang = f.get('to_lang') or f['lang']
    return {'now': f.get('now', ''), 'words': f.get('words'), 'missing': f.get('missing') or [],
            'copy_of': f.get('copy_of') or [], 'write_in': common.lname(lang),
            'facts_on_site': [s for s in re.split(r'(?<=[.!?。！？؟])\s+', f.get('now', ''))
                              if SIZE.search(s) or re.search(r'\d', s)][:12] +
                             [f'(room list page) {s}' for s in f.get('list_facts') or []],
            'hotel_facts': fs[:30],
            'keywords': [k.get('keyword') if isinstance(k, dict) else k for k in p.get('keywords') or []][:5]}


def worklist(chk):
    return common.worklist(chk, PLAIN, _ctx)


# ---------------------------------------------------------------- drafts

def _text(d):
    return ' '.join([str(d.get('h1') or ''), str(d.get('intro') or ''), *map(str, d.get('facts') or []),
                     str(d.get('special') or ''), str(d.get('booking_line') or '')])


def check_one(d, f, ctx):
    page = next((p for p in ctx.pages if p['url'] == f['url']), None) or {}
    if f['code'] in ('room_no_booking', 'room_photos'):
        return ([], []) if d.get('accept') else (['a Chrome task: send {"finding": ..., "accept": true}'], [])
    errs, warns = [], []
    lang = f.get('to_lang') or f['lang']
    if f['code'] == 'room_missing_lang' and d.get('lang') not in (None, lang):
        errs.append(f'this finding is for {common.lname(lang)}')
    for fld in ('h1', 'intro', 'booking_line'):
        if not str(d.get(fld) or '').strip():
            errs.append(f'"{fld}" is missing')
    if not isinstance(d.get('facts'), list) or not d.get('facts'):
        errs.append('"facts": a list such as ["Size: 30 m²", "Beds: king or twin"]')
    h1 = str(d.get('h1') or '')
    if not 3 <= len(h1) <= 70:
        errs.append(f'H1 of 3 to 70 characters ({len(h1)})')
    text = _text(d)
    n = _n_words(text, lang)
    if not (60 if lang in NO_SPACES else 120) <= n <= 350:
        errs.append(f'120 to 350 words in all ({n})')
    brands = page.get('brand_names') or []
    for part in [h1, str(d.get('intro') or ''), str(d.get('special') or '')]:
        why = wrong_language(part, lang, brands)
        if why:
            errs.append(f'"{part[:30]}": {why}')
            break
    errs += common.lint(text, 'text')
    for part in [h1, str(d.get('intro') or ''), *map(str, d.get('facts') or []), str(d.get('special') or ''),
                 str(d.get('booking_line') or '')]:
        errs += claims(part, ctx.corpus, ctx.confirmed(page))
    # not a copy of another room's text
    mine = _sentences(text)
    for o in f.get('copy_of') or []:
        if mine & _sentences(o):
            errs.append('a sentence is copied from another room page')
    kws = [k['keyword'] for k in page.get('keywords') or []]
    if kws and lang == f['lang'] and not set(kr.norm(kws[0]).split()) & set(kr.norm(h1).split()):
        warns.append(f'the H1 has none of the main keyword "{kws[0]}"')
    if '[CONFIRM' in text:
        warns.append('[CONFIRM] facts: this text waits until the hotel confirms them')
    return errs, warns


def _html_of(d):
    e = lambda s: _html.escape(str(s or '').strip(), quote=False)  # noqa: E731
    parts = [f'<h1>{e(d["h1"])}</h1>', f'<p>{e(d["intro"])}</p>',
             '<ul>' + ''.join(f'<li>{e(x)}</li>' for x in d.get('facts') or []) + '</ul>']
    if d.get('special'):
        parts.append(f'<p>{e(d["special"])}</p>')
    parts.append(f'<p>{e(d["booking_line"])}</p>')
    return '\n'.join(parts)


def build_items(d, f, ctx):
    why = d.get('why', '')
    if f['code'] in ('room_no_booking', 'room_photos'):
        return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, ctx.caps)]
    lang = f.get('to_lang') or f['lang']
    caps = ctx.caps
    info = {}
    if caps and caps.get('connected'):
        info = capabilities.resolve_urls(caps, [f['url']]).get(f['url']) or {}
    pid = f.get('post_id') or info.get('post_id')
    title = f'{d["h1"].strip()} (new text, {lang})'
    checks = {'title': title, 'post_type': info.get('post_type') or 'page', 'post_id': None}
    if f['code'] == 'room_missing_lang' and pid:
        checks['translation_of'] = pid
    content = _html_of(d)
    it = common.item({**f, 'lang': lang}, 'draft', '', content, why, caps, checks=checks,
                     confirm='[CONFIRM' in content)
    it['post_id'] = None
    if not it['manual']:
        it['manual_reason'] = ''
    it['checks']['todo'] = STEPS['draft'].format(title=title)
    return [it]


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def _method(chk, c):
    c['method'] = [
        f"Read every room page on {kr.day_text(chk['generated_on'])}, without the header and footer all room pages "
        'share.',
        f'A room page needs at least {THIN} words of its own, its own text (not the same sentences as another room), '
        f'the basics (size, beds, guests, view), a booking button and at least {MIN_PHOTOS} photos.',
        'New text is written from facts on the site and in the hotel facts only; anything else is marked [CONFIRM] '
        'and waits for the hotel.',
        'New text is saved as a draft for a Chrome task, never published directly.']
    return c['method']


register(Activity(
    name=NAME, label='Rooms', operations=('create_post',), needs_keywords=True, check=check, worklist=worklist,
    validate=validate, to_items=to_items, rules=RULES, fields=('draft',), plain=PLAIN,
    status_label='Room page problems', unit='room page', **common.hooks(), doc={**common.DOC, 'method': _method}))
