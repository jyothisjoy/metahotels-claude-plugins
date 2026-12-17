"""Activity: location, getting to the hotel and what is nearby.

check, per hotel and language, from the public pages (read once a day):
- loc_no_page: no location page or section (a page of type location, a heading such as "Getting here",
  "Location", "Anfahrt", "Как добраться", or a list of 3 or more places with distances);
- loc_no_map: no map (Google Maps embed or link) on the hotel's home, contact or location page;
- loc_no_address: the hotel's address (its Business Profile's, else its structured data's) is on none of those
  pages in the site's main language (other languages may translate it);
- loc_landmarks: landmark keywords (keyword map type "landmark") whose words are nowhere on the hotel's pages;
- loc_distance: a distance or travel time on the hotel's pages that is not in the hotel facts.

draft: for a missing location page or landmarks, {"finding", "h1", "intro", "address", "getting_here": [{"from",
"how"}], "nearby": [{"name", "distance"}], "why"} built around the landmark keywords, from the brief's places
(OpenStreetMap, nearest first). Distances and times count only from the hotel facts, else [CONFIRM] (never written
until confirmed). For an unsourced distance: {"finding", "old": "<sentence>", "new": "<without it>"} or accept
(confirm with the hotel, then add_facts).
apply: a new draft page (never published); a sentence through replace-text. Maps and addresses are tasks.
"""
import html as _html
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from ... import facts, geo, group
from ... import keyword_research as kr
from .. import capabilities
from ..context import _snapshot_dir
from . import Activity, common, register
from .internal_links import _hotel_home
from .titles import claims, wrong_language

NAME = 'location'
HEAD = re.compile(r'location|getting (?:here|there)|how to (?:get|reach|find)|directions|nearby|around the hotel|'
                  r'anfahrt|anreise|\blage\b|umgebung|accès|comment venir|situation|come arrivare|posizione|dintorni|'
                  r'cómo llegar|ubicación|alrededores|как добраться|расположени|рядом|位置|交通|周边|الموقع|كيفية الوصول|'
                  r'بالقرب|قريبة|sehenswürdigkeit|cercan|proximité|vicinanz|достопримечательн|standort|'
                  r'местоположени|地址|地理位置|emplacement|localizaci|موقعنا', re.I)
PLUS_CODE = re.compile(r'\b[23456789CFGHJMPQRVWX]{4,8}\+[23456789CFGHJMPQRVWX]{2,3}\b')
# coordinates in a map link or embed: @25.6,56.2 / q=25.6,56.2 / !3d25.6!4d56.2 / ll=25.6,56.2
# ("@lat,lon,6z" in a directions link is only where the map was looking: used from zoom 13 up)
MAP_LL = re.compile(r'!3d(-?\d{1,2}\.\d{3,})!4d(-?\d{1,3}\.\d{3,})|'
                    r'[?&](?:q|ll|query|center)=(-?\d{1,2}\.\d{3,}),\s*(-?\d{1,3}\.\d{3,})|'
                    r'@(-?\d{1,2}\.\d{3,}),(-?\d{1,3}\.\d{3,}),(\d{1,2}(?:\.\d+)?)z')
DIST = re.compile(r'\d[\d.,]*\s*(?:km|kilomet|miles?|км|公里|كم)\b', re.I)     # a list of places with distances
MAP = re.compile(r'google\.[a-z.]+/maps|maps\.google|goo\.gl/maps|maps\.app\.goo\.gl|openstreetmap|<iframe[^>]+map',
                 re.I)
KINDS = ('airport', 'attraction', 'beach', 'mall', 'marina', 'venue', 'metro_station')
# distances and times in other scripts, read as the English units the hotel facts use
LATIN = {'км': 'km', '公里': 'km', 'كم': 'km', 'минут': 'minutes', 'мин': 'minutes', '分钟': 'minutes',
         'دقيقة': 'minutes', 'دقائق': 'minutes', 'час': 'hours', '小时': 'hours', 'ساعة': 'hours'}
UNITS = re.compile(r'(?<=\d)\s*(?:' + '|'.join(sorted(map(re.escape, LATIN), key=len, reverse=True)) + ')')

PLAIN = {
    'loc_plus_code_only': 'The address is only a map code',
    'loc_no_page': 'No page on getting here and what is nearby',
    'loc_no_map': 'No map',
    'loc_no_address': 'The address is not shown',
    'loc_landmarks': 'Places guests search for are not mentioned',
    'loc_distance': 'A distance or travel time without a source'}
