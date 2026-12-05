"""/hotel-seo-lite gbp optimize: a scorecard per hotel's Business Profile, a proposal Claude drafts from it, and a check
after Google has had the change for a day and a week.

  check(domain, hotel)           read only: fresh data from Google (listing, Google-updated fields, attributes, hotel
                                 amenities, photos, posts, reviews, 24 months of performance, search terms) and the site
                                 (crawl, keyword map, confirmed facts); one scorecard per hotel, 10 areas, each ok /
                                 improve / problem / not checked with the reason in plain words
  worklist(domain, slug)         what Claude needs to draft: current values, keywords, facts, the UTM-tagged website
                                 link, the booking engine, photo candidates from the hotel's own pages, post pages
  photo(domain, slug, url)       download one candidate photo (own site only) for Claude to look at; recorded, and only
                                 looked-at photos can be proposed
  save_draft(domain, slug, d)    validate Claude's draft (description, website, attributes, categories, lodging,
                                 special hours, photos, a 4-week post plan, manual tasks)
  propose(domain, slug)          one signed gbp_write change file (nothing sent) + the "Business Profile Proposal" PDF
                                 and XLSX; the post plan is stored, each week's post is its own proposal (propose_post)
  verify(domain, slug, change)   read the profile back (next day, then after 7 days): live, waiting for Google's review,
                                 overridden by Google or rejected

Files: <hotel dir>/gbp/optimize/<date>/ (check.json, draft.json, photos.json, post-plan.json, the change files and the
documents); for a group, a summary of every hotel's scorecard in <domain>/gbp/<date>/.

Locked fields (name, address, primary category) are never proposed here: they go into the document as manual tasks.
Sending is always gbp_write.apply, after the user approves that change id in a later message.
"""
import base64
import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from . import copylint, gbp, gbp_lodging, gbp_media, gbp_write, group, paths
from . import keyword_research as kr
from . import languages as lng
from .gbp import GbpError

ACCOUNT_EMAIL = 'metahotels.m@gmail.com'          # the Google account that manages the hotels' profiles
UTM = (('utm_source', 'google'), ('utm_medium', 'organic'), ('utm_campaign', 'gbp'))
DESC_MAX = 750
DESC_SHORT = 250
KEYWORD_MAX_USES = 2
PIN_KM_IMPROVE, PIN_KM_PROBLEM = 0.2, 0.5
PHOTO_MIN_PER_CAT = 10
PHOTO_FRESH_MONTHS = 6
POST_MAX_DAYS = 30
POST_WEEKS = 4
PHOTO_MIN_PX = 250                                 # Google: at least 250 x 250 px, 10 KB to 5 MB, JPG or PNG
PHOTO_MIN_BYTES, PHOTO_MAX_BYTES = 10_000, 5_000_000
MAX_ADDITIONAL_CATEGORIES = 9
AREAS = (('core', 'Core info'), ('categories', 'Categories'), ('description', 'Description'),
         ('lodging', 'Amenities and policies'), ('attributes', 'Attributes'), ('photos', 'Photos'),
         ('posts', 'Posts'), ('reviews', 'Reviews'), ('performance', 'Performance'),
         ('consistency', 'Consistency with the website'))
RANK = {'ok': 0, 'not checked': 1, 'improve': 2, 'problem': 3}
LOCKED = {'title': 'Business name', 'address': 'Address', 'primary_category': 'Primary category'}
LOCKED_RISK = ('may trigger re-verification (or a suspension); change it by hand in the Business Profile, only when '
               'the signage, website and documents all show the new value')
LODGING_CATEGORY = re.compile(r'hotel|resort|inn\b|lodging|motel|hostel|apartment|guest ?house|chalet|villa|'
                              r'bed (?:and|&) breakfast', re.I)
# off-site booking engines the hotel's pages link to (OTAs are not booking engines)
BOOKING_HOST = re.compile(r'mirai|synxis|simplebooking|cloudbeds|travelclick|ihotelier|siteminder|thebookingbutton|'
                          r'bookassist|hotelrunner|roiback|dingus|avvio|netaffinity|staah|omnibees|bookonline|'
                          r'webbooking|booking-?engine|reservations?\.|^book\.|^secure\.|^be\.', re.I)
OTA_HOST = re.compile(r'booking\.com|expedia|hotels\.com|agoda|trip\.com|tripadvisor|airbnb|trivago|kayak', re.I)
ACRONYMS = {'UAE', 'USA', 'UK', 'KSA', 'GCC', 'DWTC', 'JBR', 'JLT', 'DIFC', 'TV', 'BBQ', 'VIP', 'MICE', 'WIFI', 'WI-FI',
            'AC', 'ATM', 'DXB', 'AUH', 'HRG', 'SSH', 'EU', 'II', 'III', 'IV'}
SUGGESTED_CATEGORIES = (   # (Google category, page types on the site, words in confirmed facts)
    ('Spa', {'spa-wellness'}, re.compile(r'\bspa\b|سبا|спа', re.I)),
    ('Wedding venue', {'weddings'}, re.compile(r'\bwedding', re.I)),
    ('Conference center', {'meetings-events'}, re.compile(r'\b(?:conference|meeting room|ballroom|banquet)', re.I)),
    ('Restaurant', {'dining'}, re.compile(r'\brestaurant\b|مطعم|ресторан', re.I)),
)
PHOTO_TYPE = {'room': 'ROOMS', 'rooms': 'ROOMS', 'dining': 'FOOD_AND_DRINK', 'spa-wellness': 'COMMON_AREA',
              'facilities': 'COMMON_AREA', 'meetings-events': 'COMMON_AREA', 'weddings': 'COMMON_AREA',
              'home': 'EXTERIOR', 'gallery': 'ADDITIONAL', 'location': 'EXTERIOR'}
POST_TOPICS = ('room', 'dining', 'experience', 'local event')
POST_PAGES = {'room': ('room', 'rooms'), 'dining': ('dining',),
              'experience': ('spa-wellness', 'facilities', 'offers', 'gallery', 'home'),
              'local event': ('location', 'blog-post', 'blog-list', 'home', 'meetings-events')}
RULES = [
    'Facts only: hotel-facts.json (confirmed), the site, the booking engine. A [CONFIRM] fact is never sent.',
    f'description: at most {DESC_MAX} characters in the profile\'s language, written natively; what makes this hotel '
    f'specific and where it is; 1-2 of the top keywords, naturally (each at most {KEYWORD_MAX_USES} times); no links, '
    'prices, offers, words in capitals or keyword lists.',
    'website: the hotel\'s own page in the main language with the UTM tags (website_suggested is ready).',
    'attributes: only keys Google offers on the profile (attributes_offered) and only what is confirmed; '
    'url_reservations, where offered, = the hotel\'s booking engine (booking_engine).',
    'additional_categories: only outlets and services the hotel really has (a restaurant only when it has no '
    'profile of its own).',
    'lodging: true takes the confirmed-facts changes from the check (gbp_amenities); nothing else.',
    'photos: only photo_candidates from the hotel\'s own site, each looked at first with gbp_optimize_photo; give the '
    'category you saw (ROOMS, EXTERIOR, INTERIOR, COMMON_AREA, FOOD_AND_DRINK, COVER, PROFILE...).',
    f'posts: {POST_WEEKS} weeks, one post a week (room, dining, experience, local event), STANDARD or EVENT only, in '
    'the profile\'s language, 1-3 short sentences, a looked-at photo from the site and a LEARN_MORE or BOOK button to '
    'the matching page; no prices, deals, discounts or offers (Google\'s hotel posts policy).',
    'Never the business name, address or primary category: put them in "manual" with the reason.',
    'Every change has a "why" in plain words (it goes in the document).',
]


# ---------------------------------------------------------------- small helpers

def _today():
    return date.today()


def _json(path, data=None):
    if data is None:
        return json.loads(path.read_text(encoding='utf-8'))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
    return path


def _host(u):
    return lng.host_of(u) if u else ''


def _own(url, site_host):
    h = _host(url)
    return bool(h and site_host and (h == site_host or h.endswith('.' + site_host)))


def site_root(reg):
    site = (reg.get('group') or {}).get('site') or ''
    if site and not site.startswith('http'):
        site = 'https://' + site
    return site.rstrip('/')


def hotel_page(reg, h, lang=None):
    """The hotel's own page: its first path in lang (default: the main language)."""
    lang = lang or group.default_lang(reg)
    ps = h.get('paths') or {}
    p = (ps.get(lang) or group.default_paths(h, reg)) if isinstance(ps, dict) else group.default_paths(h, reg)
    return site_root(reg) + (p[0] if p else '/')


def utm_url(url, content=''):
    """url with utm_source=google&utm_medium=organic&utm_campaign=gbp (other query kept, old utm_ tags replaced)."""
    u = urlparse(url)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not k.lower().startswith('utm_')]
    q += list(UTM) + ([('utm_content', content)] if content else [])
    return urlunparse(u._replace(query=urlencode(q)))


def has_utm(url):
    q = dict(parse_qsl(urlparse(url or '').query))
    return all(q.get(k) == v for k, v in UTM)


def same_page(a, b):
    ua, ub = urlparse(a or ''), urlparse(b or '')
    norm = lambda p: (p or '/').rstrip('/') + '/'
    return _host(a) == _host(b) and norm(ua.path) == norm(ub.path)


def _norm(s):
    return re.sub(r'[^\w]+', ' ', str(s or '').lower()).strip()


def _months_ago(day, today):
    d = date.fromisoformat(day[:10])
    return (today.year - d.year) * 12 + today.month - d.month - (today.day < d.day)


def _worst(statuses):
    return max(statuses, key=lambda s: RANK[s]) if statuses else 'ok'


def _area(key, status, reason, details=None, **extra):
    return {'area': key, 'label': dict(AREAS)[key], 'status': status, 'reason': reason,
            'details': details or [], **extra}


# ---------------------------------------------------------------- scope

def managed_locations():
    """{"locations/<id>": account} for every profile the signed-in Google account manages."""
    return {loc['name']: acc for acc, loc in gbp._all_locations()}


