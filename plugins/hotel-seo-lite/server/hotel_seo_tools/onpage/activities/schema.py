"""Activity: schema, the structured data (JSON-LD) Google reads on each page.

check, per page (the JSON-LD the crawl found on it):
- hotel home page: a Hotel / LodgingBusiness node with name, address, telephone and url (problem when it is
  missing or lacks one of them); image, geo, check-in and check-out times, star rating and sameAs (the Business Profile)
  are flagged as worth adding when known. Name, address and phone are compared with the Business Profile.
- room pages: HotelRoom (or Suite / Accommodation); outlet pages under dining: Restaurant; a visible FAQ (an FAQ page,
  or three or more headings that are questions): FAQPage; every page except home: BreadcrumbList.
- group site home: Organization with each hotel as a subOrganization.
- the same hotel facts in every language of a page (telephone and address differ between languages: a problem).

draft: the code builds the JSON-LD from the Business Profile, confirmed hotel facts and the crawl (worklist
"suggested"); Claude only writes the description in the page's language (and, for an FAQ, copies the questions and
answers shown on the page). Unknown facts are left out, never [CONFIRM]. Keywords are not used.

apply: a JSON-LD snippet printed on that one page (write_schema: Elementor Custom Code on the sites we know), else a
Chrome task with the JSON-LD ready to paste. Breadcrumbs and language settings are settings of the SEO plugin:
Chrome tasks with the steps.
"""
import json
import re

from ... import facts, group, languages
from ... import keyword_research as kr
from . import Activity, common, register
from .titles import claims

NAME = 'schema'
PROPERTY = {'Hotel', 'LodgingBusiness', 'Resort', 'Motel', 'Hostel', 'BedAndBreakfast'}
ROOM = {'HotelRoom', 'Suite', 'Accommodation', 'Room'}
REQUIRED = {'Hotel': ('name', 'address', 'telephone', 'url'), 'HotelRoom': ('name', 'url'),
            'Restaurant': ('name', 'url', 'address'), 'FAQPage': ('mainEntity',),
            'Organization': ('name', 'url', 'subOrganization')}
DESC_MAX = 500
PLAIN = {
    'schema_hotel_missing': 'No Hotel structured data on the hotel\'s home page',
    'schema_hotel_incomplete': 'Hotel structured data is missing details',  # only the missing ones are added
    'schema_hotel_mismatch': 'Structured data differs from the Business Profile',
    'schema_room_missing': 'No HotelRoom structured data on a room page',
    'schema_restaurant_missing': 'No Restaurant structured data on a restaurant page',
    'schema_faq_missing': 'FAQ shown without FAQPage structured data',
    'schema_breadcrumb_missing': 'No breadcrumb structured data',
    'schema_org_missing': 'Group home page does not list the hotels in structured data',
    'schema_language_differs': 'Hotel facts in structured data differ between languages',
    'schema_inlanguage_wrong': 'Structured data says another language'}
RULES = ('The code has built the structured data from confirmed facts (worklist "suggested"). Do not add facts. '
         'For each finding write {"finding": <id>, "description": "...", "why": "..."}: one or two plain sentences '
         'in the page\'s language, written natively, that say what the hotel, room or restaurant is, using only '
         'what the page or the Business Profile says (no prices, no "best", no dates), at most 500 characters. '
         'For an FAQ finding add "faq": [{"q": "...", "a": "..."}] copying the questions and answers shown on the '
         'page word for word (at most 15). Settings (breadcrumbs, language) and facts that differ need no text: '
         '{"finding": <id>, "accept": true, "why": "..."}. Leave a finding as it is with {"finding": <id>, "skip": '
         'true, "reason": "..."}.')

# ---------------------------------------------------------------- facts the JSON-LD is built from

TIME = r'(\d{1,2}[:.]\d{2}\s*(?:[ap]\.?m\.?)?|\d{1,2}\s*[ap]\.?m\.?|noon|midday)'
CHECKIN = re.compile(r'check[\s-]?in[^.\n]{0,25}?' + TIME, re.I)
CHECKOUT = re.compile(r'check[\s-]?out[^.\n]{0,25}?' + TIME, re.I)
STARS = re.compile(r'\b([1-5])[\s-]?(?:star|\*)', re.I)


