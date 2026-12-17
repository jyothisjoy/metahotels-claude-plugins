"""Activity: nap, the hotel's name, address and phone, the same everywhere.

The reference is the hotel's Business Profile (as last read by `gbp optimize`): its title, address and phones. With no
profile linked, the site itself: its Hotel structured data and its main-language contact page (main phone plus extra
lines), with a warning.
Phones are compared however they are written (+20 100 250 6200, 0020..., 010 02506200).

check, per hotel and language, from the public pages (read once a day):
- nap_phone_other: a phone on the hotel's pages that is not one of its profile phones (another hotel's, or unknown);
- nap_phone_missing: the main phone is not on the hotel's home or contact page (also when only an extra line is);
- nap_no_tel_link: no page of the hotel in that language has a tap-to-call (tel:) link;
- nap_tel_link: a phone link (tel:) that phones cannot dial (spaces, brackets, letters): it must be tel:+<digits>;
- nap_schema: the hotel's structured data (Hotel node) has another name, phone or address than the profile;
- nap_name: the profile's name is on none of the hotel's pages in that language.

draft: the profile is the correct version: {"finding", "accept": true, "why"} takes it (the user confirms it by
approving); {"finding", "phone": "<another profile phone>"} when the page should show a different one of the
profile's phones; skip with a reason when the other number is right (a WhatsApp or reservations line).
apply: a phone in the page content through replace-text (phone mode: every way it is written); a phone or link in
the header or footer of every page (theme options, Elementor templates) and structured data are tasks (structured
data: run `schema`).
"""
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote

from ... import languages
from ... import keyword_research as kr
from .. import capabilities
from . import Activity, common, register
from .internal_links import _hotel_home

NAME = 'nap'
PHONE = re.compile(r'(?:\+|00)\d[\d\s().-]{7,}\d')
TEL = re.compile(r'href\s*=\s*["\']tel:([^"\']+)["\']', re.I)
RANGE = re.compile(r'\s*[-–/]\s*\d{1,2}\s*$')
GOOD_TEL = re.compile(r'^\+\d{8,15}$')
HOTEL_TYPES = {'Hotel', 'Resort', 'LodgingBusiness', 'Motel', 'BedAndBreakfast', 'Hostel'}
PLAIN = {
    'nap_phone_other': 'A phone that is not the hotel\'s',
    'nap_phone_missing': 'The hotel\'s phone is not shown',
    'nap_tel_link': 'A phone link that phones cannot dial',
    'nap_schema': 'Structured data differs from the Business Profile',
    'nap_name': 'The hotel\'s name is not on its pages',
    'nap_no_tel_link': 'No tap-to-call phone link'}
RULES = ('The Business Profile is the correct version ("profile"). For a finding send {"finding": <id>, "accept": '
         'true, "why": "..."} to take the profile\'s phone, or {"finding": <id>, "phone": "<another of the '
         'profile\'s phones>", "why": "..."}. If the other number is right (a WhatsApp or reservations line), skip '
         'it with the reason: {"finding": <id>, "skip": true, "reason": "..."}.')
STEPS = {
    'template': ('{what} is in the header or footer of every page: change it in the theme options or the Elementor '
                 'header / footer template (Templates > Theme Builder) to {new}'),
    'tel': 'change the phone link to "tel:{tel}" (no spaces or brackets) in {where}',
    'missing': 'show the phone {new} on the {where} page, with a link "tel:{tel}"',
    'schema': 'run `/hotel-seo-lite on-page schema {domain}`: it writes the Hotel node from the Business Profile',
    'name': 'name the hotel "{name}" on its home page (title, H1 or text), as on the Business Profile',
}


def _pages_html(domain, pages):
    from .. import verify

    def one(p):
        return p['url'], common.page_html(domain, p['url'], verify.fetch)
    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, pages))


def _phones(listing):
    ph = listing.get('phoneNumbers') or {}
    return [x for x in [ph.get('primaryPhone'), *(ph.get('additionalPhones') or [])] if x]


def _tel(phone, region):
    """tel:+<digits> for a phone however it is written ("(+20 65 344 0000", "065 3440000")."""
    p = re.sub(r'^[^\d+]+', '', RANGE.sub('', str(phone or '')).strip())
    return '+' + common.digits(p if p.startswith(('+', '00')) else common.intl_phone(p, region))


