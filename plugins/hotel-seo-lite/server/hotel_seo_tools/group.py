"""Sites: a single hotel on its own domain, or a hotel group (many hotels as sections of one site, e.g.
/hotels-apartments/rose-park-albarsha/), in one or more languages (subfolders: /ar/, /ru/...).

site.json (in <domain>/) is the registry every other step reads. Version 2:
{
  "version": 2,
  "type": "single" | "group",
  "group": {"name", "site", "gsc_property", "ga4_property"},
  "languages": {"mode": "subfolder", "plugin": "wpml", "default": "en",
                "list": [{"code": "en", "prefix": "/"}, {"code": "ar", "prefix": "/ar/"}]},
  "hotels": [{"slug", "name", "city", "destination", "country": "AE",
              "paths": {"en": ["/hotels/x/"], "ar": ["/ar/hotels/x/"]},
              "markets": [{"country": "GB", "lang": "en"}], "gbp_location", "mirai_id", "booking_com_url",
              "gsc_property", "ga4_property", "review_signoff"?, "review_contact"?, "confirmed": true}],
  "confirmed_on": "yyyy-mm-dd"
}
Older runs (site.json v1 with "paths": [...] per hotel, or group.json) are still read: load() upgrades them in memory
(paths list -> {default language: paths}, markets from the defaults) and save() always writes v2.

Single hotel (one hotel covering the whole domain, default-language paths ["/"]): everything sits directly in
<domain>/ (no group/, no hotels/, no Group Summary, no group batch). Group: site-wide work in <domain>/group/, each
hotel in <domain>/hotels/<slug>/. hotel_dir() and site_dir() give the right folder for either kind.

detect() proposes the hotels from a crawl (on the default-language pages, then each language's paths through the
translation clusters); Claude shows them to the user, who confirms; save() writes them. partition() gives every
crawled page its hotel (or "group"), language, translation cluster and page type.
"""
import json
import re
from collections import Counter, defaultdict
from datetime import date
from urllib.parse import urlparse

from . import languages as lng
from . import markets as mk
from . import paths
from .librecrawl import indexability, is_page, one_line, page_status, write_csv

VERSION = 2
HOTEL_TYPES = {'Hotel', 'LodgingBusiness', 'Resort', 'Motel', 'Hostel', 'BedAndBreakfast', 'Apartment',
               'ApartmentComplex', 'Accommodation', 'Suite', 'HotelRoom'}
# A whole property (a hotel of a group); room-level types (HotelRoom, Suite, Apartment, Accommodation) are not.
PROPERTY_TYPES = {'Hotel', 'LodgingBusiness', 'Resort', 'Motel', 'Hostel', 'BedAndBreakfast', 'ApartmentComplex'}
GROUP_PARENT_HINTS = re.compile(r'hotel|resort|propert|apartment|destination|our-|stay|location', re.I)
SKIP_SEGMENTS = {'wp-content', 'wp-json', 'wp-admin', 'feed', 'tag', 'category', 'author', 'page', 'blog', 'blogs',
                 'news', 'search', 'ar', 'en', 'ru', 'de', 'fr', 'zh', 'it', 'es',
                 # sections of ONE hotel, never hotels of a group
                 'room', 'rooms', 'suite', 'suites', 'accommodation', 'accommodations', 'apartments', 'apartment',
                 'offer', 'offers', 'packages', 'package', 'deals', 'dining', 'restaurant', 'restaurants', 'bar',
                 'events', 'event', 'meetings', 'weddings', 'gallery', 'facilities', 'amenities', 'spa', 'experiences'}
MIRAI_ID = re.compile(r'idtokenprovider=(\d+)')
NO_LANGUAGES = {'mode': 'none', 'plugin': 'unknown', 'default': 'en', 'list': [{'code': 'en', 'prefix': '/'}]}


def _path(u):
    return lng.path_of(u)


def _host(u):
    return lng.host_of(u)


def _types(block):
    nodes = block.get('@graph', [block]) if isinstance(block, dict) else block if isinstance(block, list) else []
    for n in nodes:
        if isinstance(n, dict):
            t = n.get('@type')
            for x in (t if isinstance(t, list) else [t]):
                if x:
                    yield x, n


def _load_crawl(crawl_dir):
    return lng.load_crawl(crawl_dir)


