"""Activity: booking, the path to booking.

check, per hotel and language, from the public pages (read once a day):
- book_no_button: a page with no booking button, link or booking widget (legal, booking and account pages left out);
- book_lang: a booking-engine link whose language parameter (lang=, language=, locale=, ...) is not the page's;
- book_wrong_hotel: a booking widget or link for another hotel of the group (Mirai data-mirai-id, hotel= ...): each
  hotel's own id is the one most of its pages use;
- book_call: no way to call or message from a phone on the hotel's home and contact pages (a tel: link or WhatsApp);
- book_ga4: booking clicks are not a GA4 key event (from the snapshot's GA4 key events, when there is one).
Booking widgets that are scripts (Mirai) take their language from the page: that is not visible in the HTML.

draft: a fix list per hotel and language: {"finding", "accept": true, "why"} takes the suggested fix (a link with
the page's language or the hotel's id); skip with a reason.
apply: a booking link in the page content through replace-text; buttons and widgets in the header, footer or theme,
missing buttons, call links and GA4 key events are tasks.
"""
import html as _html
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ... import languages
from ... import keyword_research as kr
from .. import capabilities
from ..context import _snapshot_dir
from . import Activity, common, register
from .internal_links import _hotel_home

NAME = 'booking'
ENGINE = re.compile(r'mirai\.com|synxis|travelclick|simplebooking|cloudbeds|siteminder|thebookingbutton|d-edge|'
                    r'availpro|reservations?\.|/booking-engine|bookingengine|be\.|secure-hotel-booking|'
                    r'booking\.[a-z]+/hotel|hotelrunner|guestcentric|webhotelier|omnibees|profitroom', re.I)
WIDGET = re.compile(r'data-mirai-id\s*=\s*["\'](\d+)', re.I)
BOOK = re.compile(r'\bbook\b|booking|reserv|buchen|réserv|prenot|забронир|бронир|احجز|حجز|预订|预定|rezerw|boek', re.I)
LANG_KEYS = ('lang', 'language', 'locale', 'lng', 'idioma', 'langue')
HOTEL_KEYS = ('hotel', 'hotelid', 'hotel_id', 'idhotel', 'property', 'propertyid', 'id_hotel')
SKIP_TYPES = ('legal', 'booking', 'account')
CALL = re.compile(r'href\s*=\s*["\'](?:tel:\+?\d|https?://(?:wa\.me|api\.whatsapp\.com|chat\.whatsapp\.com)|'
                  r'whatsapp:)', re.I)
KEY_EVENT = re.compile(r'book|purchase|reserv|checkout|begin_checkout|booking_engine', re.I)
PLAIN = {
    'book_no_button': 'No booking button on the page',
    'book_lang': 'The booking link opens in another language',
    'book_wrong_hotel': 'The booking button is for another hotel',
    'book_call': 'No way to call or message from a phone',
    'book_ga4': 'Booking clicks are not counted in GA4'}
RULES = ('The suggested fix is in "suggested". Send {"finding": <id>, "accept": true, "why": "..."} to take it, or '
         '{"finding": <id>, "skip": true, "reason": "..."} (for example a page where booking does not belong).')
STEPS = {
    'button': 'add the "Book now" button (the booking widget the other pages use) to {where}',
    'template': '{what} is in the header or footer of every page: change it in the theme or the Elementor template '
                '(Templates > Theme Builder), per language',
    'call': 'add a tap-to-call link "tel:{tel}" (and WhatsApp if the hotel uses it) to the home and contact pages, '
            'visible on mobile',
    'ga4': 'in GA4 (Admin > Events), mark the booking click or the booking engine\'s purchase as a key event; if no '
           'such event is sent, add one in Google Tag Manager on clicks on the booking button',
    'wrong': 'set the booking widget on {where} to this hotel\'s id {want} (now {now})',
}


def _pages_html(domain, pages):
    from .. import verify

    def one(p):
        return p['url'], common.page_html(domain, p['url'], verify.fetch)
    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, pages))


def _engine_links(page):
    """Booking engine links on a page, HTML-unescaped (an href holds "&amp;" for "&": left as is, the suggested link
    came out as "&amp%3Bidtokenprovider=" and would break the engine link)."""
    return [_html.unescape(h) for h in re.findall(r'href\s*=\s*["\']([^"\']+)["\']', page or '', re.I)
            if h.startswith('http') and ENGINE.search(urlsplit(_html.unescape(h)).netloc +
                                                      urlsplit(_html.unescape(h)).path)]