RULES = ('Write in the finding\'s language, natively. For loc_no_page and loc_landmarks send {"finding": <id>, '
         '"h1": "...", "intro": "...", "address": "...", "getting_here": [{"from": "Sharm El Sheikh airport", '
         '"how": "..."}], "nearby": [{"name": "...", "distance": "..."}], "why": "..."}, built around the '
         '"landmark_keywords", with the places in "places" (nearest first). Distances and travel times count only '
         'from "hotel_facts": anything else gets [CONFIRM] (never written until the hotel confirms it). The address '
         'as in "address_known". For loc_distance send {"finding": <id>, "old": "<the sentence, word for word>", '
         '"new": "<the sentence without the figure>"} or {"finding": <id>, "accept": true} to confirm it with the '
         'hotel. Maps and addresses: {"finding": <id>, "accept": true}. Leave one with {"finding": <id>, "skip": '
         'true, "reason": "..."}.')
STEPS = {
    'map': 'add a Google Maps embed of the hotel (from its Business Profile: Share > Embed a map) to the {where} page',
    'address': 'show the address "{address}" on the {where} page and in the footer',
    'distance': ('ask the hotel to confirm {fig}; then add them with add_facts (each with the place it is from), or '
                 'take them off the page'),
    'draft': ('a new draft "{title}" holds the location text: put it on the hotel\'s location page (or a section of '
              'the contact page), add the map, check it and publish. Publishing is a separate approval'),
}


def _listing(domain, reg, slug):
    """The hotel's Business Profile listing from the latest `gbp optimize` check ({} when none)."""
    try:
        hdir = group.hotel_dir(domain, slug, reg)
    except Exception:  # noqa: BLE001 - no hotel folder
        return {}
    runs = sorted((hdir / 'gbp' / 'optimize').glob('*/check.json')) if hdir else []
    if not runs:
        return {}
    return ((json.loads(runs[-1].read_text(encoding='utf-8')).get('data') or {}).get('listing') or {})


def profile_address(listing, street_only=False):
    a = listing.get('storefrontAddress') or {}
    lines = list(a.get('addressLines') or [])
    if street_only:
        return ', '.join(lines)
    parts = lines + [x for x in (a.get('locality'), a.get('postalCode')) if x and x not in ' '.join(lines)]
    return ', '.join(parts)


def map_point(pages_html):
    """(lat, lon) from a map link or embed on the hotel's pages, or None."""
    for page in pages_html:
        for m in MAP_LL.finditer(page or ''):
            g = m.groups()
            if g[0]:
                lat, lon = g[0], g[1]
            elif g[2]:
                lat, lon = g[2], g[3]
            elif float(g[6]) >= 13:
                lat, lon = g[4], g[5]
            else:
                continue
            return float(lat), float(lon)
    return None


def places(domain, reg, slug, h, pages_html=(), address=''):
    """Nearby places, nearest first, by kind: the snapshot's, else OpenStreetMap around the hotel (the Business
    Profile's pin, else a map link on the site, else the geocoded address or name)."""
    snap = _snapshot_dir(domain, slug, reg)
    f = snap / 'places' / 'nearby.json' if snap else None
    if f and f.exists():
        got = json.loads(f.read_text(encoding='utf-8')).get('places') or {}
        if got:
            return got
    listing = _listing(domain, reg, slug)
    ll = listing.get('latlng') or {}
    pin = map_point(pages_html)
    try:
        if ll.get('latitude') and ll.get('longitude'):
            lat, lon = ll['latitude'], ll['longitude']
        elif pin:
            lat, lon = pin
        else:
            tries = [' '.join(x for x in (h.get('name'), h.get('city'), h.get('country')) if x),
                     profile_address(listing), PLUS_CODE.sub('', address).strip(' ,'),
                     ' '.join(x for x in (h.get('city'), h.get('country')) if x)]
            g = next((r for r in (geo.geocode(q) for q in tries if q) if r.get('found')), None)
            if not g:
                return {}
            lat, lon = g['lat'], g['lon']
        return geo.nearby(lat, lon, 5000, list(KINDS)).get('places') or {}
    except Exception:  # noqa: BLE001 - no network: the brief has no places
        return {}


