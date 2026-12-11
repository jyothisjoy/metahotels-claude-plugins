"""Activity: freshness, text that goes out of date.

check, from the public pages (read once a day):
- fresh_ended: an offer or event page whose dates are all in the past ("valid until 31 March 2025");
- fresh_past_month: an offer named after a month that is over this year ("September Flash Sale" in December),
  traced to the popup / template post that shows it;
- fresh_event_past: a blog post about an event or holiday whose date has passed;
- fresh_past_year: a past year in a title or H1, or next to offer and season words in the text ("Summer 2025");
- fresh_price: a price or a discount in the text (they change; the booking engine shows the real one);
- fresh_new_old: a page that calls itself new (title or H1) and was published more than a year ago;
- fresh_season: a seasonal page (keyword map type "seasonal") within 8 weeks of its keyword's peak and not updated
  in the last 6 months.

draft: {"finding", "old": "<text on the page, word for word>", "new": "...", "why"} to update the text; for an
ended offer or event {"finding", "action": "unpublish", "why"} (the page goes back to draft and its address
redirects to the offers page in the same language); {"finding", "accept": true} for a task (prices to check with the
hotel, a seasonal page to refresh).
apply: replace-text, the page status, a redirect: each its own item, approved one by one.
"""
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from ... import group, languages
from ... import keyword_research as kr
from .. import capabilities
from . import Activity, common, register

NAME = 'freshness'
SEASON_WEEKS = 8
STALE_DAYS = 183
OFFER_PATH = re.compile(r'offer|deal|package|promo|special|event(?!s?-?(?:&|and)?-?meeting)|angebot|offert|oferta|'
                        r'предложени|акци|عروض|优惠', re.I)
NOT_OFFER = re.compile(r'meetings?-events?|meetings?-and-events?|events?-and-meetings?', re.I)
SEASONAL = re.compile(r'offer|deal|season|summer|winter|spring|autumn|christmas|easter|new year|eid|ramadan|valid|'
                      r'until|book by|stay by|angebot|sommer|winter|weihnacht|offre|été|hiver|noël|offert|estate|'
                      r'natale|oferta|verano|navidad|предложени|лет|зим|новый год|акци|عرض|صيف|شتاء|رمضان|عيد|优惠|夏|'
                      r'冬|春节', re.I)
NOT_RECENT = re.compile(r'since|founded|established|opened|built|renovated|©|copyright|seit|gegründet|depuis|fondé|'
                        r'dal|fondat|desde|fundad|с \d{4}|основан|منذ|تأسس|自|成立', re.I)
NEW = re.compile(r'\bnew\b|\bneu(?:e[nrs]?)?\b|\bnouve(?:au|lle)\b|\bnuev[oa]\b|\bnuov[oa]\b|нов(?:ый|ая|ое)|جديد|全新|新开',
                 re.I)
MONTHS = {m: i + 1 for i, m in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
                                          'september', 'october', 'november', 'december'))}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
DATE_TEXT = re.compile(r'\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})\.?,?\s+((?:19|20)\d{2})\b|'
                       r'\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+((?:19|20)\d{2})\b|'
                       r'\b(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2})\b|\b((?:19|20)\d{2})-(\d{2})-(\d{2})\b', re.I)
# an amount of money or a discount (not "from 5": ages, counts and times are not prices)
MONEY = re.compile(r'(?:\b(?:AED|USD|EUR|GBP|SAR|QAR|OMR|INR|EGP|RUB|CNY|Dhs?|(?-i:LE))\s?\d[\d,.]*|[$€£₹¥₽]\s?\d[\d,.]*|'
                   r'\d[\d,.]*\s?(?:AED|USD|EUR|GBP|SAR|EGP|RUB|CNY|€|£|₽|dirhams?|euros?|dollars?|рубл\w*|евро|'
                   r'долл\w*|درهم|جنيه|دولار|美元|欧元|元)|\d+\s?%\s*(?:off|discount|rabatt|de réduction|di sconto|'
                   r'de descuento|скидк\w*|خصم|折扣|优惠)|(?:save|spare|économisez|risparmia|ahorre|скидка)\s+\d+\s?%)', re.I)