def _with(url, key, value):
    s = urlsplit(url)
    q = [(k, (value if k.lower() == key else v)) for k, v in parse_qsl(s.query, keep_blank_values=True)]
    return urlunsplit((s.scheme, s.netloc, s.path, urlencode(q, safe=':/'), s.fragment))


def _param(url, keys):
    for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True):
        if k.lower() in keys:
            return k.lower(), v
    return None, None


def _has_button(page, pp):
    return bool(WIDGET.search(page) or _engine_links(page) or
                any(BOOK.search(t or '') for _, t in pp['links']) or
                re.search(r'<button[^>]*>[^<]*?(?:' + BOOK.pattern + ')', page or '', re.I))


def _key_events(domain, reg, slug):
    """GA4 key event names: asked from GA4 directly (the hotel's ga4_property, else the site's, else the property
    whose web stream is on this host), else from the latest snapshot. None when neither can be read."""
    from ... import ga4
    h = common.hotels(reg).get(slug) or {}
    prop = h.get('ga4_property') or (reg.get('group') or {}).get('ga4_property')
    try:
        if not prop:
            prop = ga4.find_property(languages.host_of((reg.get('group') or {}).get('site') or str(domain)))[0]
        ev = ga4.key_events(prop) if prop else None
        if ev is not None:
            return ev
    except Exception:  # noqa: BLE001 - no sign-in or no access: try the snapshot
        pass
    snap = _snapshot_dir(domain, slug, reg)
    for f in ([snap / 'ga4' / 'key_events.json', snap / 'ga4' / 'key-events.json'] if snap else []):
        if f.exists():
            d = json.loads(f.read_text(encoding='utf-8'))
            rows = d.get('key_events') if isinstance(d, dict) else d
            return [str(r.get('event_name') or r.get('eventName') or r) for r in rows or []]
    return None