def scope(domain, hotel=None, managed=None):
    """(registry, hotels with a profile, hotels without one + the fix). managed: managed_locations() to also catch a
    linked profile the account no longer manages."""
    reg = group.load(domain)
    if not reg:
        raise FileNotFoundError(f'no site.json in {paths.resolve(domain)}: run initiate-seo first')
    hs = [h for h in reg['hotels'] if not hotel or hotel in (h['slug'], h['name']) or
          str(hotel).lower() == h['name'].lower()]
    if hotel and not hs:
        raise LookupError(f'no hotel "{hotel}" (hotels: {", ".join(h["slug"] for h in reg["hotels"])})')
    linked, unlinked = [], []
    for h in hs:
        link = gbp.hotel_location(domain, h['slug'])
        loc = str(h.get('gbp_location') or link.get('location') or '').strip()
        if re.fullmatch(r'\d+', loc):
            loc = f'locations/{loc}'
        if not loc:
            unlinked.append({'slug': h['slug'], 'hotel': h['name'],
                             'fix': f'link it with gbp_link("{domain}", "{h["slug"]}", "<locations/id>") '
                                    '(gbp_locations lists the profiles)'})
            continue
        if managed is not None and loc not in managed:
            unlinked.append({'slug': h['slug'], 'hotel': h['name'], 'location': loc,
                             'fix': f'{loc} is not managed by {ACCOUNT_EMAIL}: ask the owner to add that account as a '
                                    'manager of the profile, then run gbp_link again'})
            continue
        acc = (managed or {}).get(loc) or (link.get('account') if link.get('location') == loc else '')
        linked.append(dict(h, location=loc, account=acc or ''))
    return reg, linked, unlinked


def run_dir(domain, slug, day=None, kind='optimize', reg=None):
    return group.hotel_dir(domain, slug, reg) / 'gbp' / kind / (day or _today().isoformat())


def current_run(domain, slug, kind='optimize', reg=None):
    root = group.hotel_dir(domain, slug, reg) / 'gbp' / kind
    runs = sorted((p for p in root.glob('20*') if (p / 'check.json').exists()), key=lambda p: p.name) \
        if root.exists() else []
    if not runs:
        raise FileNotFoundError(f'no gbp {kind} check for "{slug}" yet: run gbp_optimize_check first')
    return runs[-1]


# ---------------------------------------------------------------- site inputs

def _crawl(domain):
    c = group.latest_crawl(domain)
    if not c:
        return None, {}
    f = paths.resolve(c) / 'crawl.json'
    return c, (json.loads(f.read_text(encoding='utf-8')) if f.exists() else {})


def booking_engine(crawl_data, page_urls, site_host):
    """The booking engine the hotel's pages link to most (full URL, e.g. a Mirai link with the hotel's id), or ''."""
    hits = Counter()
    pages = set(page_urls)
    for l in crawl_data.get('links') or []:
        src, tgt = l.get('source_url') or '', l.get('target_url') or ''
        h = _host(tgt)
        if src in pages and h and h != site_host and not OTA_HOST.search(h) and \
                (BOOKING_HOST.search(h) or re.search(r'/(?:book|booking|reserv)', urlparse(tgt).path, re.I)):
            hits[tgt] += 1
    return hits.most_common(1)[0][0] if hits else ''


def _keywords(hdir, lang, limit=8):
    """Top keywords of the profile's language from keyword-map.csv: brand, landmark and feature first."""
    from .onpage.context import _map_rows
    rows = [r for r in _map_rows(hdir) if r.get('lang') == lang]
    order = {'brand': 0, 'landmark': 1, 'feature': 2, 'brand-intent': 3, 'room-offer': 4}
    rows.sort(key=lambda r: (order.get(r.get('type'), 9), -float(r.get('score') or 0)))
    seen, out = set(), []
    for r in rows:
        k = r['keyword'].strip()
        if k.lower() not in seen:
            seen.add(k.lower())
            out.append({'keyword': k, 'type': r.get('type', ''), 'volume': r.get('volume', ''),
                        'target_page': r.get('target_page', '')})
    return out[:limit], len(rows)


def _facts(domain, hdir):
    from .onpage.context import hotel_facts
    return hotel_facts(domain, hdir)


# ---------------------------------------------------------------- description

def validate_description(text, lang='en', keywords=(), hotel_name=''):
    """(problems, warnings) for a Business Profile description. Problems are what Google rejects or our rules forbid."""
    t = (text or '').strip()
    probs, warns = [], []
    if not t:
        return ['the description is empty'], []
    if len(t) > DESC_MAX:
        probs.append(f'{len(t)} characters; Google allows {DESC_MAX}')
    if re.search(r'https?://|\bwww\.|\b[\w-]+\.(?:com|net|org|ae|eg|info|hotel)\b', t, re.I):
        probs.append('a link: Google rejects descriptions with URLs')
    m = copylint.PRICE.search(t)
    if m:
        probs.append(f'a price ("{m.group(0).strip()}")')
    m = gbp_write.DEAL.search(t)
    if m:
        probs.append(f'an offer or deal ("{m.group(0).strip()}")')
    if re.search(r'\+?\d[\d\s()-]{7,}\d', t):
        probs.append('a phone number')
    caps = [w for w in re.findall(r'\b[A-Z][A-Z-]{2,}\b', t) if w.upper() not in ACRONYMS]
    if len(caps) >= 2 or (caps and len(caps[0]) >= 6):
        probs.append(f'words in capitals ({", ".join(caps[:4])})')
    if re.search(r'(?:^|[.:]\s*)(?:keywords?|tags?)\s*:', t, re.I) or \
            re.search(r'(?:[^,.;]{1,30},\s*){5,}', t) and not re.search(r'[.!?]', t[:120]):
        probs.append('reads like a keyword list')
    if '[CONFIRM' in t:
        probs.append('[CONFIRM] left in: only confirmed facts go to Google')
    want = _script_for(lang)
    got = kr.script_of(t)
    if want and got != want:
        probs.append(f'the profile is in {lng.NAMES.get(lang, lang)}; the description is not written in that script')
    used = []
    for k in keywords:
        kw = (k['keyword'] if isinstance(k, dict) else str(k)).strip()
        if len(kw) < 3:
            continue
        n = keyword_count(kw, t)
        if n > KEYWORD_MAX_USES:
            probs.append(f'"{kw}" is used {n} times (at most {KEYWORD_MAX_USES}: keyword stuffing)')
        if n:
            used.append(kw)
    if keywords and not used:
        warns.append('none of the top keywords is used; work in 1-2 of them naturally')
    if len(t) < DESC_SHORT:
        warns.append(f'only {len(t)} characters: there is room to say what makes the hotel specific')
    rep = copylint.report_units([{'kind': 'copy', 'text': t, 'where': 'description'}], hotel_name)
    probs += [p for p in rep['problems'] if 'price' not in p.lower()]
    warns += [w for w in rep['warnings'] if 'will date' not in w]
    return probs, warns


def keyword_count(kw, text):
    """How often a keyword is used, written naturally: its words in order with up to two small words between them
    ("beach hotel dubai" counts in "a beach hotel in Dubai")."""
    words = [re.escape(w) for w in re.findall(r'[^\W_]+', kw)]
    if not words:
        return 0
    rx = r'(?<!\w)' + r'(?:\W+(?:[^\W_]{1,4}\W+){0,2}?)'.join(words) + r'(?!\w)'
    return len(re.findall(rx, text, re.I))


def _script_for(lang):
    return {'ar': 'arabic', 'fa': 'arabic', 'ru': 'cyrillic', 'uk': 'cyrillic', 'bg': 'cyrillic', 'el': 'greek',
            'he': 'hebrew', 'zh': 'cjk', 'ja': 'cjk', 'ko': 'hangul'}.get(lang, 'latin' if lang else '')



# ---------------------------------------------------------------- reading Google

def gather(domain, reg, h, today=None):
    """Everything the scorecard needs for one hotel. Each Google section that fails is recorded, not fatal."""
    today = today or _today()
    name, account = h['location'], h.get('account') or ''
    if account:
        loc = gbp._get(f'{gbp.INFO}/{name}', {'readMask': gbp.READ_MASK})
        loc['name'] = loc.get('name') or name
    else:
        account, loc = gbp._find(name)
        name = loc['name']
    hdir = group.hotel_dir(domain, h['slug'], reg)
    out = {'location': name, 'account': account, 'loc': loc, 'errors': {}}

    def section(key, fn):
        try:
            out[key] = fn()
        except Exception as e:  # noqa: BLE001 - one missing section doesn't stop the scorecard
            out[key] = None
            out['errors'][key] = f'{type(e).__name__}: {str(e)[:300]}'

    section('google_updated', lambda: gbp._get(f'{gbp.INFO}/{name}:getGoogleUpdated', {'readMask': gbp.READ_MASK}))
    section('attributes', lambda: {a['name'].split('/')[-1]: a for a in
                                   gbp._get(f'{gbp.INFO}/{name}/attributes').get('attributes', [])})
    section('attribute_meta', lambda: {m['parent'].split('/')[-1]: {'displayName': m.get('displayName', ''),
                                                                    'valueType': m.get('valueType', '')}
                                       for m in gbp._get(f'{gbp.INFO}/attributes', {'parent': name, 'pageSize': 200}).get('attributeMetadata', [])})
    facts_file = hdir / 'hotel-facts.json'
    section('lodging', lambda: gbp_lodging._amenities(name, str(facts_file) if facts_file.exists() else ''))
    base = f'{gbp.V4}/{account}/{name}'
    section('photos_owner', lambda: gbp_media._list(f'{base}/media', 100)[0])
    section('photos_guest', lambda: gbp_media._list(f'{base}/media/customers', 200)[0])
    section('posts', lambda: list(gbp._pages(f'{base}/localPosts', 'localPosts', {'pageSize': 100})))
    section('reviews', lambda: {k: v for k, v in gbp._reviews(account, name, 300).items()})
    end = today - timedelta(days=3)
    start = (end.replace(day=1) - timedelta(days=31 * 23)).replace(day=1)
    section('performance', lambda: gbp._daily(name, start, end))
    kw_end = end.replace(day=1) - timedelta(days=1)
    kw_start = (kw_end - timedelta(days=88)).replace(day=1)
    section('search_terms', lambda: gbp._keywords(name, kw_start, kw_end))
    crawl, _ = _crawl(domain)
    section('compare', lambda: gbp._compare(loc, str(crawl) if crawl else '', hotel_page(reg, h)))
    section('geocode', lambda: _geocode_address(loc))
    if out['lodging']:
        out['lodging'].pop('lodging', None)
    return out


def _geocode_address(loc):
    """Where the profile's address geocodes (OpenStreetMap), to measure the pin against: only a precise match."""
    from . import geo
    a = loc.get('storefrontAddress') or {}
    q = ', '.join(x for x in (a.get('addressLines') or []) + [a.get('locality', ''), a.get('administrativeArea', ''),
                                                                a.get('regionCode', '')] if x)
    g = geo.geocode(q) if q else {}
    precise = {'hotel', 'house', 'building', 'resort', 'guest_house', 'apartments', 'commercial', 'attraction',
               'motel', 'hostel', 'residential', 'yes'}
    if not g.get('found') or str(g.get('type')) not in precise:
        return {'precise': False, 'query': q}
    return {'precise': True, 'lat': g['lat'], 'lon': g['lon'], 'query': q, 'display_name': g.get('display_name', '')}