def _on_page(page, text):
    """[(as written, kind)] phones on a page: tel: links and +/00 numbers in the text."""
    out = [(unquote(m.group(1)).strip(), 'link') for m in TEL.finditer(page or '')]
    out += [(m.group(0).strip(), 'text') for m in PHONE.finditer(text or '')]
    return out


def _known(x, phones):
    x = RANGE.sub('', str(x))                 # "0100 250 62 00-3": lines 00 to 03
    return any(common.same_phone(x, p) for p in phones)


def _is_root(url, lang, default):
    """The language's root (/, /ru/): in a group, the group's home page, which shows every hotel."""
    path = languages.path_of(url).strip('/')
    return path in ('', lang)


def site_reference(slug, h, pages, html, default):
    """A listing-shaped reference from the site itself, for a hotel with no Business Profile: the name, phone and
    address of its Hotel structured data, and the phones of its main-language contact page (the schema phone, else
    the one shown most, is the main line; the others are extra lines). {} when the site gives no phone."""
    mine = [p for p in pages if p['hotel'] == slug and p['lang'] == default]
    home = next((p for p in mine if p['page_type'] == 'home'), mine[0] if mine else None)
    contact = [p for p in mine if p['page_type'] == 'contact']
    name, tel, adr = h.get('name', slug), '', {}
    for p in [x for x in (home,) if x] + contact:
        for _, n in common.nodes(common.parse(html.get(p['url']) or '')['json_ld']):
            types = n.get('@type') if isinstance(n.get('@type'), list) else [n.get('@type')]
            if set(map(str, types)) & HOTEL_TYPES:
                name = n.get('name') or name
                tel = tel or str(n.get('telephone') or '')
                adr = adr or (n.get('address') if isinstance(n.get('address'), dict) else {})
    counts = Counter()
    for p in contact or ([home] if home else []):
        for x, _ in _on_page(html.get(p['url']), common.parse(html.get(p['url']) or '')['text']):
            counts[common.digits(RANGE.sub('', x))] += 1
    phones = ([tel] if tel else []) + ['+' + d for d, _ in counts.most_common() if not tel or
                                       not common.same_phone('+' + d, tel)]
    if not phones:
        return {}
    return {'title': name, 'phoneNumbers': {'primaryPhone': phones[0], 'additionalPhones': phones[1:4]},
            'storefrontAddress': {'addressLines': [adr.get('streetAddress')] if adr.get('streetAddress') else [],
                                  'regionCode': h.get('country', '')},
            'source': 'the site (Hotel structured data and the main-language contact page)'}