def _clean_name(t):
    """'Rose Park Al Barsha | Hotel In Sheikh Zayed Rd - Official Site' -> 'Rose Park Al Barsha'."""
    t = re.sub(r'\s+', ' ', str(t or '')).strip()
    t = re.split(r'\s[|–—]\s|\s-\s(?=official)', t, flags=re.I)[0]
    return re.sub(r'\s*[-|]?\s*official (web)?site\s*$', '', t, flags=re.I).strip()


def _info(langs_block):
    """A registry languages block ({default, list}) or a detect_languages result, as {default, languages}."""
    if 'languages' in langs_block:
        return langs_block
    return {'default': langs_block['default'], 'languages': langs_block['list']}


# ---------------------------------------------------------------- detect

def _sections(data, host, pages):
    """The hotel sections of a group site from the given (default-language) pages; [] for a single hotel."""
    by_path = {_path(u['url']): u for u in pages}
    children = defaultdict(set)
    for p in by_path:
        segs = [s for s in p.strip('/').split('/') if s]
        if len(segs) >= 2 and segs[0] not in SKIP_SEGMENTS:
            children['/' + segs[0] + '/'].add(segs[1])
    links_by_source = defaultdict(list)
    for l in data.get('links', []):
        links_by_source[l.get('source_url')].append(l.get('target_url') or '')
    candidates = []
    for parent, kids in children.items():
        if len(kids) < 2:
            continue
        for kid in sorted(kids):
            prefix = f'{parent}{kid}/'
            sect = [u for p, u in by_path.items() if p.startswith(prefix)]
            names, cities, countries, ids = Counter(), Counter(), Counter(), Counter()
            hotel_schema = 0
            for u in sect:
                for block in u.get('json_ld') or []:
                    for t, n in _types(block):
                        if t in PROPERTY_TYPES or t == 'LocalBusiness':
                            hotel_schema += 1
                            if n.get('name'):
                                names[str(n['name']).strip()] += 1
                            addr = n.get('address') if isinstance(n.get('address'), dict) else {}
                            if addr.get('addressLocality'):
                                cities[str(addr['addressLocality']).strip()] += 1
                            if addr.get('addressCountry'):
                                c = addr['addressCountry']
                                countries[str(c.get('name') if isinstance(c, dict) else c).strip()] += 1
                for target in links_by_source.get(u['url'], []):
                    for m in MIRAI_ID.findall(target):
                        ids[m] += 1
            score = (3 if hotel_schema else 0) + (2 if ids else 0) + (1 if len(sect) > 1 else 0) + \
                    (1 if GROUP_PARENT_HINTS.search(parent) else 0)
            if score < 3:
                continue
            title = _clean_name((by_path.get(prefix) or {}).get('h1') or (by_path.get(prefix) or {}).get('title')
                                or kid.replace('-', ' ').title())
            candidates.append({
                'slug': kid, 'name': names.most_common(1)[0][0] if names else re.sub(r'\s+', ' ', str(title)).strip(),
                'paths': [prefix], 'city': cities.most_common(1)[0][0] if cities else '',
                'country': countries.most_common(1)[0][0] if countries else '',
                'mirai_id': ids.most_common(1)[0][0] if ids else '', 'mirai_ids_seen': dict(ids),
                'booking_com_url': '', 'pages': len(sect), 'hotel_schema_blocks': hotel_schema,
                'parent': parent, 'confidence': 'high' if score >= 5 else 'medium'})
    # Keep the parent with the most hotel-like sections (avoid e.g. /blog/<post>/ false positives).
    best_parent = Counter(c['parent'] for c in candidates if c['confidence'] == 'high').most_common(1)
    if best_parent:
        candidates = [c for c in candidates if c['parent'] == best_parent[0][0] or c['confidence'] == 'high']
    return candidates


def _single(data, host, pages):
    ids = Counter(m for l in data.get('links', []) for m in MIRAI_ID.findall(l.get('target_url') or ''))
    names, cities, countries = Counter(), Counter(), Counter()
    for u in pages:
        for block in u.get('json_ld') or []:
            for t, n in _types(block):
                if t in PROPERTY_TYPES and n.get('name'):
                    names[str(n['name']).strip()] += 1
                    addr = n.get('address') if isinstance(n.get('address'), dict) else {}
                    if addr.get('addressLocality'):
                        cities[str(addr['addressLocality']).strip()] += 1
                    if addr.get('addressCountry'):
                        c = addr['addressCountry']
                        countries[str(c.get('name') if isinstance(c, dict) else c).strip()] += 1
    return [{'slug': re.sub(r'[^a-z0-9]+', '-', host.split('.')[0]).strip('-'),
             'name': names.most_common(1)[0][0] if names else host, 'paths': ['/'],
             'city': cities.most_common(1)[0][0] if cities else '',
             'country': countries.most_common(1)[0][0] if countries else '',
             'mirai_id': ids.most_common(1)[0][0] if ids else '', 'mirai_ids_seen': dict(ids), 'booking_com_url': '',
             'pages': len(pages), 'hotel_schema_blocks': sum(names.values()), 'parent': '/', 'confidence': 'high'}]