# ---------------------------------------------------------------- the 10 areas

def area_core(data, ctx):
    loc, cmp_ = data['loc'], data.get('compare') or {}
    st, why, det = [], [], []
    title = loc.get('title', '')
    names = {ctx['hotel_name']} | {r.get('name') for r in ((cmp_.get('schema') or {}) if isinstance(cmp_.get('schema'), dict)
                                                         else {}).get('blocks', []) if r.get('name')}
    if title and not any(_norm(n) == _norm(title) for n in names if n):
        st.append('improve')
        why.append(f'the profile name "{title}" differs from the site ("{ctx["hotel_name"]}"): check the signage '
                   '(locked field: flagged, never changed here)')
        ctx.setdefault('manual', []).append({'what': 'Business name', 'now': title, 'suggested': ctx['hotel_name'],
                                             'why': 'differs from the website name', 'risk': LOCKED_RISK})
    ll = loc.get('latlng') or {}
    geo_ = data.get('geocode') or {}
    km = None
    schema_rows = ((cmp_.get('schema') or {}) if isinstance(cmp_.get('schema'), dict) else {}).get('blocks', [])
    kms = [r['geo_km_from_profile'] for r in schema_rows if r.get('geo_km_from_profile') is not None]
    if kms:
        km, src = max(kms), 'the site\'s schema coordinates'
    elif geo_.get('precise') and ll:
        km, src = gbp._km((geo_['lat'], geo_['lon']), (ll.get('latitude'), ll.get('longitude'))), 'the address (OpenStreetMap)'
    if km is not None:
        det.append(f'map pin is {km:.2f} km from {src}')
        if km > PIN_KM_PROBLEM:
            st.append('problem')
            why.append(f'the map pin is {km:.1f} km from {src}: move the pin in the profile (address edits are locked)')
        elif km > PIN_KM_IMPROVE:
            st.append('improve')
            why.append(f'the map pin is {km * 1000:.0f} m from {src}')
    else:
        det.append('pin distance not measured (no schema coordinates and the address did not geocode precisely)')
    phone = (loc.get('phoneNumbers') or {}).get('primaryPhone', '')
    diffs = ((cmp_.get('schema') or {}) if isinstance(cmp_.get('schema'), dict) else {}).get('differences', [])
    if not phone:
        st.append('problem')
        why.append('no phone number on the profile')
    for d in diffs:
        if d.startswith('phone:'):
            st.append('problem')
            why.append(d)
    w = loc.get('websiteUri', '')
    web = cmp_.get('website') or {}
    if not w:
        st.append('problem')
        why.append(f'no website link: use {ctx["website_suggested"]}')
    else:
        if not same_page(w, ctx['hotel_page']):
            group_home = ctx['group'] and urlparse(w).path.strip('/') == '' and _host(w) == ctx['site_host']
            st.append('problem' if group_home or _host(w) != ctx['site_host'] else 'improve')
            why.append(('the website link goes to the group home page, not this hotel\'s page' if group_home else
                        f'the website link goes to {w.split("?")[0]}, not the hotel\'s page {ctx["hotel_page"]}'))
        if not has_utm(w):
            st.append('improve')
            why.append('the website link has no UTM tags, so GA4 counts Business Profile visits as Google organic')
        if web.get('status') not in (None, 200):
            st.append('problem')
            why.append(f"the website link ends on {web.get('status') or web.get('error')}")
        elif web.get('redirects'):
            st.append('improve')
            why.append(f"the website link redirects to {web.get('final_url')}")
    status = _worst(st)
    return _area('core', status, '; '.join(why) or 'name, pin, phone and website link are right', det)


def area_categories(data, ctx):
    c = data['loc'].get('categories') or {}
    prim = (c.get('primaryCategory') or {}).get('displayName', '')
    extra = [x.get('displayName', '') for x in c.get('additionalCategories') or []]
    st, why, suggest = [], [], []
    if not prim:
        st.append('problem')
        why.append('no primary category')
    elif not LODGING_CATEGORY.search(prim):
        st.append('problem')
        why.append(f'the primary category is "{prim}", not a lodging category (locked: change by hand)')
        ctx.setdefault('manual', []).append({'what': 'Primary category', 'now': prim, 'suggested': 'Hotel',
                                             'why': 'not a lodging category', 'risk': LOCKED_RISK})
    have = {_norm(x) for x in extra}
    facts_text = ' '.join(ctx.get('facts') or [])
    for cat, ptypes, rx in SUGGESTED_CATEGORIES:
        on_site = bool(ptypes & ctx.get('page_types', set())) or bool(rx.search(facts_text))
        if not on_site or _norm(cat) in have:
            continue
        if cat == 'Restaurant' and ctx.get('outlet_profiles'):
            continue                                   # the outlet has its own profile
        suggest.append(cat)
    if suggest:
        st.append('improve')
        why.append(f'useful additional categories missing: {", ".join(suggest)} (the site shows them)')
    return _area('categories', _worst(st), '; '.join(why) or f'primary "{prim}"' + (f', plus {", ".join(extra)}' if extra else ''),
                 [f'primary: {prim or "none"}', f'additional: {", ".join(extra) or "none"}'], suggested=suggest)


def area_description(data, ctx):
    d = ((data['loc'].get('profile') or {}).get('description') or '').strip()
    lodging = LODGING_CATEGORY.search(((data['loc'].get('categories') or {}).get('primaryCategory') or {})
                                      .get('displayName', ''))
    if not d:
        return _area('description', 'improve',
                     'no description' + ('; Google writes the description on many hotel profiles and may refuse an '
                                         'owner\'s one: the proposal checks it with Google first' if lodging else ''))
    probs, warns = validate_description(d, ctx['profile_lang'], ctx.get('keywords') or [], ctx['hotel_name'])
    if probs:
        return _area('description', 'problem', 'the description breaks Google\'s rules: ' + '; '.join(probs), warns)
    if warns:
        return _area('description', 'improve', '; '.join(warns))
    return _area('description', 'ok', f'{len(d)} characters, uses the top keywords naturally')


def area_lodging(data, ctx):
    lod = data.get('lodging')
    if lod is None:
        return _area('lodging', 'not checked', 'hotel amenities could not be read: ' +
                     data['errors'].get('lodging', ''))
    st, why, det = [], [], []
    if not lod.get('has_lodging_data'):
        st.append('improve')
        why.append('no hotel amenities or policies on the profile')
    if lod.get('mismatches'):
        st.append('problem')
        why.append('the profile contradicts confirmed facts: ' + '; '.join(
            f"{m['label']} shows {m['gbp']}, facts say {m['confirmed']}" for m in lod['mismatches'][:6]))
    if lod.get('gaps'):
        st.append('improve')
        why.append(f"{len(lod['gaps'])} confirmed facts are not on the profile (" +
                   ', '.join(g['label'] for g in lod['gaps'][:6]) + ')')
    missing_times = [k for k in lod.get('key_fields_not_set') or [] if re.search(r'check-?(in|out)', k, re.I)]
    if missing_times:
        st.append('improve')
        why.append(f'{" and ".join(missing_times)} not set')
    changed = [g for g in lod.get('google_changed') or [] if '.' in g.get('field', '') and
               g.get('google_value') not in ('not set', g.get('profile_value'))]
    if changed:
        st.append('improve')
        why.append(f'Google added {len(changed)} field{"" if len(changed) == 1 else "s"} itself (accept or correct '
                   'them): ' + ', '.join(f"{g['label']} = {g['google_value']}" for g in changed[:6]) +
                   (', ...' if len(changed) > 6 else ''))
    if lod.get('conflicting_facts'):
        det.append('facts disagree with each other on: ' + ', '.join(c['label'] for c in lod['conflicting_facts']))
    det.append(f"{lod.get('fields_set', 0)} fields set")
    return _area('lodging', _worst(st), '; '.join(why) or 'amenities and policies match the confirmed facts', det,
                 ready_changes=(lod.get('changes') or {}).get('lodging') or {})


def _attr_value(a):
    if not a:
        return None
    return a.get('values') or [u.get('uri') for u in a.get('uriValues', [])] or \
        (a.get('repeatedEnumValue') or {}).get('setValues')


def area_attributes(data, ctx):
    cur, meta = data.get('attributes'), data.get('attribute_meta')
    if cur is None:
        return _area('attributes', 'not checked', 'attributes could not be read: ' + data['errors'].get('attributes', ''))
    if meta is None:
        return _area('attributes', 'not checked', 'the attributes Google offers for this profile could not be read: '
                     + data['errors'].get('attribute_meta', ''))
    st, why, det = [], [], []
    res = _attr_value(cur.get('url_reservations'))
    engine = ctx.get('booking_engine') or ''
    if 'url_reservations' not in meta and not res:
        det.append('Google offers no reservations link on this profile (hotel profiles get booking links from the '
                   "booking engine's free booking links connection to Google, not from an attribute)")
    if 'url_reservations' in meta or res:
        if not res:
            st.append('improve')
            why.append('no reservations link' + (f' (the booking engine is {_host(engine)})' if engine else ''))
        else:
            r = res[0] if isinstance(res, list) else res
            if OTA_HOST.search(_host(r)):
                st.append('problem')
                why.append(f'the reservations link goes to {_host(r)} (an OTA), not the hotel\'s booking engine')
            elif engine and _host(r) not in (_host(engine), ctx['site_host']):
                st.append('improve')
                why.append(f'the reservations link goes to {_host(r)}; the site books through {_host(engine)}')
            det.append(f'reservations link: {r}')
    if not engine:
        det.append('booking engine not found in the crawl\'s links')
    wifi = [k for k in meta if 'wi_fi' in k or 'wifi' in k]
    if wifi and not any(_attr_value(cur.get(k)) for k in wifi) and re.search(r'wi-?fi', ' '.join(ctx.get('facts') or []), re.I):
        st.append('improve')
        why.append('Wi-Fi is confirmed but not set as an attribute')
    access = [k for k in meta if 'wheelchair' in k]
    unset = [meta[k].get('displayName') or k for k in access if not _attr_value(cur.get(k))]
    if unset:
        st.append('improve')
        why.append(f'{len(unset)} accessibility attribute{"" if len(unset) == 1 else "s"} unanswered: ask the hotel ({", ".join(unset[:3])})')
    links = sorted(k for k in meta if k.startswith('url_') and k != 'url_reservations')
    det.append(f'{sum(1 for v in cur.values() if _attr_value(v))} attributes set of {len(meta)} Google offers')
    unset_links = [k[4:].replace('_', ' ') for k in links if not _attr_value(cur.get(k))]
    if unset_links:
        det.append('links not set (only when the hotel has that account): ' + ', '.join(unset_links))
    done = [x for x in ('reservations link' if res else '', 'social links' if any(_attr_value(cur.get(k)) for k in links)
                        else '') if x]
    return _area('attributes', _worst(st), '; '.join(why) or (' and '.join(done) + ' set' if done else
                 'nothing to fix among the attributes Google offers'), det)