def _address(ctx, slug, pages_html):
    """The hotel's address: its Business Profile's, else the street address in its structured data; '' when none."""
    a = profile_address(_listing(ctx.domain, ctx.reg, slug), street_only=True)
    if a:
        return a
    for page in pages_html:
        for n in common.nodes(common.parse(page)['json_ld']):
            a = n.get('address') if isinstance(n, dict) else None
            if isinstance(a, dict) and a.get('streetAddress'):
                return str(a['streetAddress'])
    for page in pages_html:                          # a Plus Code with its place on a contact page: "H8CV+P9, Al Fqait"
        text = common.parse(page)['text']
        m = PLUS_CODE.search(text)
        if m:
            line = re.split(r'\s{2,}|\n|\+?\d[\d\s()-]{7,}|\S+@\S+|https?://', text[m.start():m.start() + 120])[0]
            return line.strip(' -,|')
    return ''


def _has(keyword, text, words):
    """A keyword is on the page: by its words, or as text for Chinese / Japanese (no spaces between words)."""
    k = str(keyword)
    if re.search(r'[\u3040-\u30ff\u4e00-\u9fff]', k):
        return re.sub(r'\s+', '', k) in re.sub(r'\s+', '', text)
    kw = _w(k)
    return bool(kw) and len(kw & words) >= 0.7 * len(kw)


def _pages_html(domain, pages):
    from .. import verify

    def one(p):
        return p['url'], common.page_html(domain, p['url'], verify.fetch)
    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, pages))


def _w(text):
    return set(re.findall(r'\w+', str(text).casefold()))


def check(ctx):
    common.share_types(ctx.pages, common.lang_of(ctx.reg))
    reg = ctx.reg
    hotels = common.hotels(reg)
    html = _pages_html(ctx.domain, ctx.pages)
    parsed = {u: common.parse(h) for u, h in html.items()}
    found = []
    default = common.lang_of(reg)
    for slug, h in hotels.items():
        near = None
        addr = ''
        for lg in sorted({p['lang'] for p in ctx.pages}):
            ps = [p for p in ctx.pages if p['hotel'] == slug and p['lang'] == lg]
            if not ps:
                continue
            home = _hotel_home(reg, slug, lg, [p for p in ctx.pages if p['lang'] == lg])
            if not home or not any(p['url'] == home['url'] for p in ps):
                home = next((p for p in ps if p['page_type'] == 'home'), ps[0])
            loc = [p for p in ps if p['page_type'] == 'location' or
                   any(HEAD.search(t) for lvl, t, _ in parsed[p['url']]['headings'] if lvl <= 3) or
                   len(DIST.findall(parsed[p['url']]['text'])) >= 3]
            key = [home] + [p for p in ps if p['page_type'] == 'contact'] + loc
            main = [p for p in ctx.pages if p['hotel'] == slug and p['lang'] == default]
            mkey = [p for p in main if p['page_type'] in ('home', 'contact')] + main
            addr = addr or _address(ctx, slug, [html.get(p['url']) or '' for p in mkey] +
                                    [html[p['url']] for p in ps])
            if near is None:
                near = places(ctx.domain, reg, slug, h, [html.get(p['url']) or '' for p in mkey], addr)
            words = set().union(*(_w(parsed[p['url']]['text']) for p in ps))
            brief = {'to_hotel': h.get('name', slug), 'address_known': addr,
                     'places': {k: [{'name': x.get('name'), 'name_local': x.get('name_local', ''),
                                     'distance_km': round((x.get('distance_m') or 0) / 1000, 1)}
                                    for x in (near.get(k) or [])[:5]] for k in KINDS if near.get(k)},
                     'landmark_keywords': [r['keyword'] for r in ctx.map_rows(slug)
                                           if r.get('type') == 'landmark' and r.get('lang') == lg]}
            if not loc:
                found.append(common.finding('loc_no_page', home, f'{h.get("name", slug)}: no location page or '
                                            'section', fix='draft', key_parts=(slug,), extra=brief))
            where = loc[0] if loc else next((p for p in ps if p['page_type'] == 'contact'), home)
            wname = languages_path(where['url'])
            if not any(MAP.search(html[p['url']] or '') for p in key):
                found.append(common.finding('loc_no_map', where, 'no map on the home, contact or location page',
                                            key_parts=(slug,), manual=STEPS['map'].format(where=wname)))
            same_script = kr.script_of(addr) == kr.script_of(parsed[home['url']]['text'][:2000]) if addr else False
            if addr and same_script and lg == default and not any(_w(addr) <= _w(parsed[p['url']]['text']) for p in key):
                found.append(common.finding('loc_no_address', where, f'"{addr}" is not shown', key_parts=(slug,),
                                            manual=STEPS['address'].format(address=addr, where=wname)))
            alltext = ' '.join(parsed[p['url']]['text'] for p in ps)
            hn = h.get('name', '')
            unmet = [k for k in brief['landmark_keywords']
                     if not _has(' '.join(x for x in re.findall(r'\S+', k) if x.casefold() not in _w(hn)) or k,
                                 alltext, words)]
            # an address that is only a Plus Code: guests (and Google) cannot read it
            for p in [x for x in ps if x['page_type'] == 'contact']:
                pt = parsed[p['url']]['text']
                m = PLUS_CODE.search(pt)
                if m and not re.search(r'[^\W\d_]{3,}', re.sub(PLUS_CODE, '', pt[max(0, m.start() - 80):m.end() + 80])
                                       .replace(hn, '')):
                    found.append(common.finding('loc_plus_code_only', p, f'the address is only "{m.group(0)}"',
                                                key_parts=(slug,), manual=STEPS['address'].format(
                                                    address=addr or m.group(0), where=languages_path(p['url']))))
            if unmet and loc:
                found.append(common.finding('loc_landmarks', loc[0], ', '.join(f'"{k}"' for k in unmet[:6]),
                                            fix='draft', key_parts=(slug,), extra={**brief, 'unmet': unmet}))
            confirmed = facts.norm(' \n '.join(home.get('facts') or []))
            for p in ps:
                figs, sents = [], []
                for blk in re.split(r'(?<=[.!?。！？؟])\s+|\s{2,}', parsed[p['url']]['text']):
                    latin = UNITS.sub(lambda m: ' ' + LATIN[m.group(0).strip().casefold()], blk)
                    hit = [m.group(0) for m in facts.FACT_RE.finditer(latin) if m.lastgroup == 'distance_time' and
                           not facts._verified(m.group(0), confirmed)]
                    if hit:
                        figs += [x for x in hit if x not in figs]
                        sents.append(blk[:300])
                if figs:
                    found.append(common.finding('loc_distance', p, ', '.join(f'"{x}"' for x in figs[:8]), fix='text',
                                                suggested='confirm the figures with the hotel',
                                                extra={'sentences': sents[:10], 'figures': figs}))
    seen, out = set(), []
    for f in found:                                    # a sentence in the footer: once per language
        k = (f['code'], f['lang'], f['url'])
        if k not in seen:
            seen.add(k)
            out.append(f)
    return {'pages': common.to_pages(ctx.pages, out, PLAIN), 'missing_translations': []}