def _common_dir(ps):
    """Longest common folder of some paths: ['/ru/a/b/', '/ru/a/c/'] -> '/ru/a/'."""
    parts = [p.strip('/').split('/') for p in ps]
    out = []
    for segs in zip(*parts):
        if len(set(segs)) != 1:
            break
        out.append(segs[0])
    return '/' + '/'.join(out) + '/' if out else '/'


def _lang_paths(prefix, info, cl):
    """{lang: [path]} for a hotel whose default-language path is prefix, through the translation clusters: the
    translation of the hotel's own root page, else the common folder of its translated sub-pages."""
    default = info['default']
    lang_prefix = {l['code']: l['prefix'] for l in info['languages']}
    out = {default: [prefix]}
    root, members = None, defaultdict(list)
    for c in cl['clusters']:
        dm = [m['path'] for m in c['members'] if m['lang'] == default]
        if not any(p.startswith(prefix) for p in dm):
            continue
        is_root = prefix in dm
        for m in c['members']:
            if m['lang'] == default:
                continue
            if is_root:
                root = root or {}
                root.setdefault(m['lang'], m['path'])
            members[m['lang']].append(m['path'])
    for code in lang_prefix:
        if code == default:
            continue
        if root and code in root:
            out[code] = [root[code]]
            continue
        ms = members.get(code) or []
        if len(ms) >= 2:
            common = _common_dir(ms)
            if len(common.strip('/').split('/')) > len(lang_prefix[code].strip('/').split('/')):
                out[code] = [common]
    return out


def detect(crawl_dir, info=None, cl=None):
    """Propose the hotels of a site from its crawl: on the default-language pages, sections under one parent path
    that carry Hotel schema, booking-engine links or their own sub-pages (else one hotel covering the whole site);
    then each hotel's paths in every language through the translation clusters, its page count per language, and
    its proposed destination and source markets. Returns {'site', 'type', 'languages', 'hotels', 'warnings'}."""
    data, host, pages = _load_crawl(crawl_dir)
    info = info or lng.load_or_detect(crawl_dir)
    cl = cl or lng.load_or_cluster(crawl_dir, info)
    default = info['default']
    default_pages = [u for u in pages if lng.lang_of_path(_path(u['url']), info) == default]
    hotels = _sections(data, host, default_pages)
    single = not hotels
    if single:
        hotels = _single(data, host, default_pages)
    codes = [l['code'] for l in info['languages']]
    for h in hotels:
        if single:
            h['paths'] = {l['code']: [l['prefix']] for l in info['languages']}
        else:
            h['paths'] = _lang_paths(h['paths'][0], info, cl)
    reg = {'version': VERSION, 'type': 'single' if single else 'group',
           'languages': {'default': default, 'list': [{'code': l['code'], 'prefix': l['prefix']}
                                                      for l in info['languages']]},
           'hotels': hotels}
    owners = assign(data, pages, reg, info, cl)[0]
    counts = defaultdict(Counter)
    for u in pages:
        p = _path(u['url'])
        counts[owners[u['url']]][lng.lang_of_path(p, info)] += 1
    warnings = list(info.get('warnings') or [])
    for h in hotels:
        h['pages_by_lang'] = {c: counts[h['slug']].get(c, 0) for c in codes if counts[h['slug']].get(c)}
        h['pages'] = sum(h['pages_by_lang'].values())
        h['missing_languages'] = [c for c in codes if c not in h['paths'] or not counts[h['slug']].get(c)]
        for c in list(h['paths']):
            if c not in h['pages_by_lang']:
                h['paths'].pop(c)
        for c in h['missing_languages']:
            warnings.append(f'{h["name"]} has no {lng.NAMES.get(c, c)} pages: {lng.NAMES.get(c, c)} is left out for '
                            'this hotel.')
        cc = mk.country_code(h.get('country'))
        h['country_code'] = cc
        h['destination'], h['markets'] = mk.defaults(h.get('city'), cc or h.get('country'), h.get('name', ''),
                                                    langs=list(h['pages_by_lang']))
    return {'site': f'https://{host}', 'type': reg['type'], 'pages': len(pages),
            'languages': {k: info[k] for k in ('mode', 'plugin', 'default', 'languages', 'x_default')
                          if k in info},
            'hotels': hotels, 'warnings': warnings,
            'note': 'Proposed from the crawl. Show the user one table (hotel | city | country | languages with page '
                    'counts | proposed markets) and the warnings; ask them to confirm or correct names, countries and '
                    'markets; then call save_group with the languages block.'}