def area_photos(data, ctx):
    owner, guests = data.get('photos_owner'), data.get('photos_guest')
    if owner is None:
        return _area('photos', 'not checked', 'photos could not be read: ' + data['errors'].get('photos_owner', ''))
    guests = guests or []
    today = ctx['today']
    s = gbp_media.summarise(owner, guests, today=today)
    by = {c['category']: c for c in s['by_category']}
    st, why = [], []
    for c, label in gbp_media.KEY_CATEGORIES.items():
        n = by.get(c, {}).get('owner', 0)
        if not n:
            st.append('problem')
            why.append(f'no owner photo of the {label}')
        elif c not in ('COVER', 'PROFILE') and n < PHOTO_MIN_PER_CAT:
            st.append('improve')
            why.append(f'{n} owner photo{"" if n == 1 else "s"} of the {label} (aim for {PHOTO_MIN_PER_CAT}+)')
    rooms_types = ctx.get('room_types') or 0
    if rooms_types and by.get('ROOMS', {}).get('owner', 0) < rooms_types:
        st.append('improve')
        why.append(f'{rooms_types} room types on the site, {by.get("ROOMS", {}).get("owner", 0)} room photos')
    newest = s.get('newest_owner_photo')
    if newest and _months_ago(newest, today) >= PHOTO_FRESH_MONTHS:
        st.append('improve')
        why.append(f'nothing new since {newest} (over {PHOTO_FRESH_MONTHS} months)')
    # a guest photo that is now the most viewed in a category
    top = {}
    for who, items in (('owner', owner), ('guest', guests)):
        for m in items:
            try:
                v = int((m.get('insights') or {}).get('viewCount') or 0)
            except ValueError:
                v = 0
            c = gbp_media._cat(m)
            if v and v > top.get(c, (0, ''))[0]:
                top[c] = (v, who)
    led = sorted(c for c, (v, who) in top.items() if who == 'guest')
    if led:
        st.append('improve')
        why.append(f'a guest photo is the most viewed in {", ".join(led)}: add better owner photos there')
    det = [f"{s['owner_photos']} owner, {s['guest_photos']} guest photos; newest owner photo {newest or 'none'}"]
    return _area('photos', _worst(st), '; '.join(why) or 'every key category has fresh owner photos', det,
                 by_category={c: by.get(c, {}).get('owner', 0) for c in gbp_media.KEY_CATEGORIES})


def area_posts(data, ctx):
    posts = data.get('posts')
    if posts is None:
        return _area('posts', 'not checked', 'posts could not be read: ' + data['errors'].get('posts', ''))
    if not posts:
        return _area('posts', 'improve', 'no posts: a short weekly update keeps the profile active')
    dates = sorted((p.get('createTime') or p.get('updateTime') or '')[:10] for p in posts)
    last = dates[-1]
    age = (ctx['today'] - date.fromisoformat(last)).days if last else None
    st, why = [], []
    if age is None or age > POST_MAX_DAYS:
        st.append('improve')
        why.append(f'the last post is {age} days old (over {POST_MAX_DAYS})')
    offers = [p for p in posts if p.get('topicType') == 'OFFER' and p.get('state') != 'REJECTED']
    if offers:
        st.append('problem')
        why.append(f'{len(offers)} Offer post(s): Google\'s policy doesn\'t allow offers on hotel profiles; delete them')
    rejected = [p for p in posts if p.get('state') == 'REJECTED']
    if rejected:
        st.append('improve')
        why.append(f'{len(rejected)} post(s) rejected by Google')
    return _area('posts', _worst(st), '; '.join(why) or f'last post {last}', [f'{len(posts)} posts, last {last}'],
                 last_post=last)