def _time24(t):
    t = t.lower().replace('.', ':').replace(' ', '')
    if t in ('noon', 'midday'):
        return '12:00'
    m = re.match(r'(\d{1,2})(?::(\d{2}))?(am|pm|a:m:|p:m:)?', t)
    if not m:
        return ''
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or '')
    if ap.startswith('p') and h < 12:
        h += 12
    if ap.startswith('a') and h == 12:
        h = 0
    return f'{h:02d}:{mi:02d}' if h < 24 and mi < 60 else ''


def hotel_facts(page):
    """{checkinTime, checkoutTime, starRating} from confirmed hotel facts only."""
    out = {}
    text = ' \n '.join(page.get('facts') or [])
    for key_, rx in (('checkinTime', CHECKIN), ('checkoutTime', CHECKOUT)):
        m = rx.search(text)
        if m and _time24(m.group(1)):
            out[key_] = _time24(m.group(1))
    m = STARS.search(text)
    if m:
        out['starRating'] = {'@type': 'Rating', 'ratingValue': m.group(1)}
    return out


def address(listing):
    a = (listing or {}).get('storefrontAddress') or {}
    if not a.get('addressLines') and not a.get('locality'):
        return None
    out = {'@type': 'PostalAddress', 'streetAddress': ', '.join(a.get('addressLines') or []),
           'addressLocality': a.get('locality', ''), 'addressRegion': a.get('administrativeArea', ''),
           'postalCode': a.get('postalCode', ''), 'addressCountry': a.get('regionCode', '')}
    return {k: v for k, v in out.items() if v}


def phone(listing):
    return ((listing or {}).get('phoneNumbers') or {}).get('primaryPhone', '')


def _image(rec):
    og = (rec or {}).get('og_tags') or {}
    return og.get('image') or ''


def _types(rec):
    return {t for ts, _ in common.nodes((rec or {}).get('json_ld') or []) for t in ts}


def _node(rec, wanted):
    for ts, n in common.nodes((rec or {}).get('json_ld') or []):
        if ts & wanted:
            return n
    return None


def _home(reg, slug, lang):
    """The hotel's (or group's) home page URL in a language, from site.json paths."""
    site = (reg.get('group') or {}).get('site', '').rstrip('/')
    if slug == 'group':
        pref = next((l['prefix'] for l in reg['languages']['list'] if l['code'] == lang), '/')
        return site + pref
    h = common.hotels(reg).get(slug) or {}
    ps = (h.get('paths') or {}).get(lang) or []
    return site + ps[0] if ps else ''


def hotel_id(reg, slug, lang):
    return _home(reg, slug, lang) + '#hotel'


def build_hotel(page, rec, listing, reg, existing=None, main_rec=None, missing=None):
    """The Hotel node from the Business Profile, confirmed facts and the crawl; None when name/address/phone are
    unknown. With an existing node (the SEO plugin's), only what it lacks is added, under its @id, with the
    values it already shows kept as they are, so Google reads one hotel with no conflicting values."""
    main_node = _node(main_rec, PROPERTY) if main_rec is not rec else None
    pf = phone(listing)
    tel = next((n.get('telephone') for r in (rec, main_rec) for _, n in common.nodes((r or {}).get('json_ld') or [])
                if isinstance(n.get('telephone'), str) and common.same_phone(n['telephone'], pf)), '') or         common.intl_phone(pf, ((listing or {}).get('storefrontAddress') or {}).get('regionCode', ''))
    adr = address(listing)
    if not adr or not tel:
        return None
    full = {'@context': 'https://schema.org', '@type': 'Hotel',
            '@id': (existing or {}).get('@id') or (main_node or {}).get('@id') or
            hotel_id(reg, page['hotel'], page['lang']),
            'name': listing.get('title') or page.get('hotel_name'), 'url': page['url'], 'address': adr,
            'telephone': tel}
    img = _image(rec)
    if img:
        full['image'] = img
    ll = listing.get('latlng') or {}
    if ll.get('latitude') is not None:
        full['geo'] = {'@type': 'GeoCoordinates', 'latitude': ll['latitude'], 'longitude': ll['longitude']}
    maps = (listing.get('metadata') or {}).get('mapsUri')
    if maps:
        full['sameAs'] = [maps]
    full.update(hotel_facts(page))
    base = existing or main_node
    if not base:
        return full
    # the facts the site already prints for this hotel (this page's block, else the main-language page's) win,
    # so every language says the same thing and nothing conflicts with the SEO plugin's own block
    for k in ('name', 'address', 'telephone', 'geo', 'checkinTime', 'checkoutTime', 'starRating'):
        if base.get(k) not in (None, '', [], {}):
            full[k] = base[k]
    if not existing:
        return full
    out = {'@context': 'https://schema.org', '@type': 'Hotel', '@id': full['@id']}
    for k in REQUIRED['Hotel']:
        out[k] = existing.get(k) if existing.get(k) not in (None, '', [], {}) else full.get(k)
    for k in missing or ():
        if k in full:
            out[k] = full[k]
    return out