# ---------------------------------------------------------------- registry

REGISTRY, LEGACY = 'site.json', 'group.json'


def file_for(group_dir):
    """site.json, or an older run's group.json when only that exists."""
    d = paths.resolve(group_dir)
    return d / LEGACY if not (d / REGISTRY).exists() and (d / LEGACY).exists() else d / REGISTRY


def default_lang(reg):
    return ((reg or {}).get('languages') or {}).get('default') or 'en'


def default_paths(h, reg=None):
    """A hotel's default-language paths (a v1 hotel's plain list as it is)."""
    ps = h.get('paths') or ['/']
    if isinstance(ps, dict):
        return ps.get(default_lang(reg)) or next(iter(ps.values()), ['/'])
    return ps


def all_paths(h):
    """Every path of a hotel, in every language."""
    ps = h.get('paths') or []
    return [p for v in ps.values() for p in v] if isinstance(ps, dict) else list(ps)


def is_single(reg):
    """One hotel covering the whole domain (no group sections)."""
    if not reg:
        return False
    if reg.get('type') in ('single', 'group'):
        return reg['type'] == 'single'
    hs = reg.get('hotels') or []
    return len(hs) == 1 and default_paths(hs[0], reg) == ['/']


def _norm_path(p):
    p = str(p).strip()
    p = p if p.startswith('/') else '/' + p
    return p if p.endswith('/') else p + '/'


def _norm_languages(block):
    if not block:
        return json.loads(json.dumps(NO_LANGUAGES))
    lst = block.get('list') or block.get('languages') or []
    clean = []
    for l in lst:
        code = lng.norm(l.get('code'))
        if not re.fullmatch(r'[a-z]{2}', code):
            raise ValueError(f'a language needs a 2-letter code (got {l.get("code")!r})')
        clean.append({'code': code, 'prefix': _norm_path(l.get('prefix') or '/')})
    default = lng.norm(block.get('default') or (clean[0]['code'] if clean else 'en'))
    if not any(l['code'] == default for l in clean):
        clean.insert(0, {'code': default, 'prefix': '/'})
    if len({l['code'] for l in clean}) != len(clean):
        raise ValueError('each language can only be listed once')
    return {'mode': block.get('mode') or ('subfolder' if len(clean) > 1 else 'none'),
            'plugin': block.get('plugin') or 'unknown', 'default': default,
            'list': sorted(clean, key=lambda l: (l['code'] != default, l['code']))}


def upgrade(reg):
    """A v1 registry (or group.json) as v2, in memory: paths list -> {default language: paths}, languages block,
    destination and markets from the defaults."""
    if reg.get('version') == VERSION:
        return reg
    out = dict(reg)
    out['languages'] = _norm_languages(reg.get('languages'))
    default = out['languages']['default']
    hotels = []
    for h in reg.get('hotels') or []:
        h = dict(h)
        if not isinstance(h.get('paths'), dict):
            h['paths'] = {default: [_norm_path(p) for p in (h.get('paths') or ['/'])]}
        if not h.get('markets'):
            h['destination'], h['markets'] = mk.defaults(h.get('city'), h.get('country'), h.get('name', ''),
                                                        langs=list(h['paths']))
        h.setdefault('destination', mk.destination(h.get('city'), h.get('name', '')))
        h.setdefault('gbp_location', '')
        hotels.append(h)
    out['hotels'] = hotels
    out.setdefault('type', 'single' if is_single(out) else 'group')
    out['version'] = VERSION
    out['upgraded_from'] = reg.get('version', 1)
    return out