def area_reviews(data, ctx):
    r = data.get('reviews')
    if r is None:
        return _area('reviews', 'not checked', 'reviews could not be read: ' + data['errors'].get('reviews', ''))
    st, why = [], []
    avg = r.get('average_rating')
    if avg is not None and avg < 4.0:
        st.append('problem')
        why.append(f'rating {avg}')
    elif avg is not None and avg < 4.3:
        st.append('improve')
        why.append(f'rating {avg}')
    year_ago = (_today() - timedelta(days=365)).isoformat()
    allr = r.get('reviews') or []
    recent = [x for x in allr if (x.get('date') or '') >= year_ago]
    low = [x for x in allr if not x.get('replied') and (x.get('stars') or 5) <= 2]
    low_recent = [x for x in low if (x.get('date') or '') >= year_ago]
    if low_recent:
        st.append('problem')
        why.append(f'{len(low_recent)} unanswered 1-2 star review{"" if len(low_recent) == 1 else "s"} in the last 12 months')
    if len(low) > len(low_recent):
        st.append('improve')
        why.append(f'{len(low) - len(low_recent)} older unanswered 1-2 star review'
                   f'{"" if len(low) - len(low_recent) == 1 else "s"}')
    # reply rate and time over the last 12 months: an old backlog says little about how the hotel answers now
    rate = round(100 * sum(1 for x in recent if x.get('replied')) / len(recent), 1) if recent else r.get('reply_rate_pct')
    lags = sorted((date.fromisoformat(x['reply_date']) - date.fromisoformat(x['date'])).days for x in recent
                  if x.get('replied') and x.get('reply_date') and x.get('date'))
    median = lags[len(lags) // 2] if lags else (None if recent else r.get('median_reply_days'))
    old_open = sum(1 for x in allr if not x.get('replied') and (x.get('date') or '') < year_ago)
    span = 'in the last 12 months' if recent else 'of the reviews read'
    if rate is not None and rate < 50:
        st.append('problem')
        why.append(f'only {rate}% of reviews answered {span}')
    elif rate is not None and rate < 90:
        st.append('improve')
        why.append(f'{rate}% of reviews answered {span} (aim for all)')
    if (median or 0) > 3:
        st.append('improve')
        why.append(f"replies take {median} days (median, {span})")
    if not r.get('last_90_days'):
        st.append('improve')
        why.append('no new reviews in 90 days')
    det = [f"rating {avg}, {r.get('total')} reviews, {r.get('last_90_days')} in the last 90 days, "
           f"{len(recent)} in the last 12 months: reply rate {rate}%, median reply {median} days"]
    if old_open:
        det.append(f'{old_open} reviews older than 12 months were never answered (reply only to low-star ones)')
    return _area('reviews', _worst(st), '; '.join(why) or 'healthy: details in gbp reviews', det,
                 summary={'average_rating': avg, 'total': r.get('total'), 'last_90_days': r.get('last_90_days'),
                          'last_12_months': len(recent), 'reply_rate_pct': rate, 'median_reply_days': median,
                          'unanswered_low': len(low), 'unanswered_older': old_open})


PERF_KEYS = (('views_search', 'Searches'), ('views_maps', 'Map views'), ('calls', 'Calls'),
             ('website_clicks', 'Website clicks'), ('directions', 'Direction requests'),
             ('reserve_with_google_bookings', 'Reserve with Google bookings'))


def performance_trend(months):
    """Last 12 months vs the 12 before (as many as Google returned)."""
    months = sorted(months or [], key=lambda m: m['month'])
    cur, prev = months[-12:], months[:-12][-12:]
    rows = []
    for k, label in PERF_KEYS:
        a, b = sum(m.get(k) or 0 for m in cur), sum(m.get(k) or 0 for m in prev)
        rows.append({'metric': label, 'key': k, 'last_12': a, 'previous_12': b if prev else None,
                     'change_pct': round(100 * (a - b) / b, 1) if prev and b else None})
    return {'months_current': len(cur), 'months_previous': len(prev), 'rows': rows}


def search_terms_vs_map(terms, map_keywords):
    have = {kr.norm(k) for k in map_keywords}
    gbp_terms = [t for t in terms or [] if t.get('keyword')]
    names = {kr.norm(t['keyword']) for t in gbp_terms}
    not_targeted = [t['keyword'] for t in gbp_terms if kr.norm(t['keyword']) not in have][:15]
    not_found = [k for k in map_keywords if kr.norm(k) not in names][:15]
    return {'profile_terms_not_on_site': not_targeted, 'site_keywords_not_in_profile_terms': not_found}


def area_performance(data, ctx):
    months = data.get('performance')
    if months is None:
        return _area('performance', 'not checked', 'performance could not be read: ' +
                     data['errors'].get('performance', ''))
    tr = performance_trend(months)
    st, why = [], []
    views = [r for r in tr['rows'] if r['key'] in ('views_search', 'views_maps')]
    a, b = sum(r['last_12'] for r in views), sum(r['previous_12'] or 0 for r in views)
    if tr['months_previous'] and b:
        ch = round(100 * (a - b) / b, 1)
        if ch <= -20:
            st.append('problem')
        elif ch <= -5:
            st.append('improve')
        why.append(f'profile views {ch:+}% on the previous 12 months')
    else:
        why.append('fewer than 13 months of data: no comparison yet')
    clicks = next(r for r in tr['rows'] if r['key'] == 'website_clicks')
    if clicks['change_pct'] is not None and clicks['change_pct'] <= -20:
        st.append('improve')
        why.append(f"website clicks {clicks['change_pct']:+}%")
    terms = search_terms_vs_map(data.get('search_terms') or [], [k['keyword'] for k in ctx.get('all_keywords') or []])
    det = [f"{r['metric']}: {r['last_12']}" + (f" ({r['change_pct']:+}%)" if r['change_pct'] is not None else '')
           for r in tr['rows']]
    if ctx.get('all_keywords'):
        if terms['profile_terms_not_on_site']:
            det.append('people find the profile with terms the website doesn\'t target: '
                       + ', '.join(terms['profile_terms_not_on_site'][:8]))
        if terms['site_keywords_not_in_profile_terms']:
            det.append('site keywords that don\'t bring profile views: '
                       + ', '.join(terms['site_keywords_not_in_profile_terms'][:8]))
    else:
        det.append('no keyword map yet (run keywords): search terms not compared')
    det.append('"Booking clicks" in the API are Reserve with Google bookings only; hotel booking clicks are not '
               'reported by the API')
    return _area('performance', _worst(st or ['ok']), '; '.join(why), det, trend=tr, terms=terms)


def area_consistency(data, ctx):
    cmp_ = data.get('compare')
    if cmp_ is None:
        return _area('consistency', 'not checked', data['errors'].get('compare', 'not compared'))
    sch = cmp_.get('schema')
    if not isinstance(sch, dict):
        why = str(sch or '')
        if 'findings.json' in why or 'audit' in why:
            why = 'the latest crawl has no audit yet: run the site audit, then check again'
        return _area('consistency', 'not checked', why or 'no crawl to compare with')
    diffs = sch.get('differences') or []
    hours = data['loc'].get('regularHours')
    det = [] if hours else ['no opening hours on the profile (normal for a hotel open 24 hours if set as such)']
    if diffs:
        return _area('consistency', 'problem', '; '.join(diffs[:6]), det)
    return _area('consistency', 'ok', 'name, phone, city and pin match the website\'s schema', det)


AREA_FN = {'core': area_core, 'categories': area_categories, 'description': area_description,
           'lodging': area_lodging, 'attributes': area_attributes, 'photos': area_photos, 'posts': area_posts,
           'reviews': area_reviews, 'performance': area_performance, 'consistency': area_consistency}


def score(data, ctx):
    """The scorecard: one row per area, in order. ctx collects manual tasks (locked fields)."""
    rows = []
    for key, _ in AREAS:
        try:
            rows.append(AREA_FN[key](data, ctx))
        except Exception as e:  # noqa: BLE001 - one area failing shows as not checked
            rows.append(_area(key, 'not checked', f'{type(e).__name__}: {str(e)[:200]}'))
    return rows


# ---------------------------------------------------------------- check

def _context(domain, reg, h, data, crawl_data, today):
    hdir = group.hotel_dir(domain, h['slug'], reg)
    site_host = _host(site_root(reg))
    page = hotel_page(reg, h)
    crawl = group.latest_crawl(domain)
    prow = [r for r in (group.page_rows(crawl) if crawl else []) if r.get('hotel') == h['slug']]
    default = group.default_lang(reg)
    dpages = [r['url'] for r in prow if r.get('lang') == default] or \
        [u['url'] for u in crawl_data.get('urls') or [] if any(lng.path_of(u['url']).startswith(p)
                                                               for p in group.default_paths(h, reg))]
    profile_lang = (data['loc'].get('languageCode') or default or 'en').split('-')[0].lower()
    kws, _ = _keywords(hdir, profile_lang)
    from .onpage.context import _map_rows
    facts, facts_file = _facts(domain, hdir)
    return {'hotel_name': h['name'], 'slug': h['slug'], 'today': today, 'site_host': site_host, 'hotel_page': page,
            'website_suggested': utm_url(page), 'group': reg.get('type') == 'group', 'profile_lang': profile_lang,
            'keywords': kws, 'all_keywords': [{'keyword': r['keyword']} for r in _map_rows(hdir)
                                              if r.get('lang') == profile_lang],
            'facts': facts, 'facts_file': facts_file, 'page_types': {r.get('page_type') for r in prow},
            'room_types': sum(1 for r in prow if r.get('page_type') == 'room' and r.get('lang') == default),
            'booking_engine': booking_engine(crawl_data, dpages, site_host), 'outlet_profiles': h.get('outlets') or [],
            'pages': prow, 'manual': []}


def _slim(data):
    loc = data['loc']
    return {'location': data['location'], 'account': data['account'],
            'listing': {k: loc.get(k) for k in ('title', 'languageCode', 'websiteUri', 'phoneNumbers', 'categories',
                                                'storefrontAddress', 'latlng', 'regularHours', 'specialHours',
                                                'profile', 'metadata', 'openInfo')},
            'google_updated_mask': (data.get('google_updated') or {}).get('diffMask', ''),
            'attributes': {k: _attr_value(v) for k, v in (data.get('attributes') or {}).items()},
            'attributes_offered': sorted(data['attribute_meta']) if data.get('attribute_meta') is not None else None,
            'lodging': data.get('lodging'), 'errors': data['errors'],
            'photos': {'owner': len(data.get('photos_owner') or []), 'guest': len(data.get('photos_guest') or [])},
            'posts': [{k: p.get(k) for k in ('name', 'topicType', 'state', 'createTime', 'summary')}
                      for p in (data.get('posts') or [])[:20]],
            'search_terms': (data.get('search_terms') or [])[:60]}


def check_hotel(domain, reg, h, crawl_data=None, today=None, write=True):
    today = today or _today()
    data = gather(domain, reg, h, today)
    if crawl_data is None:
        _, crawl_data = _crawl(domain)
    ctx = _context(domain, reg, h, data, crawl_data, today)
    rows = score(data, ctx)
    out = {'hotel': h['name'], 'slug': h['slug'], 'location': data['location'], 'account': data['account'],
           'checked_on': today.isoformat(), 'profile_language': ctx['profile_lang'], 'hotel_page': ctx['hotel_page'],
           'website_suggested': ctx['website_suggested'], 'booking_engine': ctx['booking_engine'],
           'scorecard': rows, 'counts': dict(Counter(r['status'] for r in rows)), 'manual': ctx['manual'],
           'keywords': ctx['keywords'], 'data': _slim(data)}
    if write:
        d = run_dir(domain, h['slug'], today.isoformat(), reg=reg)
        _json(d / 'check.json', out)
        (d / 'scorecard.md').write_text(_scorecard_md(out), encoding='utf-8')
        out['file'] = str(d / 'check.json')
    return out


def _scorecard_md(c):
    L = [f"# Business Profile scorecard: {c['hotel']} ({c['checked_on']})", '', '| Area | Status | Why |', '|---|---|---|']
    L += [f"| {r['label']} | {r['status']} | {r['reason']} |" for r in c['scorecard']]
    return '\n'.join(L) + '\n'


def check(domain, hotel=None, today=None, render=True):
    """Scorecards for every hotel with a profile (or one hotel). Read only on Google's side."""
    ok, why = gbp.configured()
    if not ok:
        return {'checked': False, 'reason': why}
    today = today or _today()
    managed = managed_locations()
    reg, linked, unlinked = scope(domain, hotel, managed)
    _, crawl_data = _crawl(domain)
    cards, failed = [], []
    for h in linked:
        try:
            cards.append(check_hotel(domain, reg, h, crawl_data, today))
        except (GbpError, OSError, ValueError) as e:
            failed.append({'hotel': h['name'], 'why': str(e)[:300]})
    out = {'checked': True, 'hotels': [{'hotel': c['hotel'], 'slug': c['slug'], 'file': c.get('file'),
                                        **{r['area']: r['status'] for r in c['scorecard']}} for c in cards],
           'not_linked': unlinked, 'failed': failed}
    if render and reg.get('type') == 'group' and len(cards) > 1:
        out['group_summary'] = group_summary(domain, reg, cards, today)
    out['next'] = ('Show each scorecard (scorecard.md), then for a hotel to improve: gbp_optimize_worklist, look at '
                   'photos with gbp_optimize_photo, gbp_optimize_save_draft, gbp_optimize_propose.')
    return out


def group_summary(domain, reg, cards, today):
    from . import pdf
    from .onpage.document import _sheet
    from openpyxl import Workbook
    owner = reg['group'].get('name') or reg['hotels'][0]['name']
    cols = ['Hotel'] + [label for _, label in AREAS]
    rows = [[c['hotel']] + [r['status'] for r in c['scorecard']] for c in cards]
    why = [[c['hotel'], r['label'], r['status'], r['reason']] for c in cards for r in c['scorecard']
           if r['status'] in ('problem', 'improve')]
    doc = {'hotel': owner, 'title': 'Business Profile Summary', 'date': kr.day_text(today.isoformat()),
           'sections': [{'title': 'Every hotel\'s profile at a glance', 'why':
                         'ok: nothing to do. improve: worth doing. problem: costs visibility or breaks a Google rule. '
                         'not checked: Google did not return that part.',
                         'blocks': [{'table': {'columns': cols, 'rows': rows}}]},
                        {'title': 'What to fix', 'blocks': [{'table': {'columns': ['Hotel', 'Area', 'Status', 'Why'],
                                                                       'rows': why}}]}],
           'footer': 'Prepared by MetaHotels. Changes are proposed per hotel and sent only after approval.'}
    out = paths.resolve(domain) / 'gbp' / today.isoformat()
    base = re.sub(r'[<>:"/\\|?*]', '-', f'Business Profile Summary - {owner} - {today.isoformat()}')
    files = [pdf.render(doc, out, name=base + '.pdf')['file']]
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, 'Scorecards', cols, rows)
    _sheet(wb, 'What to fix', ['Hotel', 'Area', 'Status', 'Why'], why, {'Why': 100})
    wb.save(out / (base + '.xlsx'))
    return files + [str(out / (base + '.xlsx'))]


# ---------------------------------------------------------------- worklist and photos

# Images a reviews widget puts on the page (reviewer avatars, Google place photos saved by the plugin): guests' photos,
# never the hotel's to post.
WIDGET_IMG = re.compile(r'profile picture|place picture|avatar|reviewer|user photo', re.I)
WIDGET_FILE = re.compile(r'/ChIJ[\w-]{10,}|trustindex|/grw[-_]|google-?reviews?|/ti-', re.I)
GOOGLE_FORMATS = re.compile(r'\.(jpe?g|png)$', re.I)


def _photo_candidates(crawl_data, page_rows, slug, site_host, limit=40, other_formats=None):
    """Content photos on the hotel's pages, full size, JPG or PNG (what Google takes). other_formats: a list that
    collects the hotel's WebP / AVIF / GIF photos, which can't be sent as they are."""
    from .onpage.activities.alt_text import decorative, image_key
    ptype = {r['url']: r.get('page_type', '') for r in page_rows if r.get('hotel') == slug}
    seen, out = set(), []
    for u in crawl_data.get('urls') or []:
        if u['url'] not in ptype:
            continue
        for im in u.get('images') or []:
            src = im.get('src') or im.get('url') or ''
            if not src.startswith('http'):
                src = urlparse(u['url'])._replace(path=src if src.startswith('/') else '/' + src, query='').geturl() \
                    if src else ''
            if not src or not _own(src, site_host) or decorative(im, src, site_host):
                continue
            if WIDGET_IMG.search(im.get('alt') or '') or WIDGET_FILE.search(src):
                continue
            key = image_key(src)
            if key in seen:
                continue
            seen.add(key)
            if not GOOGLE_FORMATS.search(key):
                if other_formats is not None and re.search(r'\.(webp|avif|gif)$', key, re.I):
                    other_formats.append({'url': re.sub(r'-\d+x\d+(?=\.\w+$)', '', src.split('?')[0]),
                                          'page': u['url'], 'category_hint': PHOTO_TYPE.get(ptype[u['url']], 'ADDITIONAL')})
                continue
            full = re.sub(r'-\d+x\d+(?=\.(?:jpe?g|png)$)', '', src.split('?')[0], flags=re.I)
            out.append({'url': full, 'page': u['url'], 'page_type': ptype[u['url']],
                        'category_hint': PHOTO_TYPE.get(ptype[u['url']], 'ADDITIONAL'), 'alt': im.get('alt') or ''})
    order = {'ROOMS': 0, 'EXTERIOR': 1, 'FOOD_AND_DRINK': 2, 'COMMON_AREA': 3, 'ADDITIONAL': 4}
    out.sort(key=lambda x: order.get(x['category_hint'], 5))
    return out[:limit]