def site_hotel_id(recs, pages, reg, slug, lang):
    """The @id of the Hotel node the site already prints for this hotel: on its home page in this language, else in
    the main language, else the one existing room blocks point to; hotel_id() only when the site has none. A room
    block must point to a node that exists, or Google cannot join room and hotel."""
    default = common.lang_of(reg)
    for u in (_home(reg, slug, lang), _home(reg, slug, default)):
        n = _node(recs.get(u), PROPERTY)
        if n and isinstance(n.get('@id'), str) and n['@id']:
            return n['@id']
    for p in pages:
        if p.get('hotel') != slug:
            continue
        for ts, n in common.nodes((recs.get(p['url']) or {}).get('json_ld') or []):
            if ts & ROOM:
                ref = n.get('containedInPlace') or n.get('isPartOf')
                if isinstance(ref, dict) and isinstance(ref.get('@id'), str) and ref['@id']:
                    return ref['@id']
    return hotel_id(reg, slug, lang)


def build(f, page, rec, listing, reg, main_rec=None, hid_ref='', room_rec=None):
    """The node a finding's fix prints (description added from the draft), or None. hid_ref: the @id of the hotel
    node the site prints (site_hotel_id); room_rec: the main-language version of a room page, whose HotelRoom facts
    (occupancy, floor size, bed) are copied."""
    code = f['code']
    hid = {'@id': hid_ref or hotel_id(reg, page['hotel'], page['lang'])}
    if code in ('schema_hotel_missing', 'schema_hotel_incomplete'):
        return build_hotel(page, rec, listing, reg, _node(rec, PROPERTY), main_rec, f.get('missing'))
    name = (rec or {}).get('h1') or page.get('h1') or ''
    if isinstance(name, list):
        name = name[0] if name else ''
    if code == 'schema_room_missing':
        n = {'@context': 'https://schema.org', '@type': 'HotelRoom', 'name': name, 'url': page['url'],
             'containedInPlace': hid}
        main_room = _node(room_rec, ROOM)
        for k in ('occupancy', 'floorSize', 'bed', 'numberOfBedrooms', 'amenityFeature'):
            if main_room and main_room.get(k) not in (None, '', [], {}):
                n[k] = main_room[k]
    elif code == 'schema_restaurant_missing':
        adr = address(listing)
        if not adr:
            return None
        n = {'@context': 'https://schema.org', '@type': 'Restaurant', 'name': name, 'url': page['url'],
             'address': adr, 'containedInPlace': hid}
    elif code == 'schema_faq_missing':
        n = {'@context': 'https://schema.org', '@type': 'FAQPage', 'url': page['url'], 'mainEntity': []}
    elif code == 'schema_org_missing':
        subs = [{'@type': 'Hotel', '@id': hotel_id(reg, h['slug'], page['lang']), 'name': h['name'],
                 'url': _home(reg, h['slug'], page['lang'])} for h in reg['hotels']
                if _home(reg, h['slug'], page['lang'])]
        n = {'@context': 'https://schema.org', '@type': 'Organization', '@id': page['url'] + '#organization',
             'name': (reg.get('group') or {}).get('name') or page.get('hotel_name'), 'url': page['url'],
             'subOrganization': subs}
    else:
        return None
    img = _image(rec)
    if img and code != 'schema_faq_missing':
        n['image'] = img
    return n