def load(group_dir):
    f = file_for(group_dir)
    if not f.exists():
        return None
    reg = json.loads(f.read_text(encoding='utf-8'))
    reg.setdefault('type', 'single' if is_single(reg) else 'group')
    return upgrade(reg)


def hotel_dir(group_dir, slug, reg=None):
    """Where a hotel's files live: <domain>/ for a single hotel, <domain>/hotels/<slug>/ in a group."""
    reg = reg if reg is not None else load(group_dir)
    d = paths.resolve(group_dir)
    return d if is_single(reg) else d / 'hotels' / slug


def site_dir(group_dir, reg=None):
    """Where site-wide work lives: <domain>/ for a single hotel, <domain>/group/ for a group."""
    reg = reg if reg is not None else load(group_dir)
    d = paths.resolve(group_dir)
    return d if is_single(reg) else d / 'group'


def save(group_dir, group, hotels, languages=None):
    """Validate and write site.json (always v2). languages: the detect_languages result or a registry languages
    block (default: the saved one, else one language at "/"). Each hotel's paths: {lang: [paths]} or, as before, a
    plain list (= the default language). markets: [{country, lang}] (default: the destination's). One hotel covering
    the whole domain (default paths ["/"]) is a single-hotel site: no hotels/ folders. Returns the saved registry."""
    old = load(group_dir)
    langs = _norm_languages(languages if languages is not None else (old or {}).get('languages'))
    default = langs['default']
    prefix = {l['code']: l['prefix'] for l in langs['list']}
    seen, clean = set(), []
    for h in hotels:
        slug = re.sub(r'[^a-z0-9-]+', '-', str(h.get('slug', '')).lower()).strip('-')
        if not slug or slug in seen:
            raise ValueError(f'every hotel needs a unique slug (got {h.get("slug")!r})')
        seen.add(slug)
        raw = h.get('paths') or {}
        raw = raw if isinstance(raw, dict) else {default: raw}
        ps = {}
        for code, lst in raw.items():
            code = lng.norm(code)
            if code not in prefix:
                raise ValueError(f'hotel {slug}: {code} is not one of the site\'s languages '
                                 f'({", ".join(prefix)}); add the language first')
            lst = [_norm_path(p) for p in (lst if isinstance(lst, list) else [lst]) if str(p).strip()]
            if lst:
                ps[code] = lst
        if not ps.get(default):
            raise ValueError(f'hotel {slug} has no {lng.NAMES.get(default, default)} (main language) paths')
        bc = (h.get('booking_com_url') or '').strip()
        if bc and 'booking.com/hotel/' not in bc:
            raise ValueError(f'hotel {slug}: {bc} is not a Booking.com hotel page URL (…booking.com/hotel/…)')
        country = h.get('country', '')
        cc = mk.country_code(country)
        dest = h.get('destination') or mk.destination(h.get('city'), h.get('name', ''))
        markets = mk.clean(h['markets']) if h.get('markets') else mk.defaults(h.get('city'), cc or country,
                                                                              h.get('name', ''), langs=list(ps))[1]
        clean.append({'slug': slug, 'name': h.get('name', slug), 'city': h.get('city', ''), 'destination': dest,
                      'country': cc or country, 'paths': ps, 'markets': markets,
                      'gbp_location': h.get('gbp_location', ''), 'mirai_id': str(h.get('mirai_id') or ''),
                      'booking_com_url': bc, 'gsc_property': h.get('gsc_property', ''),
                      'ga4_property': h.get('ga4_property', ''),
                      # optional, for Google review replies: the sign-off ("Ahmed, Guest Relations Manager") and the
                      # contact a complaint reply may give (an email or phone the hotel wants guests to use)
                      **{k: str(h[k]).strip() for k in ('review_signoff', 'review_contact') if str(h.get(k) or '').strip()},
                      'confirmed': bool(h.get('confirmed', True))})
    single = len(clean) == 1 and clean[0]['paths'][default] == ['/']
    if not single and any(h['paths'][default] == ['/'] for h in clean):
        raise ValueError('a group needs each hotel\'s own path (e.g. /hotels/<hotel>/); "/" is only for a single-hotel '
                         'site')
    reg = {'version': VERSION, 'type': 'single' if single else 'group',
           'group': {'name': group.get('name', ''), 'site': group.get('site', ''),
                     'gsc_property': group.get('gsc_property', ''), 'ga4_property': group.get('ga4_property', ''),
                     # languages whose on-page changes need the language named in the approval ("approve ar")
                     'review_required': sorted({lng.norm(x) for x in (group.get('review_required') if 'review_required'
                                               in group else ((old or {}).get('group') or {}).get('review_required'))
                                               or [] if str(x).strip()}),
                     # 'off': image descriptions stay in the main language on purpose (one shared media item)
                     **({'media_translation': mt} if (mt := str(group.get('media_translation') if 'media_translation'
                        in group else ((old or {}).get('group') or {}).get('media_translation') or '').strip().lower())
                        in ('off', 'on') else {})},
           'languages': langs, 'hotels': clean, 'confirmed_on': date.today().isoformat()}
    d = paths.resolve(group_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / REGISTRY).write_text(json.dumps(reg, indent=1, ensure_ascii=False), encoding='utf-8')
    if not single:
        for h in clean:
            (d / 'hotels' / h['slug']).mkdir(parents=True, exist_ok=True)
    return reg