def _post_pages(page_rows, slug, lang):
    out = {}
    rows = [r for r in page_rows if r.get('hotel') == slug and r.get('lang') == lang
            and str(r.get('indexable')).lower() == 'true']
    for topic, types in POST_PAGES.items():
        out[topic] = [{'url': r['url'], 'page_type': r['page_type'], 'title': r.get('title', '')}
                      for t in types for r in rows if r.get('page_type') == t][:6]
    return out


def worklist(domain, slug):
    reg = group.load(domain)
    run = current_run(domain, slug, reg=reg)
    c = _json(run / 'check.json')
    h = next(x for x in reg['hotels'] if x['slug'] == slug)
    _, crawl_data = _crawl(domain)
    crawl = group.latest_crawl(domain)
    prow = group.page_rows(crawl) if crawl else []
    site_host = _host(site_root(reg))
    lodging_ready = next((r.get('ready_changes') for r in c['scorecard'] if r['area'] == 'lodging'), {}) or {}
    other = []
    cats = next((r.get('suggested') for r in c['scorecard'] if r['area'] == 'categories'), []) or []
    hdir = group.hotel_dir(domain, slug, reg)
    facts, _ = _facts(domain, hdir)
    listing = c['data']['listing']
    looked = _looked(run)
    return {
        'hotel': c['hotel'], 'slug': slug, 'check': str(run / 'check.json'), 'profile_language': c['profile_language'],
        'scorecard': [{k: r[k] for k in ('label', 'status', 'reason')} for r in c['scorecard']],
        'current': {'description': (listing.get('profile') or {}).get('description', ''),
                    'website': listing.get('websiteUri', ''), 'categories': listing.get('categories'),
                    'attributes': c['data'].get('attributes'), 'special_hours': listing.get('specialHours')},
        'website_suggested': c['website_suggested'], 'booking_engine': c['booking_engine'],
        'keywords': c['keywords'], 'facts': facts[:80], 'suggested_categories': cats,
        'lodging_ready': lodging_ready, 'manual_found': c.get('manual') or [],
        'attributes_offered': c.get('data', {}).get('attributes_offered'),
        'photo_counts': next((r.get('by_category') for r in c['scorecard'] if r['area'] == 'photos'), {}),
        'photo_candidates': [dict(p, looked=p['url'] in looked) for p in
                             _photo_candidates(crawl_data, prow, slug, site_host, other_formats=other)],
        'photos_in_other_formats': {
            'count': len(other), 'examples': other[:10],
            'manual_task': (f"{len(other)} of the hotel's photos on the site are WebP / AVIF only and Google takes JPG or "
                            "PNG: ask the web team for the JPG originals (then propose them), or upload them in the "
                            "Business Profile dashboard") if other else ''},
        'post_pages': _post_pages(prow, slug, c['profile_language']) if any(
            r.get('lang') == c['profile_language'] for r in prow) else _post_pages(prow, slug, group.default_lang(reg)),
        'post_weeks': post_weeks(_today()),
        'rules': RULES,
        'draft_format': {'description': '...', 'description_why': '...', 'website': c['website_suggested'],
                         'attributes': ({'url_reservations': c['booking_engine'] or 'https://...'}
                                        if 'url_reservations' in (c.get('data', {}).get('attributes_offered') or [])
                                        else {'<one of attributes_offered>': '<value the hotel confirmed>'}),
                         'additional_categories': cats, 'lodging': bool(lodging_ready),
                         'photos': [{'url': '<photo_candidates url>', 'category': 'ROOMS', 'why': '...'}],
                         'posts': [{'week': 1, 'topic': 'room', 'type': 'STANDARD', 'summary': '...',
                                    'button': 'LEARN_MORE', 'url': '<post_pages url>', 'photo_url': '<looked photo>',
                                    'language': c['profile_language']}],
                         'why': {'website': '...', 'attributes': '...'},
                         'manual': [{'what': '...', 'why': '...'}]},
        'next': 'Look at each photo you want to use (gbp_optimize_photo), then gbp_optimize_save_draft.',
    }


def post_weeks(today):
    """The Mondays of the next POST_WEEKS weeks."""
    first = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    return [(first + timedelta(weeks=i)).isoformat() for i in range(POST_WEEKS)]


def _looked(run):
    f = run / 'photos.json'
    return _json(f) if f.exists() else {}