# month names per language, for "September Flash Sale" when September is over
MONTH_WORDS = {
    1: r'january|januar|janvier|enero|gennaio|январ\w*|يناير|كانون الثاني|一月', 2: r'february|februar|février|febrero|'
    r'febbraio|феврал\w*|فبراير|二月', 3: r'march|märz|mars|marzo|март\w*|مارس|三月', 4: r'april|avril|abril|aprile|'
    r'апрел\w*|أبريل|四月', 5: r'(?-i:May)|(?-i:Mai)|mayo|maggio|ма[йя]|مايو|五月', 6: r'june|juni|juin|junio|giugno|июн\w*|يونيو|六月',
    7: r'july|juli|juillet|julio|luglio|июл\w*|يوليو|七月', 8: r'august|août|agosto|август\w*|أغسطس|八月',
    9: r'september|septembre|septiembre|settembre|сентябр\w*|سبتمبر|九月', 10: r'october|oktober|octobre|octubre|'
    r'ottobre|октябр\w*|أكتوبر|十月', 11: r'november|novembre|noviembre|ноябр\w*|نوفمبر|十一月',
    12: r'december|dezember|décembre|diciembre|dicembre|декабр\w*|ديسمبر|十二月'}
OFFER_WORDS = re.compile(r'sale|offer|deal|promo|discount|flash|special|package|angebot|rabatt|offre|promotion|oferta|'
                         r'descuento|offerta|sconto|скидк|акци|предложени|распродаж|عرض|خصم|تخفيض|优惠|特惠|促销|折扣', re.I)
EVENT_WORDS = re.compile(r'\b(?:eid|national day|new year|christmas|ramadan|diwali|festival|celebrat|event|holiday|'
                         r'al etihad|union day)|عيد|اليوم الوطني|праздник|фестиваль|新年|节', re.I)

PLAIN = {
    'fresh_past_month': 'An offer for a month that is over',
    'fresh_event_past': 'A post about an event that is over',
    'fresh_ended': 'The offer or event is over',
    'fresh_past_year': 'A past year on the page',
    'fresh_price': 'A price or discount in the text',
    'fresh_new_old': 'Called new, but more than a year old',
    'fresh_season': 'Update before the season'}
RULES = ('Write in the page\'s language. To update text send {"finding": <id>, "old": "<text on the page, word for '
         'word, from \\"sentences\\">", "new": "...", "why": "..."}: the same text without the past year, price or '
         '"new" (do not invent new dates or prices). For an offer or event that is over send {"finding": <id>, '
         '"action": "unpublish", "why": "..."}: the page goes back to draft and redirects to the offers page '
         '("redirect_to"). For a price to check with the hotel or a seasonal page to refresh, {"finding": <id>, '
         '"accept": true, "why": "..."}. Leave one with {"finding": <id>, "skip": true, "reason": "..."}.')
STEPS = {
    'price': 'check {figs} with the hotel and the booking engine; take prices out of the text if they change',
    'season': ('update the page before {peak} (searches for "{kw}" peak then): this season\'s dates, offers and '
               'pictures; it was last updated {when}'),
    'no_target': 'no offers page in this language to redirect to: Claude in Chrome chooses where the address goes',
}


def today():
    return date.today()


def _pages_html(domain, pages):
    from .. import verify

    def one(p):
        return p['url'], common.page_html(domain, p['url'], verify.fetch)
    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, pages))


def _dates(text):
    """Full dates (day, month and year) found in the text."""
    out = []
    for m in DATE_TEXT.finditer(text or ''):
        g = m.groups()
        try:
            if g[0]:
                d = date(int(g[2]), MONTHS[g[1].lower()[:3]], int(g[0]))
            elif g[3]:
                d = date(int(g[5]), MONTHS[g[3].lower()[:3]], int(g[4]))
            elif g[6]:
                d = date(int(g[8]), int(g[7]), int(g[6]))
            else:
                d = date(int(g[9]), int(g[10]), int(g[11]))
        except (KeyError, ValueError):
            continue
        out.append(d)
    return out