# ---------------------------------------------------------------- ownership

def hotel_for(url, reg, info=None):
    """The slug of the hotel that owns a URL, or 'group': the hotel's own paths in the page's language first
    (translated slugs), else the path without its language prefix against the default-language paths. Longest
    match wins."""
    reg = upgrade(reg)
    info = info or _info(reg['languages'])
    p = _path(url)
    lang = lng.lang_of_path(p, info)
    for candidates, path in ((lambda h: h['paths'].get(lang, []), p),
                             (lambda h: h['paths'].get(info['default'], []),
                              lng.strip_prefix(p, [l['prefix'] for l in info['languages']]))):
        best, best_len = 'group', -1
        for h in reg['hotels']:
            for prefix in candidates(h):
                if path.startswith(prefix) and len(prefix) > best_len:
                    best, best_len = h['slug'], len(prefix)
        if best != 'group':
            return best
    return 'group'


def assign(data, pages, reg, info, cl):
    """(owner by URL, moved shared pages): path ownership, then translation clusters (every page of a cluster goes
    to the cluster's owner: its default-language page's hotel, else the most common hotel), then shared post types
    (/room/<name>/ outside every hotel's path) linked from one hotel's pages only."""
    owner = {u['url']: hotel_for(u['url'], reg, info) for u in pages}
    by_path = {_path(u): u for u in owner}

    def settle(c):
        ms = [by_path.get(m['path']) for m in c['members']]
        ms = [m for m in ms if m in owner]
        dm = [owner[by_path[m['path']]] for m in c['members']
              if m['lang'] == info['default'] and by_path.get(m['path']) in owner]
        dm = [o for o in dm if o != 'group']
        votes = Counter(owner[m] for m in ms if owner[m] != 'group')
        o = dm[0] if dm else (votes.most_common(1)[0][0] if votes else 'group')
        for m in ms:
            owner[m] = o

    for c in cl['clusters']:
        settle(c)
    # Shared post types (e.g. /room/<name>/, /offer/<name>/) sit outside every hotel's path. A page like that belongs
    # to a hotel when the only hotel pages linking to it are that hotel's (group pages and menus linking everywhere
    # don't count); otherwise it stays with the group.
    linked_from = defaultdict(set)
    for l in data.get('links', []):
        src, dst = l.get('source_url'), l.get('target_url')
        if dst in owner and owner[dst] == 'group' and src in owner and owner[src] != 'group':
            linked_from[dst].add(owner[src])
    moved = {}
    for u, hotels in linked_from.items():
        if len(hotels) == 1:
            owner[u] = moved[u] = next(iter(hotels))
    if moved:
        cid = cl.get('page_cluster', {})
        touched = {cid[u] for u in moved if u in cid}
        for c in cl['clusters']:
            if c['id'] in touched:
                settle(c)
    return owner, moved