def image_size(body):
    """(width, height) of a JPEG or PNG from its bytes, or (None, None)."""
    if body[:8] == b'\x89PNG\r\n\x1a\n' and len(body) >= 24:
        return int.from_bytes(body[16:20], 'big'), int.from_bytes(body[20:24], 'big')
    if body[:2] == b'\xff\xd8':
        i = 2
        while i + 9 < len(body):
            if body[i] != 0xFF:
                i += 1
                continue
            marker = body[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                return int.from_bytes(body[i + 7:i + 9], 'big'), int.from_bytes(body[i + 5:i + 7], 'big')
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            i += 2 + int.from_bytes(body[i + 2:i + 4], 'big')
    return None, None


def photo(domain, slug, url, download=None):
    """Download one photo from the hotel's own site (never another host, no off-site redirects) for Claude to look at.
    Recorded in photos.json with its size: only looked-at photos can be proposed."""
    from .onpage.activities.alt_text import _download
    reg = group.load(domain)
    run = current_run(domain, slug, reg=reg)
    site_host = _host(site_root(reg))
    if not _own(url, site_host):
        raise ValueError(f'{url} is not on the hotel\'s site ({site_host}): Business Profile photos come only from '
                         'the hotel\'s own website')
    body, ctype = (download or _download)(url, site_host)
    w, hgt = image_size(body)
    ext = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp'}.get(ctype, '.img')
    f = run / 'photos' / (hashlib.sha1(url.encode()).hexdigest()[:12] + ext)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(body)
    idx = _looked(run)
    idx[url] = {'file': str(f), 'bytes': len(body), 'type': ctype, 'width': w, 'height': hgt,
                'at': datetime.now().isoformat(timespec='seconds')}
    _json(run / 'photos.json', idx)
    issues = photo_issues(idx[url])
    return {'file': str(f), 'url': url, 'width': w, 'height': hgt, 'bytes': len(body), 'type': ctype,
            'usable': not issues, 'issues': issues,
            'next': 'Read the file to look at the photo; propose it only if it is sharp, true to the hotel and in the '
                    'category you give it.'}


def photo_issues(rec):
    out = []
    if rec.get('type') not in ('image/jpeg', 'image/png'):
        out.append(f"{rec.get('type')}: Google takes JPG or PNG")
    if not PHOTO_MIN_BYTES <= (rec.get('bytes') or 0) <= PHOTO_MAX_BYTES:
        out.append(f"{rec.get('bytes')} bytes: Google takes 10 KB to 5 MB")
    if rec.get('width') and rec.get('height') and min(rec['width'], rec['height']) < PHOTO_MIN_PX:
        out.append(f"{rec['width']}x{rec['height']} px: Google needs at least {PHOTO_MIN_PX} px each way")
    return out


# ---------------------------------------------------------------- draft

def validate_draft(d, c, reg, looked, today=None):
    """(clean draft, errors, manual tasks). c: check.json. Locked fields become manual tasks, never changes."""
    today = today or _today()
    errors, manual = [], []
    site_host = _host(site_root(reg))
    clean = {'why': dict(d.get('why') or {})}
    for k, label in LOCKED.items():
        if k in d:
            manual.append({'what': label, 'suggested': d[k], 'why': (d.get('why') or {}).get(k, 'looks wrong'),
                           'risk': LOCKED_RISK})
    unknown = set(d) - {'description', 'description_why', 'website', 'attributes', 'additional_categories', 'lodging',
                        'special_hours', 'photos', 'posts', 'manual', 'why'} - set(LOCKED)
    if unknown:
        errors.append(f'unknown keys {sorted(unknown)}')
    if d.get('description'):
        probs, warns = validate_description(d['description'], c['profile_language'], c.get('keywords') or [],
                                            c['hotel'])
        errors += [f'description: {p}' for p in probs]
        clean['description'] = d['description'].strip()
        clean['why']['description'] = d.get('description_why') or clean['why'].get('description', '')
        clean['description_warnings'] = warns
    if d.get('website'):
        w = d['website'].strip()
        if not _own(w, site_host):
            errors.append(f'website: {w} is not on the hotel\'s site {site_host}')
        elif not same_page(w, c['hotel_page']):
            errors.append(f'website: use the hotel\'s own page in the main language ({c["hotel_page"]})')
        clean['website'] = utm_url(w)
    if d.get('attributes'):
        a = {str(k).split('/')[-1]: v for k, v in d['attributes'].items()}
        offered = (c.get('data') or {}).get('attributes_offered')
        for k in a:
            if offered is not None and k not in offered:
                errors.append(f"attributes.{k}: Google doesn't offer it on this profile (offered: "
                              f'{", ".join(offered) or "none"})')
        r = a.get('url_reservations')
        if r:
            ok_host = _host(r) in (_host(c.get('booking_engine') or ''), site_host) and not OTA_HOST.search(_host(r))
            if not r.startswith('https://') or not ok_host:
                errors.append(f'attributes.url_reservations: {r} is not the hotel\'s booking engine '
                              f'({c.get("booking_engine") or "not found in the crawl"})')
        clean['attributes'] = a
    if d.get('additional_categories'):
        cats = [str(x).strip() for x in d['additional_categories'] if str(x).strip()]
        if len(cats) > MAX_ADDITIONAL_CATEGORIES:
            errors.append(f'additional_categories: at most {MAX_ADDITIONAL_CATEGORIES}')
        clean['additional_categories'] = cats
    if d.get('lodging'):
        ready = next((r.get('ready_changes') for r in c['scorecard'] if r['area'] == 'lodging'), {}) or {}
        want = ready if d['lodging'] is True else dict(d['lodging'])
        extra = sorted(set(want) - set(ready))
        if extra:
            errors.append(f'lodging: {extra} are not backed by confirmed facts (only the check\'s ready changes)')
        elif want:
            clean['lodging'] = {k: ready[k] for k in want}
    if d.get('special_hours'):
        try:
            gbp_write._special(d['special_hours'])
            clean['special_hours'] = d['special_hours']
        except (GbpError, KeyError, ValueError) as e:
            errors.append(f'special_hours: {e}')
    photos, seen = [], set()
    for i, p in enumerate(d.get('photos') or [], 1):
        u, cat = str(p.get('url', '')).strip(), str(p.get('category', '')).upper()
        if not _own(u, site_host) or not u.startswith('https://'):
            errors.append(f'photo {i}: {u} is not an https image on the hotel\'s own site ({site_host})')
            continue
        if u not in looked:
            errors.append(f'photo {i}: not looked at yet: gbp_optimize_photo("{u}") and view it first')
            continue
        if cat not in gbp_write.PHOTO_CATS:
            errors.append(f'photo {i}: category "{cat}" is not one of {sorted(gbp_write.PHOTO_CATS)}')
        issues = photo_issues(looked[u])
        if issues:
            errors.append(f'photo {i}: ' + '; '.join(issues))
        if u in seen:
            errors.append(f'photo {i}: listed twice')
        seen.add(u)
        photos.append({'url': u, 'category': cat, 'why': p.get('why', '')})
    if photos:
        clean['photos'] = photos
    posts, weeks = [], post_weeks(today)
    for i, p in enumerate(d.get('posts') or [], 1):
        p = dict(p)
        wk = int(p.get('week') or i)
        where = f'post week {wk}'
        p.setdefault('type', 'STANDARD')
        p.setdefault('language', c['profile_language'])
        if str(p['type']).upper() not in ('STANDARD', 'EVENT'):
            errors.append(f'{where}: hotel posts are STANDARD or EVENT only')
        if str(p.get('button', '')).upper() not in ('LEARN_MORE', 'BOOK'):
            errors.append(f'{where}: button LEARN_MORE or BOOK')
        if not _own(p.get('url', ''), site_host):
            errors.append(f'{where}: the button goes to the hotel\'s own page')
        else:
            p['url'] = utm_url(p['url'], f'post-week-{wk}')
        if p.get('photo_url') and p['photo_url'] not in looked:
            errors.append(f'{where}: photo not looked at yet (gbp_optimize_photo)')
        elif not p.get('photo_url'):
            errors.append(f'{where}: needs a photo from the site')
        if '[CONFIRM' in p.get('summary', ''):
            errors.append(f'{where}: [CONFIRM] left in')
        if _script_for(p['language']) and kr.script_of(p.get('summary', '')) != _script_for(p['language']):
            errors.append(f'{where}: not written in the profile language')
        try:
            gbp_write._hotel_post_policy(p)
            gbp_write._post_body(p)
        except GbpError as e:
            errors.append(f'{where}: {e}')
        rep = copylint.report_units([{'kind': 'copy', 'text': p.get('summary', ''), 'where': where}], c['hotel'])
        errors += [f'{where}: {x}' for x in rep['problems']]
        p['week'] = wk
        p['date'] = weeks[wk - 1] if 1 <= wk <= len(weeks) else ''
        posts.append(p)
    if posts:
        if len(posts) != POST_WEEKS or sorted(p['week'] for p in posts) != list(range(1, POST_WEEKS + 1)):
            errors.append(f'posts: one post for each of weeks 1-{POST_WEEKS}')
        clean['posts'] = posts
    for m in d.get('manual') or []:
        manual.append({'what': m.get('what', ''), 'suggested': m.get('suggested', ''), 'why': m.get('why', ''),
                       'risk': m.get('risk', '')})
    return clean, errors, manual


def save_draft(domain, slug, draft):
    reg = group.load(domain)
    run = current_run(domain, slug, reg=reg)
    c = _json(run / 'check.json')
    clean, errors, manual = validate_draft(draft, c, reg, _looked(run))
    if errors:
        return {'saved': False, 'errors': errors, 'next': 'Fix each error and save the whole draft again.'}
    clean['manual'] = (c.get('manual') or []) + manual
    _json(run / 'draft.json', clean)
    return {'saved': True, 'file': str(run / 'draft.json'),
            'changes': sorted(k for k in clean if k in ('description', 'website', 'attributes',
                                                         'additional_categories', 'lodging', 'special_hours', 'photos')),
            'posts': len(clean.get('posts') or []), 'manual': len(clean['manual']),
            'warnings': clean.get('description_warnings') or [],
            'next': 'gbp_optimize_propose: builds the change file and the document. Nothing is sent.'}


# ---------------------------------------------------------------- propose

CHANGE_KEYS = ('website', 'description', 'attributes', 'additional_categories', 'lodging', 'special_hours', 'photos')


def changes_of(draft):
    """The gbp_write `changes` from a saved draft (never locked fields, never the posts)."""
    ch = {k: draft[k] for k in CHANGE_KEYS if draft.get(k)}
    if ch.get('photos'):
        ch['photos'] = [{'url': p['url'], 'category': p['category']} for p in ch['photos']]
    assert not set(ch) & set(LOCKED)
    return ch


def propose(domain, slug, render_doc=True):
    reg = group.load(domain)
    run = current_run(domain, slug, reg=reg)
    c = _json(run / 'check.json')
    if not (run / 'draft.json').exists():
        raise FileNotFoundError('no saved draft: gbp_optimize_save_draft first')
    draft = _json(run / 'draft.json')
    ch = changes_of(draft)
    notes, res = [], None
    if ch:
        res = gbp_write.propose(c['location'], ch, out_dir=str(run))
        if not res.get('checked') and 'description' in ch:
            notes.append({'what': 'Description', 'why': f"Google refused it: {res.get('reason', '')[:300]}",
                          'risk': 'write it in the profile by hand if Google allows it there'})
            ch.pop('description')
            res = gbp_write.propose(c['location'], ch, out_dir=str(run)) if ch else None
        if res is not None and not res.get('checked'):
            return {'proposed': False, 'reason': res.get('reason'),
                    'next': 'Fix the draft (or the profile) and propose again; nothing was sent.'}
    plan = None
    if draft.get('posts'):
        plan = {'hotel': c['hotel'], 'location': c['location'], 'created': _today().isoformat(),
                'note': 'The Business Profile API cannot schedule posts: each week\'s post is proposed on its own '
                        '(gbp_optimize_propose_post) and sent after approval.',
                'weeks': [dict(p, status='planned') for p in draft['posts']]}
        _json(run / 'post-plan.json', plan)
    meta = {'change_id': (res or {}).get('change_id'), 'change_file': (res or {}).get('change_file'),
            'refused': notes, 'created': _today().isoformat()}
    _json(run / 'proposal.json', meta)
    files = render_proposal(domain, slug) if render_doc else []
    return {'proposed': bool(res), 'change_id': meta['change_id'], 'change_file': meta['change_file'],
            'preview': (res or {}).get('preview', ''), 'post_plan': str(run / 'post-plan.json') if plan else '',
            'refused_by_google': notes, 'documents': files,
            'next': ('Show the document and the preview word for word. Approval comes in a later message: the whole '
                     'change (gbp_apply(change_file, confirm=change_id)) or part of it (gbp_change_subset with the '
                     'approved items, then gbp_apply on the subset file). Posts: gbp_optimize_propose_post week by '
                     'week.') if res else 'Nothing to send to Google; the document lists the post plan and manual tasks.'}


def propose_post(domain, slug, week):
    reg = group.load(domain)
    run = current_run(domain, slug, reg=reg)
    f = run / 'post-plan.json'
    if not f.exists():
        raise FileNotFoundError('no post plan in the current run: gbp_optimize_propose first')
    plan = _json(f)
    p = next((x for x in plan['weeks'] if int(x['week']) == int(week)), None)
    if not p:
        raise LookupError(f'no week {week} in the plan (weeks {[x["week"] for x in plan["weeks"]]})')
    post = {k: p[k] for k in ('type', 'summary', 'button', 'url', 'photo_url', 'language', 'title', 'start', 'end')
            if p.get(k)}
    res = gbp_write.propose(plan['location'], {'posts': [post]}, out_dir=str(run))
    if not res.get('checked'):
        return {'proposed': False, 'reason': res.get('reason')}
    p['status'] = f"proposed {res['change_id']}"
    _json(f, plan)
    return {'proposed': True, 'week': p['week'], 'date': p.get('date'), 'change_id': res['change_id'],
            'change_file': res['change_file'], 'preview': res['preview'],
            'next': 'Show the post; gbp_apply only after the user approves this change id in a later message.'}


# ---------------------------------------------------------------- the document

def _data_uri(path):
    from pathlib import Path
    p = Path(path)
    if not p.exists():
        return ''
    mime = 'image/png' if p.suffix == '.png' else 'image/jpeg'
    return f'data:{mime};base64,' + base64.b64encode(p.read_bytes()).decode()


def _fmt(v):
    """A profile value as a reader sees it: lists joined, links and categories by their text, never JSON."""
    if v in (None, '', [], {}):
        return '(empty)'
    if isinstance(v, list) and len(v) == 1 and isinstance(v[0], bool):
        return 'yes' if v[0] else 'no'
    if isinstance(v, list):
        return ', '.join(_fmt(x) for x in v)
    if isinstance(v, dict):
        for k in ('uri', 'displayName', 'url', 'name'):
            if v.get(k):
                return str(v[k])
        return gbp_write._fmt(v)
    return str(v)


def render_proposal(domain, slug):
    from . import pdf
    from .onpage.document import _sheet
    from openpyxl import Workbook
    reg = group.load(domain)
    run = current_run(domain, slug, reg=reg)
    c = _json(run / 'check.json')
    draft = _json(run / 'draft.json') if (run / 'draft.json').exists() else {}
    meta = _json(run / 'proposal.json') if (run / 'proposal.json').exists() else {}
    change = _json(paths.resolve(meta['change_file'])) if meta.get('change_file') else {}
    looked = _looked(run)
    why = draft.get('why') or {}
    score_rows = [[r['label'], r['status'], r['reason']] for r in c['scorecard']]
    change_rows = []
    for op in change.get('ops') or []:
        for label, before, after in op['rows']:
            key = {'listing': {'Website link': 'website', 'Description': 'description', 'Special hours': 'special_hours',
                               'Additional categories': 'additional_categories'}.get(label, ''),
                   'attributes': 'attributes', 'lodging': 'lodging', 'photo': 'photos'}.get(op['kind'], '')
            key = key if isinstance(key, str) else ''
            change_rows.append([label, _fmt(before), _fmt(after), why.get(key, '') or
                                ('confirmed in hotel-facts.json' if op['kind'] == 'lodging' else '')])
    figures = [{'src': _data_uri(looked[p['url']]['file']), 'caption': f"{p['category']}: {p.get('why', '')}"}
               for p in draft.get('photos') or [] if p['url'] in looked]
    plan = draft.get('posts') or []
    plan_rows = [[str(p['week']), kr.day_text(p.get('date', '')), p.get('topic', ''), p['summary'],
                  f"{str(p.get('button', '')).replace('_', ' ').capitalize()}: {p['url'].split('?')[0]}"] for p in plan]
    manual = (draft.get('manual') or c.get('manual') or []) + (meta.get('refused') or [])
    manual_rows = [[m.get('what', ''), str(m.get('suggested', '') or ''), m.get('why', ''), m.get('risk', '')]
                   for m in manual]
    kept = [[r['label'], r['reason']] for r in c['scorecard'] if r['status'] == 'ok']
    lod = next((r for r in c['scorecard'] if r['area'] == 'lodging'), {})
    kept += [['Amenities not backed by a fact', 'left as they are; the hotel can confirm them (hotel questions)']] \
        if (c['data'].get('lodging') or {}).get('unconfirmed') else []
    kept += [[r['label'], 'not checked: ' + r['reason']] for r in c['scorecard'] if r['status'] == 'not checked']
    sections = [
        {'title': 'Scorecard', 'why': 'ok: nothing to do. improve: worth doing. problem: costs visibility or breaks a '
                                      'Google rule.', 'blocks': [{'table': {'columns': ['Area', 'Status', 'Why'],
                                                                            'rows': score_rows}}]},
        {'title': 'Changes proposed', 'why': 'Nothing has been sent. Each row shows what the profile says now and '
                                             'what it would say.',
         'blocks': [{'table': {'columns': ['What', 'Now', 'After', 'Why'], 'rows': change_rows}}] if change_rows else
         [{'p': 'No profile field changes in this proposal.'}]},
    ]
    if figures:
        sections.append({'title': 'Photos to add', 'why': 'From the hotel\'s own website, each one looked at.',
                         'blocks': [{'figures': figures}]})
    if plan_rows:
        sections.append({'title': 'Post plan for the next 4 weeks', 'why':
                         'Google\'s API can\'t schedule posts: each week\'s post is proposed on its own and sent after '
                         'approval. Updates and events only: Google doesn\'t allow offers on hotel profiles.',
                         'blocks': [{'table': {'columns': ['Week', 'Date', 'Topic', 'Text', 'Button'],
                                               'rows': plan_rows}}]})
    if manual_rows:
        cols = ['What', 'Suggested', 'Why', 'Risk']
        keep = [i for i, c in enumerate(cols) if c in ('What', 'Why') or any(str(r[i] or '').strip() for r in manual_rows)]
        sections.append({'title': 'Manual tasks', 'why': 'Not changed through the API, on purpose.',
                         'blocks': [{'table': {'columns': [cols[i] for i in keep],
                                               'rows': [[r[i] for i in keep] for r in manual_rows]}}]})
    if kept:
        sections.append({'title': 'Not changed, and why', 'blocks': [{'table': {'columns': ['Area', 'Why'],
                                                                                'rows': kept}}]})
    sections.append({'title': 'How approval works', 'blocks': [{'p':
        f"Change {meta.get('change_id') or '(none)'} is sent only after you approve it. You can approve all of it or "
        'only some rows. Google may review an edit before it shows; we read the profile back the next day and again '
        'after 7 days and report anything Google rejected or changed.'}]})
    day = meta.get('created') or _today().isoformat()
    doc = {'hotel': c['hotel'], 'title': 'Business Profile Proposal', 'date': kr.day_text(day), 'sections': sections,
           'footer': 'Prepared by MetaHotels. Nothing is sent to Google without your approval.'}
    pdf.validate(doc)
    base = re.sub(r'[<>:"/\\|?*]', '-', f"Business Profile Proposal - {c['hotel']} - {day}")
    files = [pdf.render(doc, run, name=base + '.pdf')['file']]
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, 'Scorecard', ['Area', 'Status', 'Why'], score_rows, {'Why': 100})
    _sheet(wb, 'Changes', ['What', 'Now', 'After', 'Why'], change_rows, {'Now': 50, 'After': 50, 'Why': 50})
    _sheet(wb, 'Photos', ['Photo', 'Category', 'Why'], [[p['url'], p['category'], p.get('why', '')]
                                                        for p in draft.get('photos') or []])
    _sheet(wb, 'Post plan', ['Week', 'Date', 'Topic', 'Text', 'Button'], plan_rows, {'Text': 80})
    _sheet(wb, 'Manual tasks', ['What', 'Suggested', 'Why', 'Risk'], manual_rows)
    _sheet(wb, 'Not changed', ['Area', 'Why'], kept, {'Why': 100})
    wb.save(run / (base + '.xlsx'))
    _json(run / 'document.json', doc)
    return files + [str(run / (base + '.xlsx'))]