def languages_path(url):
    from ... import languages
    return languages.path_of(url)


def _ctx(f, p):
    out = {'write_in': common.lname(f['lang']), 'hotel_facts': (p.get('facts') or [])[:40]}
    if f['code'] == 'loc_distance':
        return {**out, 'sentences': f.get('sentences') or [], 'figures': f.get('figures') or []}
    return {**out, 'hotel': f.get('to_hotel'), 'address_known': f.get('address_known', ''),
            'places': f.get('places') or {}, 'landmark_keywords': f.get('landmark_keywords') or [],
            'unmet': f.get('unmet') or []}


def worklist(chk):
    return common.worklist(chk, PLAIN, _ctx)


# ---------------------------------------------------------------- drafts

def _parts(d):
    return ([str(d.get('h1') or ''), str(d.get('intro') or ''), str(d.get('address') or '')] +
            [f"{x.get('from', '')}: {x.get('how', '')}" for x in d.get('getting_here') or []] +
            [f"{x.get('name', '')}: {x.get('distance', '')}" for x in d.get('nearby') or []])


def check_one(d, f, ctx):
    page = next((p for p in ctx.pages if p['url'] == f['url']), None) or {}
    if f['code'] in ('loc_no_map', 'loc_no_address'):
        return ([], []) if d.get('accept') else (['a Chrome task: send {"finding": ..., "accept": true}'], [])
    errs, warns = [], []
    if f['code'] == 'loc_distance':
        if d.get('accept'):
            return [], []
        old, new = str(d.get('old') or ''), str(d.get('new') or '').strip()
        if not old or not any(old in x for x in f.get('sentences') or []):
            errs.append('"old" must be part of one of the "sentences", word for word')
        kept = [x for x in f.get('figures') or [] if x in new and x in old]
        if kept:
            errs.append(f'the new sentence still has "{kept[0]}"')
        errs += common.lint(new, 'new') + claims(new, ctx.corpus, ctx.confirmed(page))
        return errs, warns
    for fld in ('h1', 'intro'):
        if not str(d.get(fld) or '').strip():
            errs.append(f'"{fld}" is missing')
    if not d.get('getting_here'):
        errs.append('"getting_here": at least the way from the airport')
    brands = page.get('brand_names') or []
    for part in _parts(d):
        if part.strip(': '):
            errs += common.lint(part, 'text') + claims(part, ctx.corpus, ctx.confirmed(page))
    for part in (d.get('h1'), d.get('intro')):
        why = wrong_language(str(part or ''), f['lang'], brands)
        if why:
            errs.append(f'"{str(part)[:30]}": {why}')
    known = {kr.norm(x.get('name') or '') for v in (f.get('places') or {}).values() for x in v} | \
            {kr.norm(x.get('name_local') or '') for v in (f.get('places') or {}).values() for x in v}
    for x in d.get('nearby') or []:
        if kr.norm(x.get('name') or '') not in known and '[CONFIRM' not in str(x):
            warns.append(f'"{x.get("name")}" is not in the brief\'s places: check it')
    text = kr.norm(' '.join(_parts(d)))
    left = [k for k in f.get('unmet') or f.get('landmark_keywords') or [] if not _w(k) & _w(text)]
    if left:
        warns.append('landmark keywords not used: ' + ', '.join(f'"{k}"' for k in left[:4]))
    if '[CONFIRM' in ' '.join(_parts(d)):
        warns.append('[CONFIRM]: this text waits until the hotel confirms the distances')
    return errs, warns