def check_ld(n):
    """Problems a JSON-LD node has: required properties per type, an @context, valid JSON."""
    out = []
    try:
        json.loads(json.dumps(n))
    except (TypeError, ValueError):
        return ['not valid JSON']
    if n.get('@context') != 'https://schema.org':
        out.append('@context must be https://schema.org')
    t = n.get('@type')
    for prop in REQUIRED.get('Hotel' if t in PROPERTY else t, ()):
        if n.get(prop) in (None, '', [], {}):
            out.append(f'{t} needs {prop}')
    for q in n.get('mainEntity') or [] if t == 'FAQPage' else []:
        if not (q.get('name') and (q.get('acceptedAnswer') or {}).get('text')):
            out.append('every FAQ question needs a name and an answer')
    if facts.MARK.search(json.dumps(n, ensure_ascii=False)):
        out.append('[CONFIRM] cannot go in structured data: leave an unknown fact out')
    return out


def script(n):
    """The block as a script tag. <, > and & are escaped inside the JSON (still valid JSON), so text copied from a
    page (an FAQ answer, a description) can never close the tag or open another one."""
    body = json.dumps(n, ensure_ascii=False, indent=1)
    body = body.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return '<script type="application/ld+json">' + body + '</script>'


# ---------------------------------------------------------------- check

ARTICLE_TYPES = {'blog', 'post', 'article', 'news', 'blog-post'}


def _faq_shown(rec, page):
    """An FAQ page, or three or more question headings on a page that is not an article (a blog post's headings
    phrased as questions are its sections, not an FAQ)."""
    if page['page_type'] == 'faq':
        return True
    if page['page_type'] in ARTICLE_TYPES or '/blog/' in languages.path_of(page['url']):
        return False
    hs = list((rec or {}).get('h2') or []) + list((rec or {}).get('h3') or [])
    return sum(1 for h in hs if str(h).strip().endswith(('?', '؟'))) >= 3


def _depth(url):
    return len([x for x in languages.path_of(url).strip('/').split('/') if x])