def check(ctx):
    common.share_types(ctx.pages, common.lang_of(ctx.reg))
    reg = ctx.reg
    hotels = common.hotels(reg)
    html = _pages_html(ctx.domain, ctx.pages)
    default = common.lang_of(reg)
    profiles = {s: common.profile(ctx.domain, s) for s in hotels}
    warnings = []
    for s, h in hotels.items():
        if not profiles[s]:
            profiles[s] = site_reference(s, h, ctx.pages, html, default)
            warnings.append(f'{h.get("name", s)}: no Business Profile is linked (or this Google account does not '
                            'manage it: gbp_locations only lists profiles it manages), so the reference is ' +
                            ('the site\'s own Hotel structured data and contact page.' if profiles[s] else
                             'missing: the site shows no phone to compare with. Nothing was checked.'))
    all_phones = {s: _phones(l) for s, l in profiles.items()}
    found = []
    for slug, h in hotels.items():
        listing = profiles[slug]
        mine = all_phones[slug]
        if not listing:
            continue
        region = (listing.get('storefrontAddress') or {}).get('regionCode') or h.get('country', '')
        primary = common.intl_phone(mine[0], region) if mine else ''
        name = listing.get('title') or h.get('name', slug)
        others = {p: s for s, ps in all_phones.items() if s != slug for p in ps}
        for lg in sorted({p['lang'] for p in ctx.pages}):
            ps = [p for p in ctx.pages if p['hotel'] == slug and p['lang'] == lg and
                  not (reg.get('type') == 'group' and _is_root(p['url'], lg, default))]
            if not ps:
                continue
            home = _hotel_home(reg, slug, lg, [p for p in ctx.pages if p['lang'] == lg])
            if not home or home['hotel'] != slug:
                home = next((p for p in ps if p['page_type'] == 'home'), ps[0])
            texts = {p['url']: common.parse(html.get(p['url']) or '') for p in ps}
            seen, links = defaultdict(set), defaultdict(set)      # digits -> urls
            shown = {}
            for p in ps:
                for x, kind in _on_page(html.get(p['url']), texts[p['url']]['text']):
                    d = common.digits(x)
                    (links if kind == 'link' and not GOOD_TEL.match(x) else seen)[d].add(p['url'])
                    shown.setdefault((d, kind == 'link' and not GOOD_TEL.match(x)), x)
            many = max(3, int(len(ps) * 0.8))
            for d, urls in links.items():                     # tel: links phones cannot dial
                x = shown[(d, True)]
                tmpl = len(urls) >= many
                where = 'the header or footer' if tmpl else ', '.join(languages.path_of(u) for u in sorted(urls)[:3])
                want = _tel(x, region) if _known(x, mine) else (_tel(mine[0], region) if mine else '')
                found.append(common.finding('nap_tel_link', home if tmpl else next(p for p in ps if p['url'] in urls),
                                            f'tel:{x} on {len(urls)} page(s)', key_parts=(slug, d), suggested=want,
                                            manual=STEPS['tel'].format(tel=want, where=where),
                                            extra={'phone_now': x, 'pages': sorted(urls)[:10]}))
            for d, urls in seen.items():
                x = shown[(d, False)]
                tmpl = len(urls) >= many
                where = 'the header or footer' if tmpl else ', '.join(languages.path_of(u) for u in sorted(urls)[:3])
                first = next(p for p in ps if p['url'] in urls)
                if _known(x, mine):
                    continue
                whose = next((hotels[s].get('name', s) for p, s in others.items() if common.same_phone(x, p)), '')
                ref = 'not on the Business Profile' if not listing.get('source') else \
                    'not the phone the site gives on its contact page or in its structured data'
                detail = f'{x} ({"the phone of " + whose if whose else ref}) on ' \
                         f'{len(urls)} page(s)'
                f = common.finding('nap_phone_other', first, detail, fix='text', suggested=primary,
                                   key_parts=(slug, d),
                                   extra={'phone_now': x, 'pages': sorted(urls)[:20], 'template': tmpl,
                                          'profile_phones': mine, 'region': region, 'where': where})
                if tmpl:
                    f['manual'] = STEPS['template'].format(what=f'The phone {x}', new=primary)
                found.append(f)
            key = [home] + [p for p in ps if p['page_type'] == 'contact']
            on_key = [x for p in key for x, _ in _on_page(html.get(p['url']), texts[p['url']]['text'])]
            if mine and not any(_known(x, mine[:1]) for x in on_key):
                where = next((p for p in ps if p['page_type'] == 'contact'), home)
                extra_only = [x for x in on_key if _known(x, mine[1:])]
                detail = (f'only the extra line {extra_only[0]} is shown, not the main phone {primary}' if extra_only
                          else f'{primary} is not on the home or contact page')
                found.append(common.finding('nap_phone_missing', where, detail,
                                            key_parts=(slug,), suggested=primary,
                                            manual=STEPS['missing'].format(new=primary, tel=_tel(mine[0], region),
                                                                           where=languages.path_of(where['url']))))
            if mine and not any(TEL.search(html.get(p['url']) or '') for p in ps):
                found.append(common.finding('nap_no_tel_link', home, f'no page in {common.lname(lg)} has a tap-to-call '
                                            'link (tel:)', key_parts=(slug,), suggested=_tel(mine[0], region),
                                            manual=STEPS['missing'].format(new=primary, tel=_tel(mine[0], region),
                                                                           where='contact page and footer')))
            words = set().union(*(set(re.findall(r'\w+', (t['text'] + ' ' + (p.get('shown_title') or '')).casefold()))
                                  for p, t in ((p, texts[p['url']]) for p in ps)))
            nm = set(re.findall(r'\w+', name.casefold()))
            if nm and not nm <= words and kr.script_of(name) == kr.script_of(texts[home['url']]['text'][:2000]):
                found.append(common.finding('nap_name', home, f'"{name}" is on none of the pages', key_parts=(slug,),
                                            manual=STEPS['name'].format(name=name)))
            # structured data on the home page
            diffs = []
            for _, n in common.nodes(texts[home['url']]['json_ld']):
                types = n.get('@type') if isinstance(n, dict) else None
                types = set(types if isinstance(types, list) else [types])
                if not types & HOTEL_TYPES:
                    continue
                if n.get('name') and kr.norm(str(n['name'])) != kr.norm(name) and \
                        kr.norm(name) not in kr.norm(str(n['name'])):
                    diffs.append(f'name "{n["name"]}" (profile: "{name}")')
                if n.get('telephone') and not _known(str(n['telephone']), mine):
                    diffs.append(f'telephone {n["telephone"]} (profile: {primary})')
                a = n.get('address') if isinstance(n.get('address'), dict) else {}
                line = ', '.join((listing.get('storefrontAddress') or {}).get('addressLines') or [])
                if a.get('streetAddress') and line and not set(re.findall(r'\w+', line.casefold())) & \
                        set(re.findall(r'\w+', str(a['streetAddress']).casefold())):
                    diffs.append(f'streetAddress "{a["streetAddress"]}" (profile: "{line}")')
            if diffs:
                found.append(common.finding('nap_schema', home, '; '.join(diffs), key_parts=(slug,),
                                            manual=STEPS['schema'].format(domain=ctx.domain)))
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': [], 'warnings': warnings}