def _html_of(d):
    e = lambda s: _html.escape(str(s or '').strip(), quote=False)  # noqa: E731
    out = [f'<h1>{e(d["h1"])}</h1>', f'<p>{e(d["intro"])}</p>']
    if d.get('address'):
        out.append(f'<p>{e(d["address"])}</p>')
    if d.get('getting_here'):
        out.append('<ul>' + ''.join(f'<li><strong>{e(x.get("from"))}</strong>: {e(x.get("how"))}</li>'
                                    for x in d['getting_here']) + '</ul>')
    if d.get('nearby'):
        out.append('<ul>' + ''.join(f'<li>{e(x.get("name"))}: {e(x.get("distance"))}</li>' for x in d['nearby'])
                   + '</ul>')
    return '\n'.join(out)


def build_items(d, f, ctx):
    why = d.get('why', '')
    caps = ctx.caps
    if f['code'] in ('loc_no_map', 'loc_no_address'):
        return [common.item(f, 'manual', '', f.get('manual') or f['detail'], why, caps)]
    if f['code'] == 'loc_distance':
        if d.get('accept'):
            return [common.item(f, 'manual', '', STEPS['distance'].format(fig=', '.join(f.get('figures') or [])),
                                why, caps)]
        pid = f.get('post_id')
        if not pid and caps and caps.get('connected'):
            pid = (capabilities.resolve_urls(caps, [f['url']]).get(f['url']) or {}).get('post_id')
        return [common.item(f, 'text', d['old'], d['new'].strip(), why, caps, checks={'post_id': pid})]
    title = f'Location - {f.get("to_hotel") or f["hotel"]} ({f["lang"]}, new)'
    content = _html_of(d)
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
        f"Read every page of each hotel in every language on {kr.day_text(chk['generated_on'])}.",
        'Each hotel needs, in every language, a page or section on getting here and what is nearby, a map and its '
        'address; landmark keywords from the keyword map should be mentioned.',
        'Nearby places come from OpenStreetMap. Distances and travel times are only written when the hotel has '
        'confirmed them; until then they are marked [CONFIRM].',
        'New text is saved as a draft for a Chrome task, never published directly.']
    return c['method']


register(Activity(
    name=NAME, label='Location', operations=('create_post', 'write_content'), needs_keywords=False, check=check,
    worklist=worklist, validate=validate, to_items=to_items, rules=RULES, fields=('draft', 'text'), plain=PLAIN,
    status_label='Location problems', unit='hotel and language', **common.hooks(),
    doc={**common.DOC, 'method': _method}))