def partition(crawl_dir, group_dir):
    """Give every crawled page its hotel (slug or 'group'), language, translation cluster and page type. Writes
    <crawl>/pages.csv, translations.json (from the confirmed languages), partition.json {slug: [urls]} and
    partition-lang.json {slug: {lang: [urls]}}."""
    reg = load(group_dir)
    if not reg:
        raise FileNotFoundError(f'no site.json in {paths.resolve(group_dir)}: run detect_hotels + save_group first')
    data, host, pages = _load_crawl(crawl_dir)
    info = _info(reg['languages'])
    cl = lng.clusters(crawl_dir, info)
    owner, moved = assign(data, pages, reg, info, cl)
    home_paths = {l['prefix'] for l in info['languages']} | {p for h in reg['hotels'] for p in all_paths(h)}
    rows, out, by_lang = [], defaultdict(list), defaultdict(lambda: defaultdict(list))
    for u in pages:
        p = _path(u['url'])
        lang = lng.lang_of_path(p, info)
        o = owner[u['url']]
        idx, _why = indexability(u, host)
        rows.append({'url': u['url'], 'hotel': o, 'lang': lang, 'cluster': cl['page_cluster'].get(u['url'], ''),
                     'page_type': lng.page_type(u['url'], u, info, home_paths), 'status': page_status(u),
                     'title': one_line(u.get('title')), 'h1': one_line(u.get('h1')),
                     'indexable': idx == 'Indexable'})
        out[o].append(u['url'])
        by_lang[o][lang].append(u['url'])
    d = paths.resolve(crawl_dir)
    write_csv(d / 'pages.csv', ['url', 'hotel', 'lang', 'cluster', 'page_type', 'status', 'title', 'h1', 'indexable'],
              sorted(rows, key=lambda r: (r['hotel'], r['lang'], r['url'])))
    out = {k: sorted(v) for k, v in out.items()}
    by_lang = {k: {l: sorted(us) for l, us in v.items()} for k, v in by_lang.items()}
    (d / 'partition-shared-pages.json').write_text(json.dumps(moved, indent=1, ensure_ascii=False), encoding='utf-8')
    (d / 'partition.json').write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding='utf-8')
    (d / 'partition-lang.json').write_text(json.dumps(by_lang, indent=1, ensure_ascii=False), encoding='utf-8')
    return {'file': str(d / 'partition.json'), 'pages_csv': str(d / 'pages.csv'),
            'translations': str(d / 'translations.json'), 'pages': {k: len(v) for k, v in out.items()},
            'pages_by_lang': {k: {l: len(us) for l, us in v.items()} for k, v in by_lang.items()},
            'page_types': dict(Counter(r['page_type'] for r in rows).most_common())}


def pages_of(crawl_dir, slug, lang=None):
    """URLs of one hotel (or 'group') from partition.json, or of one language from partition-lang.json."""
    d = paths.resolve(crawl_dir)
    if lang:
        f = d / 'partition-lang.json'
        return json.loads(f.read_text(encoding='utf-8')).get(slug, {}).get(lang, []) if f.exists() else []
    f = d / 'partition.json'
    return json.loads(f.read_text(encoding='utf-8')).get(slug, []) if f.exists() else []


def page_rows(crawl_dir):
    """pages.csv as a list of dicts ([] before partition_crawl has run)."""
    import csv
    f = paths.resolve(crawl_dir) / 'pages.csv'
    if not f.exists():
        return []
    with open(f, encoding='utf-8-sig', newline='') as fh:
        return list(csv.DictReader(fh))


# ---------------------------------------------------------------- show / edit (site command)

def table(reg):
    """site.json as a readable markdown table."""
    reg = upgrade(reg)
    langs = reg['languages']
    lines = [f"**{reg['group'].get('name') or reg['group'].get('site')}** ({reg['type']}). Languages: " +
             ', '.join(f"{lng.NAMES.get(l['code'], l['code'])} `{l['prefix']}`" for l in langs['list']) +
             f" (main: {langs['default']}; {langs.get('mode')}, {langs.get('plugin')})", '',
             '| Hotel | City | Country | Paths by language | Markets |', '|---|---|---|---|---|']
    for h in reg['hotels']:
        ps = '<br>'.join(f"{c}: {', '.join(v)}" for c, v in h['paths'].items())
        ms = ', '.join(f"{m['country']}/{m['lang']}" for m in h.get('markets') or [])
        lines.append(f"| {h['name']} (`{h['slug']}`) | {h.get('city', '')} | {h.get('country', '')} | {ps} | {ms} |")
    return '\n'.join(lines)