def _page_dates(page):
    """(published, modified) from the page's structured data, None when not given."""
    def one(k):
        m = re.findall(rf'"{k}"\s*:\s*"(\d{{4}}-\d{{2}}-\d{{2}})', page or '')
        return datetime.strptime(max(m), '%Y-%m-%d').date() if m else None
    return one('datePublished'), one('dateModified')


def _sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?。！？؟])\s+|\s{2,}', text or '') if s.strip()]


def _peak_month(domain, reg, slug, kw):
    """The first month of the keyword's peak ("peaks Jun to Aug" -> 6), from the hotel's scored keywords."""
    try:
        hdir = paths_hotel(domain, reg, slug)
    except Exception:  # noqa: BLE001 - no hotel folder
        return None
    for f in sorted(hdir.glob('keywords/*/scored.csv')):
        for r in kr.load_scored(f.parent):
            if kr.norm(r.get('keyword', '')) == kr.norm(kw):
                m = re.match(r'peaks (\w{3})', str(r.get('peak') or ''))
                if m and m.group(1).lower() in MONTHS:
                    return MONTHS[m.group(1).lower()]
    return None


def paths_hotel(domain, reg, slug):
    from ... import paths
    return paths.resolve(domain) if slug == 'group' else group.hotel_dir(domain, slug, reg)


def _offers_page(pages, p):
    """The offers page in the page's language (the hotel's first, else the site's), else the hotel's home."""
    same = [x for x in pages if x['lang'] == p['lang'] and x['url'] != p['url']]
    for pick in ([x for x in same if x['page_type'] in ('offers', 'offer-list') and x['hotel'] == p['hotel']],
                 [x for x in same if x['page_type'] in ('offers', 'offer-list')],
                 [x for x in same if x['page_type'] == 'home' and x['hotel'] == p['hotel']]):
        if pick:
            return min(pick, key=lambda x: len(x['url']))['url']
    return ''