def check(ctx):
    common.share_types(ctx.pages, common.lang_of(ctx.reg))
    reg = ctx.reg
    hotels = common.hotels(reg)
    html = _pages_html(ctx.domain, ctx.pages)
    parsed = {u: common.parse(h) for u, h in html.items()}
    found, warnings = [], []
    # each hotel's own widget id: the one most of its pages use
    ids = defaultdict(Counter)
    for p in ctx.pages:
        for i in set(WIDGET.findall(html.get(p['url']) or '')):
            ids[p['hotel']][i] += 1
    own = {s: c.most_common(1)[0][0] for s, c in ids.items() if c}
    other_ids = {i: s for s, i in own.items()}
    for slug, h in hotels.items():
        for lg in sorted({p['lang'] for p in ctx.pages}):
            ps = [p for p in ctx.pages if p['hotel'] == slug and p['lang'] == lg and
                  not (reg.get('type') == 'group' and languages.path_of(p['url']).strip('/') in ('', lg))]
            if not ps:
                continue
            home = _hotel_home(reg, slug, lg, [p for p in ctx.pages if p['lang'] == lg])
            if not home or home['hotel'] != slug:
                home = next((p for p in ps if p['page_type'] == 'home'), ps[0])
            many = max(3, int(len(ps) * 0.8))
            # booking links in the wrong language
            bad_lang = defaultdict(set)
            for p in ps:
                for u in _engine_links(html.get(p['url'])):
                    k, v = _param(u, LANG_KEYS)
                    if k and v and v.split('-')[0].split('_')[0].lower() != lg:
                        bad_lang[(u, k, v)].add(p['url'])
            for (u, k, v), urls in bad_lang.items():
                tmpl = len(urls) >= many
                new = _with(u, k, lg if len(v) == 2 else lg + v[2:] if len(v) > 2 else lg)
                first = home if tmpl else next(p for p in ps if p['url'] in urls)
                # a link in a popup, header or footer template belongs to that template's post, not the page
                owner, otype = common.owner_of(html.get(first['url']) or '', u)
                f = common.finding('book_lang', first, f'{k}={v} on {len(urls)} page(s) in {common.lname(lg)}' +
                                   (f' (in the {otype} template, post {owner})' if owner else ''),
                                   fix='text', suggested=new, key_parts=(u,),
                                   extra={'link_now': u, 'pages': sorted(urls)[:20], 'template': tmpl and not owner,
                                          'owner_post': owner, 'owner_type': otype})
                if tmpl:
                    f['manual'] = STEPS['template'].format(what=f'The booking link ({k}={v})')
                found.append(f)
            # the widget or link of another hotel
            if slug in own:
                for p in ps:
                    wrong = [i for i in set(WIDGET.findall(html.get(p['url']) or '')) if i != own[slug] and
                             other_ids.get(i) not in (None, slug)]
                    if wrong:
                        whose = hotels.get(other_ids[wrong[0]], {}).get('name', other_ids[wrong[0]])
                        found.append(common.finding(
                            'book_wrong_hotel', p, f'booking widget {wrong[0]} ({whose}); this hotel\'s is {own[slug]}',
                            suggested=own[slug], key_parts=(wrong[0],),
                            manual=STEPS['wrong'].format(where=languages.path_of(p['url']), want=own[slug],
                                                         now=wrong[0])))
            # pages without a button
            none = [p for p in ps if p['page_type'] not in SKIP_TYPES and html.get(p['url']) and
                    not _has_button(html[p['url']], parsed[p['url']])]
            for p in none:
                found.append(common.finding('book_no_button', p, 'no booking button, link or widget',
                                            manual=STEPS['button'].format(where=languages.path_of(p['url']))))
            # call or message from a phone
            key = [home] + [p for p in ps if p['page_type'] == 'contact']
            if not any(CALL.search(html.get(p['url']) or '') for p in key):
                listing = common.profile(ctx.domain, slug)
                ph = ((listing.get('phoneNumbers') or {}).get('primaryPhone') or '')
                region = (listing.get('storefrontAddress') or {}).get('regionCode') or h.get('country', '')
                tel = '+' + common.digits(common.intl_phone(ph, region)) if ph else '<the hotel\'s number>'
                found.append(common.finding('book_call', home, 'no tel: link or WhatsApp on the home or contact page',
                                            key_parts=(slug,), manual=STEPS['call'].format(tel=tel)))
        ev = _key_events(ctx.domain, reg, slug)
        if ev is None:
            warnings.append(f'{h.get("name", slug)}: GA4 key events not checked (GA4 could not be read with this '
                            'sign-in and no snapshot has them)')
        elif not any(KEY_EVENT.search(e) for e in ev):
            home = next((p for p in ctx.pages if p['hotel'] == slug and p['page_type'] == 'home'), None)
            if home:
                found.append(common.finding('book_ga4', home, f'key events: {", ".join(ev[:6]) or "none"}',
                                            key_parts=(slug,), manual=STEPS['ga4']))
    res = {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': []}
    if warnings:
        res['warnings'] = warnings
    return res


def _ctx(f, p):
    return {'suggested': f.get('suggested'), 'link_now': f.get('link_now', ''), 'pages': f.get('pages') or []}


def worklist(chk):
    return common.worklist(chk, PLAIN, _ctx)


def check_one(d, f, ctx):
    return ['send {"finding": ..., "accept": true} or skip it with a reason'], []


def build_items(d, f, ctx):
    why = d.get('why', '')
    caps = ctx.caps
    if f['code'] != 'book_lang' or f.get('template'):
        return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, caps)]
    if f.get('owner_post'):           # one template post (popup, header, footer) shows it on every page
        return [common.item(f, 'text', f['link_now'], f['suggested'], why, caps,
                            checks={'post_id': f['owner_post'], 'link_param': True,
                                    'template': f.get('owner_type')})]
    resolved = capabilities.resolve_urls(caps, f.get('pages') or []) if caps and caps.get('connected') else {}
    out = []
    for u in f.get('pages') or [f['url']]:
        pid = (resolved.get(u) or {}).get('post_id') or (f.get('post_id') if u == f['url'] else None)
        out.append(common.item({**f, 'url': u}, 'text', f['link_now'], f['suggested'], why, caps,
                               checks={'post_id': pid, 'link_param': True}))
    return out


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def public_value(page, it):
    if (it.get('checks') or {}).get('link_param'):
        links = _engine_links(page)
        return it['new'] if it['new'] in links else it['old'] if it['old'] in links else ''
    return common.public_value(page, it)


def _method(chk, c):
    c['method'] = [
        f"Read every page of each hotel on {kr.day_text(chk['generated_on'])} for booking buttons, booking-engine "
        'links and widgets, call and WhatsApp links.',
        'Each hotel\'s booking widget id is the one most of its pages use; a page with another hotel\'s id is listed.',
        'Booking widgets that are scripts (Mirai) take their language from the page; links with a language parameter '
        'are checked against the page\'s language.',
        'GA4 key events are read from GA4 directly (else from the latest snapshot).']
    return c['method']


register(Activity(
    name=NAME, label='Booking', operations=('write_content',), needs_keywords=False, check=check, worklist=worklist,
    validate=validate, to_items=to_items, rules=RULES, fields=('text',), plain=PLAIN, status_label='Booking problems',
    unit='hotel and language', **{**common.hooks(), 'public_value': public_value},
    doc={**common.DOC, 'method': _method}))