def edit(group_dir, changes):
    """Apply edits to site.json and save it. changes (all optional):
    add_market [{hotel, country, lang}], remove_market [{hotel, country, lang}], rename_hotel [{hotel, name}],
    set_paths [{hotel, lang, paths}] (empty paths = drop that language for the hotel), add_language [{code, prefix}],
    set_field [{hotel, field, value}] for city, country, destination, mirai_id, booking_com_url, gbp_location,
    gsc_property, ga4_property, review_signoff, review_contact (an empty value removes the last two);
    review_required [lang codes] (on-page changes in these languages need the language named in the user's
    approval); media_translation "off" | "on" | "" (off: image descriptions stay in the main language on purpose).
    Returns (registry, what changed, whether pages must be partitioned again)."""
    reg = load(group_dir)
    if not reg:
        raise FileNotFoundError(f'no site.json in {paths.resolve(group_dir)}: run initiate-seo first')
    hotels = [dict(h, markets=list(h.get('markets') or []), paths=dict(h['paths'])) for h in reg['hotels']]
    langs = dict(reg['languages'], list=list(reg['languages']['list']))
    by_slug = {h['slug']: h for h in hotels}
    done, repartition = [], False

    def hotel(ref):
        h = by_slug.get(ref) or next((x for x in hotels if x['name'].lower() == str(ref).lower()), None)
        if not h:
            raise ValueError(f'no hotel {ref!r} (hotels: {", ".join(by_slug)})')
        return h

    for c in changes.get('add_language') or []:
        code = lng.norm(c.get('code'))
        if any(l['code'] == code for l in langs['list']):
            raise ValueError(f'{code} is already a language of this site')
        langs['list'].append({'code': code, 'prefix': _norm_path(c.get('prefix') or f'/{code}/')})
        langs['mode'] = 'subfolder'
        done.append(f'added language {code} at {langs["list"][-1]["prefix"]}')
        repartition = True
    for c in changes.get('add_market') or []:
        h = hotel(c.get('hotel'))
        m = mk.clean([c])[0]
        if m not in h['markets']:
            h['markets'].append(m)
            done.append(f"{h['name']}: added market {m['country']}/{m['lang']}")
    for c in changes.get('remove_market') or []:
        h = hotel(c.get('hotel'))
        m = mk.clean([c])[0]
        if m in h['markets']:
            h['markets'].remove(m)
            done.append(f"{h['name']}: removed market {m['country']}/{m['lang']}")
    for c in changes.get('rename_hotel') or []:
        h = hotel(c.get('hotel'))
        done.append(f"renamed {h['name']} to {c['name']}")
        h['name'] = c['name']
    for c in changes.get('set_paths') or []:
        h = hotel(c.get('hotel'))
        code = lng.norm(c.get('lang'))
        ps = [p for p in (c.get('paths') or []) if str(p).strip()]
        if ps:
            h['paths'][code] = ps
            done.append(f"{h['name']}: {code} paths set to {', '.join(_norm_path(p) for p in ps)}")
        else:
            h['paths'].pop(code, None)
            done.append(f"{h['name']}: {code} left out")
        repartition = True
    allowed = {'city', 'country', 'destination', 'mirai_id', 'booking_com_url', 'gbp_location', 'gsc_property',
               'ga4_property', 'review_signoff', 'review_contact'}
    for c in changes.get('set_field') or []:
        h = hotel(c.get('hotel'))
        if c.get('field') not in allowed:
            raise ValueError(f'field must be one of {", ".join(sorted(allowed))}')
        h[c['field']] = c.get('value', '')
        done.append(f"{h['name']}: {c['field']} = {c.get('value', '')}")
    grp = dict(reg['group'])
    if 'review_required' in changes:
        codes = [lng.norm(x) for x in changes.get('review_required') or [] if str(x).strip()]
        unknown = [c for c in codes if c not in {l['code'] for l in langs['list']}]
        if unknown:
            raise ValueError(f'{", ".join(unknown)}: not a language of this site')
        grp['review_required'] = codes
        done.append('languages that need a named approval: ' + (', '.join(codes) or 'none'))
    if 'media_translation' in changes:
        v = str(changes.get('media_translation') or '').strip().lower()
        if v not in ('off', 'on', ''):
            raise ValueError('media_translation is "off" (image descriptions only in the main language, on purpose), '
                             '"on" or "" (not decided)')
        grp['media_translation'] = v
        done.append('media translation: ' + (v or 'not decided'))
    saved = save(group_dir, grp, hotels, langs)
    return saved, done, repartition


def latest_crawl(group_dir):
    """The newest <domain>/crawl-<date>/ folder with a crawl.json, or None."""
    d = paths.resolve(group_dir)
    crawls = sorted((p for p in d.glob('crawl-*') if (p / 'crawl.json').exists()), key=lambda p: p.name)
    return crawls[-1] if crawls else None