def check(ctx):
    common.share_types(ctx.pages, common.lang_of(ctx.reg))
    html = _pages_html(ctx.domain, ctx.pages)
    now = today()
    found = []
    for p in ctx.pages:
        page = html.get(p['url']) or ''
        pp = common.parse(page)
        if not pp['text']:
            continue
        title = (p.get('shown_title') or '').strip()
        h1 = next((t for lvl, t, _ in pp['headings'] if lvl == 1), '')
        sents = _sentences(pp['text'])
        published, modified = _page_dates(page)
        base = {'published': str(published or ''), 'modified': str(modified or '')}
        path = languages.path_of(p['url'])
        # offers and events that are over
        if p['page_type'] in ('offer', 'event') or (OFFER_PATH.search(path) and not NOT_OFFER.search(path) and
                                                    p['page_type'] not in ('offers', 'offer-list', 'home')):
            ds = _dates(pp['text'])
            years = [int(y) for y in re.findall(r'\b((?:19|20)\d{2})\b', f'{title} {h1}')]
            if (ds and max(ds) < now) or (not ds and years and max(years) < now.year):
                last = max(ds) if ds else f'{max(years)}'
                found.append(common.finding('fresh_ended', p, f'last date on the page: {last}', fix='status',
                                            suggested='unpublish',
                                            extra={**base, 'redirect_to': _offers_page(ctx.pages, p),
                                                   'sentences': [s for s in sents if _dates(s)][:6]}))
                continue
        # a past year in the title or H1, or next to offer / season words
        old_years = []
        for s in [title, h1] + sents:
            for m in re.finditer(r'\b((?:19|20)\d{2})\b', s):
                y = int(m.group(1))
                around = s[max(0, m.start() - 40):m.end() + 40]
                if y < now.year and not NOT_RECENT.search(around) and \
                        (s in (title, h1) or SEASONAL.search(around)):
                    old_years.append(s[:300])
                    break
        if old_years:
            found.append(common.finding('fresh_past_year', p, f'"{old_years[0][:100]}"', fix='text',
                                        extra={**base, 'sentences': list(dict.fromkeys(old_years))[:6]}))
        # an offer named after a month that is over this year ("September Flash Sale" in December)
        past_month = []
        for s in [title, h1] + sents:
            if not OFFER_WORDS.search(s):
                continue
            for mo, rx in MONTH_WORDS.items():
                m = re.search(r'(?<!\w)(?:' + rx + r')(?!\w)', s, re.I)
                if not m or mo >= now.month:
                    continue
                yrs = [int(y) for y in re.findall(r'\b((?:19|20)\d{2})\b', s)]
                if yrs and max(yrs) > now.year:
                    continue
                past_month.append(s[:300])
                break
        if past_month:
            owner, otype = common.owner_of(page, past_month[0], 'texts')
            found.append(common.finding('fresh_past_month', p, f'"{past_month[0][:100]}"' +
                                        (f' (in the {otype} template, post {owner})' if owner else ''), fix='text',
                                        extra={**base, 'sentences': list(dict.fromkeys(past_month))[:6],
                                               'owner_post': owner, 'owner_type': otype}))
        # a post about an event whose date has passed ("Eid Al Etihad 2026" after 3 December 2026)
        if p['page_type'] in ('blog-post', 'blog', 'post', 'news', 'article', 'other') and EVENT_WORDS.search(f'{title} {h1}'):
            ds = _dates(f'{title} {h1} ' + ' '.join(sents[:12]))
            if ds and max(ds) < now:
                found.append(common.finding('fresh_event_past', p, f'"{(h1 or title)[:80]}": last date {max(ds)}',
                                            fix='text', suggested='update or decide',
                                            extra={**base, 'sentences': [s for s in sents if _dates(s)][:6]}))
        # prices
        hits = list(MONEY.finditer(pp['text']))
        if hits:
            t = pp['text']
            priced = list(dict.fromkeys(t[max(0, m.start() - 100):m.end() + 60].strip() for m in hits))
            figs = sorted({m.group(0).strip().rstrip(',.') for m in hits})
            owner, otype = common.owner_of(page, priced[0][20:80], 'texts') if priced else (None, '')
            found.append(common.finding('fresh_price', p, ', '.join(f'"{f}"' for f in figs[:5]) +
                                        (f' (in the {otype} template, post {owner})' if owner else ''), fix='text',
                                        suggested='check with the hotel',
                                        extra={**base, 'sentences': priced[:6], 'figures': figs,
                                               'owner_post': owner, 'owner_type': otype}))
        # "new" for more than a year
        if published and (now - published).days > 365 and NEW.search(f'{title} {h1}'):
            found.append(common.finding('fresh_new_old', p, f'published {published}: "{(h1 or title)[:80]}"',
                                        fix='text', extra={**base, 'sentences': [x for x in (title, h1)
                                                                                  if NEW.search(x)]}))
    # seasonal pages before their season
    for slug in common.hotels(ctx.reg) | {'group': {}}:
        for r in ctx.map_rows(slug):
            if r.get('type') != 'seasonal' or not r.get('target_page'):
                continue
            p = next((x for x in ctx.pages if x['url'] == r['target_page']), None)
            peak = _peak_month(ctx.domain, ctx.reg, slug, r['keyword']) if p else None
            if not peak:
                continue
            start = date(now.year + (1 if peak < now.month else 0), peak, 1)
            weeks = (start - now).days / 7
            _, modified = _page_dates(html.get(p['url']) or '')
            if 0 <= weeks <= SEASON_WEEKS and (not modified or (now - modified).days > STALE_DAYS):
                when = str(modified) if modified else 'at an unknown date'
                found.append(common.finding(
                    'fresh_season', p, f'"{r["keyword"]}" peaks from {start:%B}; last updated {when}',
                    suggested='refresh', key_parts=(r['keyword'],),
                    manual=STEPS['season'].format(peak=f'{start:%B %Y}', kw=r['keyword'], when=when),
                    extra={'modified': str(modified or ''), 'sentences': []}))
    seen, uniq = set(), []                      # a seasonal keyword can map twice to one page: list it once
    for f in found:
        if f['id'] not in seen:
            seen.add(f['id'])
            uniq.append(f)
    return {'pages': common.to_pages(ctx.pages, uniq, PLAIN), 'missing_translations': []}