# ---------------------------------------------------------------- verify

def find_change(domain, slug, change_id, reg=None):
    root = group.hotel_dir(domain, slug, reg) / 'gbp'
    hits = list(root.rglob(f'gbp-change-*-{change_id}.json')) if root.exists() else []
    if not hits:
        raise FileNotFoundError(f'no change {change_id} for "{slug}"')
    return hits[0]


VERIFY_DAYS = (1, 7)


def verify(domain, slug, change_id, today=None):
    """Read an applied change back from the live profile: live, waiting for Google's review, overridden by Google
    (getGoogleUpdated), or rejected. Saved as verify-<id>-<date>.json beside the change."""
    reg = group.load(domain)
    f = find_change(domain, slug, change_id, reg)
    c = _json(f)
    if c.get('status') not in ('applied', 'partly applied'):
        raise ValueError(f"change {change_id} is {c.get('status')}: nothing to verify yet")
    today = today or _today()
    name, account = c['location'], c['account']
    loc = gbp._get(f'{gbp.INFO}/{name}', {'readMask': gbp.READ_MASK})
    try:
        gu = gbp._get(f'{gbp.INFO}/{name}:getGoogleUpdated', {'readMask': gbp.READ_MASK})
    except GbpError:
        gu = {}
    mask = (gu.get('diffMask') or '')
    pending = bool((loc.get('metadata') or {}).get('hasPendingEdits'))
    sent = {r['what']: r for r in c.get('results') or []}
    rows = []
    for op in c['ops']:
        label = op['rows'][0][0] if op['rows'] else op['kind']
        r = sent.get(label, {})
        if r.get('result') != 'sent':
            rows.append({'what': label, 'state': 'not sent', 'detail': r.get('why', '')})
            continue
        rows += _verify_op(op, r, loc, gu, mask, pending, name, account)
    applied = (c.get('applied') or '')[:10]
    days = (today - date.fromisoformat(applied)).days if applied else None
    out = {'change_id': change_id, 'hotel': c.get('title'), 'applied': applied, 'days_since': days, 'rows': rows,
           'counts': dict(Counter(r['state'] for r in rows)),
           'next_check': next(((date.fromisoformat(applied) + timedelta(days=n)).isoformat() for n in VERIFY_DAYS
                               if days is not None and days < n), '')}
    _json(f.parent / f'verify-{change_id}-{today.isoformat()}.json', out)
    return out


def _verify_op(op, sent, loc, gu, mask, pending, name, account):
    out = []
    if op['kind'] == 'listing':
        pick = {'websiteUri': ('Website link', lambda x: x.get('websiteUri', '')),
                'profile': ('Description', lambda x: (x.get('profile') or {}).get('description', '')),
                'phoneNumbers': ('Phone', lambda x: (x.get('phoneNumbers') or {}).get('primaryPhone', '')),
                'categories': ('Additional categories', lambda x: sorted(c.get('name', '') for c in
                                                                         (x.get('categories') or {}).get('additionalCategories', []))),
                'specialHours': ('Special hours', lambda x: x.get('specialHours') or {})}
        for k in op['body']:
            if k not in pick:
                continue
            label, fn = pick[k]
            want, now = fn(op['body']), fn(loc)
            if now == want:
                out.append({'what': label, 'state': 'live', 'detail': ''})
            elif k in mask or any(m.startswith(k) for m in mask.split(',')):
                out.append({'what': label, 'state': 'overridden by Google',
                            'detail': f'Google shows {_fmt(fn(gu.get("location") or {}))}; accept or reject it in the '
                                      'profile'})
            elif pending:
                out.append({'what': label, 'state': 'waiting for Google\'s review', 'detail': 'pending edit'})
            else:
                out.append({'what': label, 'state': 'not live (rejected?)', 'detail': f'the profile shows {_fmt(now)}'})
    elif op['kind'] == 'attributes':
        cur = {a['name'].split('/')[-1]: a for a in gbp._get(f'{gbp.INFO}/{name}/attributes').get('attributes', [])}
        for a in op['body'].get('attributes', []):
            k = a['name'].split('/')[-1]
            same = _attr_value(cur.get(k)) == _attr_value(a)
            out.append({'what': f'Attribute {k}', 'state': 'live' if same else 'not live (rejected?)',
                        'detail': '' if same else f'the profile shows {_fmt(_attr_value(cur.get(k)))}'})
    elif op['kind'] == 'lodging':
        now = gbp_lodging.live_values(gbp_lodging.fetch(name), op['after'])
        for p, want in op['after'].items():
            out.append({'what': f'Hotel details: {p}', 'state': 'live' if now[p] == want else 'not live (rejected?)',
                        'detail': '' if now[p] == want else f'the profile shows {now[p]}'})
    elif op['kind'] in ('post', 'photo') and sent.get('created'):
        try:
            item = gbp._get(f"{gbp.V4}/{sent['created']}")
            st = item.get('state') or ('live' if item.get('googleUrl') or item.get('name') else '')
            state = {'LIVE': 'live', 'REJECTED': 'rejected by Google', 'PROCESSING': 'waiting for Google\'s review'
                     }.get(st, st or 'live')
            out.append({'what': op['rows'][0][0], 'state': state, 'detail': item.get('searchUrl', '') or ''})
        except GbpError as e:
            out.append({'what': op['rows'][0][0], 'state': 'not found (removed or rejected)', 'detail': str(e)[:200]})
    else:
        out.append({'what': op['rows'][0][0] if op['rows'] else op['kind'], 'state': 'sent', 'detail': ''})
    return out