def check(ctx):
    reg = ctx.reg
    common.share_types(ctx.pages, common.lang_of(reg))
    recs, _ = common.crawl(ctx.domain)
    found = []
    listings = {}
    dining_root = {}
    for p in ctx.pages:
        if p['page_type'] == 'dining':
            k = (p['hotel'], p['lang'])
            dining_root[k] = min(dining_root.get(k, 99), _depth(p['url']))
    by_cluster_hotel = {}
    for p in ctx.pages:
        rec = recs.get(p['url']) or {}
        types = _types(rec)
        slug = p['hotel']
        if slug not in listings:
            listings[slug] = common.profile(ctx.domain, slug) if slug != 'group' else {}
        listing = listings[slug]
        is_home = p['page_type'] == 'home'
        if is_home and slug != 'group':
            node = _node(rec, PROPERTY)
            if not node:
                found.append(common.finding('schema_hotel_missing', p, 'no Hotel or LodgingBusiness node on the page',
                                            fix='schema'))
            else:
                miss = [k for k in REQUIRED['Hotel'] if node.get(k) in (None, '', [], {})]
                extra = [k for k in ('image', 'geo', 'checkinTime', 'checkoutTime', 'starRating', 'sameAs') if not node.get(k)]
                known = set(hotel_facts(p)) | ({'image'} if _image(rec) else set()) | ({'geo'} if (listing.get('latlng') or {}) else set()) | \
                    ({'sameAs'} if (listing.get('metadata') or {}).get('mapsUri') else set())
                worth = [k for k in extra if k in known]
                if miss or worth:
                    found.append(common.finding('schema_hotel_incomplete', p, 'missing ' + ', '.join(miss + worth),
                                                fix='schema', extra={'missing': miss + worth}))
                diffs = []
                if listing:
                    if listing.get('title') and kr.norm(str(node.get('name', ''))) != kr.norm(listing['title']):
                        diffs.append(f'name "{node.get("name", "")}" (profile: "{listing["title"]}")')
                    tel = str(node.get('telephone') or '')
                    if tel and phone(listing) and not common.same_phone(tel, phone(listing)):
                        diffs.append(f'phone "{tel}" (profile: "{phone(listing)}")')
                if diffs:
                    found.append(common.finding(
                        'schema_hotel_mismatch', p, '; '.join(diffs), fix='manual',
                        manual=('the SEO plugin prints this Hotel block: correct it where it is set (Rank Math: '
                                'Titles & Meta > Local SEO, or the Schema tab of the page), so it matches the Business '
                                'Profile')))
                if node.get('telephone') or node.get('address'):
                    by_cluster_hotel.setdefault((p['cluster'], slug), []).append(
                        (p, str(node.get('telephone') or ''), json.dumps(node.get('address'), sort_keys=True,
                                                                         ensure_ascii=False)))
        if is_home and slug == 'group' and reg.get('type') == 'group':
            org = _node(rec, {'Organization', 'Corporation'})
            if not org or not org.get('subOrganization'):
                found.append(common.finding('schema_org_missing', p, 'no Organization listing the hotels',
                                            fix='schema'))
        if p['page_type'] == 'room' and not types & ROOM:
            found.append(common.finding('schema_room_missing', p, 'no HotelRoom node', fix='schema'))
        if p['page_type'] == 'dining' and _depth(p['url']) > dining_root.get((slug, p['lang']), 99) \
                and not types & {'Restaurant', 'FoodEstablishment', 'BarOrPub'}:
            found.append(common.finding('schema_restaurant_missing', p, 'no Restaurant node', fix='schema'))
        if _faq_shown(rec, p) and 'FAQPage' not in types:
            found.append(common.finding('schema_faq_missing', p, 'questions shown, no FAQPage node', fix='schema'))
        if not is_home and 'BreadcrumbList' not in types:
            found.append(common.finding(
                'schema_breadcrumb_missing', p, 'no BreadcrumbList node', fix='manual',
                manual=('turn on breadcrumbs in the SEO plugin (Rank Math: General Settings > Breadcrumbs; Yoast: '
                        'Settings > Advanced > Breadcrumbs), which adds the structured data on every page')))
        for ts, n in common.nodes(rec.get('json_ld') or []):
            il = n.get('inLanguage')
            if isinstance(il, str) and il and languages.norm(il) != p['lang'] and ts & {'WebPage', 'WebSite'}:
                found.append(common.finding(
                    'schema_inlanguage_wrong', p, f'inLanguage "{il}" on a {common.lname(p["lang"])} page',
                    fix='manual', manual=('the SEO plugin takes the language from the language plugin: check that '
                                          'this page is assigned to the right language in Polylang / WPML'),
                    key_parts=(il,)))
                break
    for (cl, slug), rows in by_cluster_hotel.items():
        tels = [t for _, t, _ in rows if t]
        adrs = {a for _, _, a in rows if a != 'null'}
        if any(not common.same_phone(a, b) for a in tels for b in tels) or len(adrs) > 1:
            for p, *_ in rows:
                found.append(common.finding(
                    'schema_language_differs', p, 'phone or address in the structured data is not the same in '
                    'every language', fix='manual',
                    manual='set the same phone and address on every language version, where the SEO plugin\'s '
                           'Hotel block is set for this page'))
    for f in found:
        p = next(x for x in ctx.pages if x['url'] == f['url'])
        main_rec = recs.get(_home(reg, p['hotel'], common.lang_of(reg)))
        twin = next((x for x in ctx.pages if x.get('cluster') == p.get('cluster') and x['lang'] == common.lang_of(reg)
                     and x['url'] != p['url']), None) if p.get('cluster') else None
        node = build(f, p, recs.get(p['url']), listings.get(p['hotel']) or {}, reg, main_rec,
                     site_hotel_id(recs, ctx.pages, reg, p['hotel'], p['lang']),
                     recs.get(twin['url']) if twin else None)             if f['fix'] == 'schema' else None
        f['suggested'] = node
        if f['fix'] == 'schema' and node is None:
            f['fix'] = 'manual'
            f['manual'] = ('the hotel\'s address or phone is not known yet: run /hotel-seo-lite gbp optimize check '
                           'to read the Business Profile first')
        f['hotel_name'] = p.get('hotel_name')
        f['facts_known'] = sorted(hotel_facts(p))
    return {'pages': common.to_pages(ctx.pages, found, PLAIN), 'missing_translations': []}