def _ctx(f, p):
    return {'sentences': f.get('sentences') or [], 'published': f.get('published', ''),
            'modified': f.get('modified', ''), 'redirect_to': f.get('redirect_to', ''),
            'figures': f.get('figures') or [], 'template': f.get('owner_type') or ''}


def worklist(chk):
    return common.worklist(chk, PLAIN, _ctx)


# ---------------------------------------------------------------- drafts

def check_one(d, f, ctx):
    errs, warns = [], []
    if d.get('action') == 'unpublish':
        if f['code'] != 'fresh_ended':
            return ['"unpublish" is only for an offer or event that is over'], []
        if not f.get('redirect_to'):
            warns.append('no offers page in this language: the redirect is a task')
        return [], warns
    old, new = str(d.get('old') or ''), str(d.get('new') or '').strip()
    if not old or not any(old in s for s in f.get('sentences') or []):
        errs.append('"old" must be text from "sentences", word for word')
    if not new:
        errs.append('"new" is missing')
    year = today().year
    if any(int(y) < year for y in re.findall(r'\b((?:19|20)\d{2})\b', new)
           if f['code'] in ('fresh_past_year', 'fresh_ended')) and not NOT_RECENT.search(new):
        errs.append('the new text still has a past year')
    if f['code'] == 'fresh_price' and MONEY.search(new):
        errs.append('the new text still has a price')
    if f['code'] == 'fresh_new_old' and NEW.search(new):
        errs.append('the new text still says "new"')
    errs += common.lint(new, 'new')
    page = next((p for p in ctx.pages if p['url'] == f['url']), None) or {}
    from .titles import claims, wrong_language
    errs += claims(new, ctx.corpus, ctx.confirmed(page)) if f['code'] != 'fresh_ended' else []
    why = wrong_language(new, f['lang'], page.get('brand_names') or [])
    if why and len(new.split()) >= 3:
        errs.append(why)
    return errs, warns


def _pid(f, caps):
    if f.get('owner_post'):         # text in a popup / header / footer template: change that post
        return f['owner_post']
    pid = f.get('post_id')
    if not pid and caps and caps.get('connected'):
        pid = (capabilities.resolve_urls(caps, [f['url']]).get(f['url']) or {}).get('post_id')
    return pid


def build_items(d, f, ctx):
    why = d.get('why', '')
    caps = ctx.caps
    if d.get('accept'):
        if f['code'] == 'fresh_price':
            todo = STEPS['price'].format(figs=', '.join(f.get('figures') or []))
        else:
            todo = f.get('manual') or f['detail']
        return [common.item(f, 'manual', '', todo, why, caps)]
    pid = _pid(f, caps)
    if d.get('action') == 'unpublish':
        out = [common.item(f, 'status', 'publish', 'draft', why, caps, checks={'post_id': pid})]
        src = languages.path_of(f['url'])
        if f.get('redirect_to'):
            out.append(common.item(f, 'redirect', '', f['redirect_to'], why, caps, target_id=src))
        else:
            out.append(common.item(f, 'manual', '', STEPS['no_target'], why, caps))
        return out
    return [common.item(f, 'text', d['old'], d['new'].strip(), why, caps, checks={'post_id': pid})]


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def _method(chk, c):
    c['method'] = [
        f"Read every page on {kr.day_text(chk['generated_on'])} for dates, years, prices and the word \"new\", and "
        'each page\'s published and updated dates from its structured data.',
        'Offers and events whose dates are all past, past years next to offer and season words, prices, and pages '
        'called new for more than a year are listed.',
        f'Seasonal pages are listed {SEASON_WEEKS} weeks before their keyword\'s peak when not updated in 6 months.',
        'Each change (text, page status, redirect) is approved on its own.']
    return c['method']


register(Activity(
    name=NAME, label='Freshness', operations=('write_content', 'set_status', 'write_redirect'), needs_keywords=False,
    check=check, worklist=worklist, validate=validate, to_items=to_items, rules=RULES,
    fields=('text', 'status', 'redirect'), plain=PLAIN, status_label='Out-of-date pages', unit='page',
    **common.hooks(), doc={**common.DOC, 'method': _method}))