def _ctx(f, p):
    return {'phone_now': f.get('phone_now', ''), 'profile_phones': f.get('profile_phones') or [],
            'suggested': f.get('suggested'), 'pages': f.get('pages') or [], 'where': f.get('where', '')}


def worklist(chk):
    return common.worklist(chk, PLAIN, _ctx)


def check_one(d, f, ctx):
    if f['code'] != 'nap_phone_other':
        return ['a task: send {"finding": ..., "accept": true}'], []
    ph = str(d.get('phone') or '')
    if not ph:
        return ['send "accept": true or "phone": one of the profile phones'], []
    if not _known(ph, f.get('profile_phones') or []):
        return [f'{ph} is not one of the Business Profile phones'], []
    return [], []


def build_items(d, f, ctx):
    why = d.get('why', '')
    caps = ctx.caps
    if f['code'] != 'nap_phone_other':
        return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, caps)]
    new = common.intl_phone(d.get('phone'), f.get('region', '')) if d.get('phone') else f.get('suggested')
    if f.get('template'):
        return [common.item(f, 'manual', '', STEPS['template'].format(what=f'The phone {f["phone_now"]}', new=new),
                            why, caps)]
    out = []
    resolved = capabilities.resolve_urls(caps, f.get('pages') or []) if caps and caps.get('connected') else {}
    for u in f.get('pages') or [f['url']]:
        pid = (resolved.get(u) or {}).get('post_id') or (f.get('post_id') if u == f['url'] else None)
        g = {**f, 'url': u}
        it = common.item(g, 'text', f['phone_now'], new, why, caps, target_id='phone', checks={'post_id': pid})
        out.append(it)
    return out


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def _method(chk, c):
    c['method'] = [
        f"Read every page of each hotel on {kr.day_text(chk['generated_on'])}: its phones (links and text), name and "
        'structured data.',
        'The Business Profile is the correct version. Phones are compared however they are written.',
        'A phone in the header or footer of every page is a task for the theme; a phone in a page\'s content is '
        'changed on that page.']
    return c['method']


register(Activity(
    name=NAME, label='Name, address, phone', operations=('write_content',), needs_keywords=False, check=check,
    worklist=worklist, validate=validate, to_items=to_items, rules=RULES, fields=('text',), plain=PLAIN,
    status_label='Name, address and phone problems', unit='hotel and language', **common.hooks(),
    doc={**common.DOC, 'method': _method}))