def worklist(chk):
    return common.worklist(chk, PLAIN)


# ---------------------------------------------------------------- drafts

def _final(d, f):
    """The node to print: the suggestion plus the draft's description / FAQ."""
    n = json.loads(json.dumps(f.get('suggested') or {}))
    if not n:
        return None
    if d.get('description') and n.get('@type') != 'FAQPage':
        n['description'] = re.sub(r'\s+', ' ', str(d['description'])).strip()
    if n.get('@type') == 'FAQPage':
        n['mainEntity'] = [{'@type': 'Question', 'name': str(x.get('q', '')).strip(),
                            'acceptedAnswer': {'@type': 'Answer', 'text': str(x.get('a', '')).strip()}}
                           for x in d.get('faq') or []]
    return n


def check_one(d, f, ctx):
    errs, warns = [], []
    if f['fix'] == 'manual':
        return ['this finding is a Chrome task: send {"finding": ..., "accept": true}'], []
    n = _final(d, f)
    if n is None:
        return ['nothing to build for this finding'], []
    desc = str(d.get('description') or '')
    if n['@type'] != 'FAQPage':
        if not desc.strip():
            errs.append('write a description in the page\'s language')
        if len(desc) > DESC_MAX:
            errs.append(f'description over {DESC_MAX} characters ({len(desc)})')
        why = common.script_ok(desc, f['lang'], [n.get('name', '')])
        if why:
            errs.append('description: ' + why)
        errs += common.lint(desc, 'description')
        errs += [f'description: {x}' for x in claims(desc, ctx.corpus, facts.norm(' '.join(
            (ctx.pages[0].get('facts') if ctx.pages else []) or [])))]
    else:
        qa = d.get('faq') or []
        if not qa:
            errs.append('copy the questions and answers shown on the page into "faq"')
        if len(qa) > 15:
            errs.append('at most 15 questions')
        from .. import verify
        shown = kr.norm(common.parse(common.page_html(ctx.domain, f['url'], verify.fetch))['text'])
        for x in qa:
            if shown and kr.norm(x.get('q', '')) not in shown:
                errs.append(f'question not on the page word for word: "{str(x.get("q", ""))[:60]}"')
            if shown and kr.norm(str(x.get('a', ''))[:60]) not in shown:
                warns.append(f'answer not found on the page word for word: "{str(x.get("a", ""))[:40]}"')
    errs += check_ld(n)
    return errs, warns


def build_items(d, f, ctx):
    caps = ctx.caps
    if f['fix'] == 'manual':
        return [common.item(f, 'manual', '', f.get('manual') or f['detail'], d.get('why', ''), caps)]
    n = _final(d, f)
    code = script(n)
    title = f"MetaHotels {n['@type']} {languages.path_of(f['url'])}"
    return [common.item(f, 'schema', '', code, d.get('why', ''), caps,
                        checks={'title': title, 'type': n['@type']})]


def validate(drafts, chk, ctx):
    return common.validate(drafts, chk, ctx, check_one)


def to_items(drafts, chk, ctx):
    return common.to_items(drafts, chk, ctx, build_items)


def _method(chk, c):
    c['method'] = [
        f"Checked the structured data (JSON-LD) on {len(chk['pages'])} pages on {kr.day_text(chk['generated_on'])}, "
        'as the crawl read it.',
        'Hotel name, address, phone and map position come from the Business Profile; check-in and check-out times '
        'and the star rating only from confirmed hotel facts. Anything not known is left out.',
        'Each block is checked for the properties Google needs before it is proposed.',
        'Each block is added to its own page only, as a separate snippet, so it can be switched off on its own.',
        'Breadcrumbs and page languages are settings of the SEO and language plugins: Chrome tasks.']
    return c['method']


register(Activity(
    name=NAME, label='Structured data (schema)', operations=('write_schema',), needs_keywords=False, check=check,
    worklist=worklist, validate=validate, to_items=to_items, rules=RULES, fields=('schema',), plain=PLAIN,
    status_label='Structured data problems', unit='page', **common.hooks(),
    doc={**common.DOC, 'method': _method,
         'changes_why': 'Each block is one page, every language side by side. The structured data itself is in the '
                        'spreadsheet, ready to check.'}))
