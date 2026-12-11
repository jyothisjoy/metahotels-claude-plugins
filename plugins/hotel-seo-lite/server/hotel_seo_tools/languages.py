"""Languages of a hotel site, translations between its pages, and what kind of page each one is.

Only subfolder sites (/ar/, /ru/, /de/... from WPML, Polylang or TranslatePress) are handled. Subdomain, ccTLD and
JavaScript translation (Weglot, GTranslate) setups are detected and reported in plain words, never silently
mis-handled.

detect(crawl_dir)      -> {mode, plugin, default, languages, x_default, warnings}; writes <crawl>/languages.json
clusters(crawl_dir)    -> translation clusters (pages that are translations of each other); writes
                          <crawl>/translations.json
page_type(...)         -> home, rooms, room, dining, offers, ... from URL words (in every language), schema and H1

Translated pages can have translated slugs (/ru/oteli/...), so translations are matched with hreflang first; the
"same path after the language prefix" rule is only a fallback for pages without hreflang, and every link says how it
was found so the audit can flag missing hreflang.
"""
import json
import re
from collections import Counter, defaultdict
from urllib.parse import unquote, urlparse

from . import paths

MIN_PAGES = 3          # a language counts only with at least this many crawled pages
PREFIX = re.compile(r'^[a-z]{2}(?:[-_][a-z0-9]{2,4})?$', re.I)
UA = 'Mozilla/5.0 (compatible; MetaHotels-SEO-check/1.0)'

# ISO 639-1 codes. A two-letter first path segment is only taken for a language when the crawl backs it up (html
# lang / hreflang) or it is one of the common ones below, so "/go/" or "/my/" never become languages by accident.
COMMON = {'en', 'ar', 'ru', 'de', 'fr', 'it', 'es', 'pt', 'nl', 'pl', 'cs', 'uk', 'tr', 'fa', 'zh', 'ja', 'ko',
          'hi', 'ur', 'he', 'el', 'sv', 'da', 'no', 'nb', 'fi', 'hu', 'ro', 'bg', 'sk', 'sl', 'hr', 'sr', 'lt', 'lv',
          'et', 'kk', 'az', 'ka', 'hy', 'th', 'vi', 'id', 'ms', 'bn', 'ta'}
NAMES = {'en': 'English', 'ar': 'Arabic', 'ru': 'Russian', 'de': 'German', 'fr': 'French', 'it': 'Italian',
         'es': 'Spanish', 'pt': 'Portuguese', 'nl': 'Dutch', 'pl': 'Polish', 'cs': 'Czech', 'uk': 'Ukrainian',
         'tr': 'Turkish', 'fa': 'Persian', 'zh': 'Chinese', 'ja': 'Japanese', 'ko': 'Korean', 'hi': 'Hindi',
         'ur': 'Urdu', 'he': 'Hebrew', 'kk': 'Kazakh'}

# Translation plugins, from the homepage HTML (and the generator meta tag LibreCrawl keeps for every page).
PLUGINS = [  # (plugin, mode it implies, regex); first match wins: the server-side (folder) plugins come first, so a
    # leftover JavaScript tool never names the plugin of a site that has language folders
    ('wpml', None, r'\bWPML\b|sitepress-multilingual|wpml-ls|icl_lang'),
    ('polylang', None, r'polylang|\bpll_|pll-'),
    ('translatepress', None, r'translatepress|\btrp-|data-trp'),
    ('weglot', 'js', r'weglot'),
    ('gtranslate', 'js', r'gtranslate|translate\.google\.com/translate_a/element\.js|google_translate_element'),
]
# A shortcode printed as text ("[gtranslate]" in an Elementor shortcode widget) means its plugin is NOT active.
UNRENDERED_SHORTCODE = re.compile(r'\[(?:gtranslate|weglot[\w-]*|google[_-]translate[\w-]*)[^\]]*\]', re.I)


# ---------------------------------------------------------------- helpers

def norm(code):
    """'en-GB' -> 'en', 'zh_Hans' -> 'zh', 'x-default' -> 'x-default'."""
    c = str(code or '').strip().lower().replace('_', '-')
    return c if c == 'x-default' else c.split('-')[0]


def host_of(u):
    return urlparse(u if '//' in u else 'https://' + u).netloc.lower().removeprefix('www.')


def path_of(u):
    """Decoded path with a trailing slash: 'https://x.com/ru/%D0%BE/?a=1' -> '/ru/о/'."""
    p = unquote(urlparse(u).path or '/')
    return p if p.endswith('/') else p + '/'


def first_segment(p):
    segs = [s for s in p.strip('/').split('/') if s]
    return segs[0] if segs else ''


def load_crawl(crawl_dir):
    """(data, host, pages): the crawl and its 200 HTML pages on the site's own host."""
    from .librecrawl import is_page
    data = json.loads((paths.resolve(crawl_dir) / 'crawl.json').read_text(encoding='utf-8'))
    start = (data.get('stats') or {}).get('baseUrl') or (data['urls'][0]['url'] if data.get('urls') else '')
    host = host_of(start)
    pages = [u for u in data.get('urls', []) if is_page(u) and host_of(u['url']) == host]
    return data, host, pages


def home_html(crawl_dir, site, fetch=True):
    """The homepage HTML, kept as <crawl>/home.html so a re-run (and the tests) read the same copy. Fetched once
    when missing; '' when it can't be fetched."""
    f = paths.resolve(crawl_dir) / 'home.html'
    if f.exists():
        return f.read_text(encoding='utf-8', errors='replace')
    if not fetch:
        return ''
    import requests
    try:
        r = requests.get(site, headers={'User-Agent': UA}, timeout=20)
        html = r.text if r.ok else ''
    except requests.RequestException:
        html = ''
    if html:
        f.write_text(html, encoding='utf-8')
    return html


def strip_prefix(p, prefixes):
    """'/ar/hotels/x/' -> '/hotels/x/' for prefixes ['/ar/', '/ru/']."""
    for pre in sorted(prefixes, key=len, reverse=True):
        if pre != '/' and p.startswith(pre):
            return '/' + p[len(pre):]
    return p


def lang_of_path(p, info):
    """The language a path is in, by its prefix (the default language when no other prefix matches)."""
    for l in sorted(info['languages'], key=lambda x: -len(x['prefix'])):
        if l['prefix'] != '/' and p.startswith(l['prefix']):
            return l['code']
    return info['default']


# ---------------------------------------------------------------- detect

def detect(crawl_dir, fetch=True, save=True):
    data, host, pages = load_crawl(crawl_dir)
    site = f'https://{host}/'
    warnings = []

    # hreflang entries, and where they point
    hl_codes = Counter()                    # normalised code -> entries
    hl_region = defaultdict(Counter)        # normalised code -> raw hreflang values seen
    hl_prefix = defaultdict(Counter)        # normalised code -> first path segment of the URLs it points to
    other_hosts = Counter()
    x_default = Counter()
    with_hreflang = 0
    for u in pages:
        entries = u.get('hreflang') or []
        if entries:
            with_hreflang += 1
        for e in entries:
            raw, href = e.get('lang') or '', e.get('url') or ''
            if not raw or not href:
                continue
            code = norm(raw)
            if code == 'x-default':
                x_default[href] += 1
                continue
            hl_codes[code] += 1
            hl_region[code][raw] += 1
            h = host_of(href)
            if h != host:
                other_hosts[h] += 1
            else:
                hl_prefix[code][first_segment(path_of(href))] += 1

    # candidate language prefixes from the URLs
    seg_pages = defaultdict(list)
    for u in pages:
        seg = first_segment(path_of(u['url']))
        if PREFIX.match(seg):
            seg_pages[seg.lower()].append(u)
    langs = []
    for seg, us in seg_pages.items():
        code = norm(seg)
        html_langs = Counter(norm(u.get('lang')) for u in us if u.get('lang'))
        backed = (html_langs and html_langs.most_common(1)[0][0] == code) or hl_prefix[code][seg] > 0 \
            or code in COMMON
        if not backed:
            continue
        if len(us) < MIN_PAGES:
            warnings.append(f'Only {len(us)} page(s) found under /{seg}/ ({NAMES.get(code, code)}): not counted as a '
                            f'language (it needs at least {MIN_PAGES}).')
            continue
        hreflang = hl_region[code].most_common(1)[0][0] if hl_region[code] else code
        langs.append({'code': code, 'prefix': f'/{seg}/', 'pages': len(us), 'hreflang': hreflang})
    prefixed = {l['prefix'] for l in langs}
    rest = [u for u in pages if '/' + first_segment(path_of(u['url'])).lower() + '/' not in prefixed]

    # default language: the one served at "/"
    home = next((u for u in pages if path_of(u['url']) == '/'), None)
    default = ''
    if home and home.get('lang'):
        default = norm(home['lang'])
    if not default and home:
        self_ref = [norm(e.get('lang')) for e in home.get('hreflang') or []
                    if host_of(e.get('url', '')) == host and path_of(e.get('url', '')) == '/'
                    and norm(e.get('lang')) != 'x-default']
        default = self_ref[0] if self_ref else ''
    if not default:
        rest_langs = Counter(norm(u.get('lang')) for u in rest if u.get('lang'))
        default = rest_langs.most_common(1)[0][0] if rest_langs else ''
    if not default:
        biggest = max(langs, key=lambda l: l['pages'], default=None)
        default = biggest['code'] if biggest and not rest else 'en'
        warnings.append(f'Could not tell the main language of the site; assuming {NAMES.get(default, default)}.')
    if any(l['code'] == default for l in langs):
        warnings.append(f'The main language ({NAMES.get(default, default)}) also has its own folder; pages there are '
                        'treated as the same language.')
    langs = [l for l in langs if l['code'] != default]
    hreflang_default = hl_region[default].most_common(1)[0][0] if hl_region[default] else default
    langs.insert(0, {'code': default, 'prefix': '/', 'pages': len(rest), 'hreflang': hreflang_default})

    # plugin and mode
    html = home_html(crawl_dir, site, fetch)
    generators = ' '.join({str(u.get('generator') or '') for u in pages})
    hay = UNRENDERED_SHORTCODE.sub(' ', html + ' ' + generators)
    plugin, js_mode = 'unknown', False
    for name, mode, rx in PLUGINS:
        if re.search(rx, hay, re.I):
            plugin, js_mode = name, mode == 'js'
            break

    sub_hosts = [h for h in other_hosts if h.endswith('.' + host.split('.', 1)[-1]) or h.endswith('.' + host)]
    if len(langs) > 1:
        mode = 'subfolder'
    elif other_hosts:
        mode = 'subdomain' if sub_hosts else 'cctld'
    elif js_mode:
        mode = 'js'
    else:
        mode = 'none'

    if mode == 'js':
        what = 'Weglot' if plugin == 'weglot' else 'Google Translate (GTranslate)'
        warnings.append(f'This site translates its pages with {what} in the browser (JavaScript): Google may not see '
                        'the translations. Only the main language is analysed.')
    elif js_mode:
        warnings.append(f'A JavaScript translation tool ({plugin}) is on the site as well as language folders; only '
                        'the folders are analysed.')
    if other_hosts:
        where = ', '.join(sorted(other_hosts)[:5])
        kind = 'subdomains' if sub_hosts else 'other domains'
        warnings.append(f'Some translations live on {kind} ({where}). Only this domain is analysed for now; those '
                        'languages are left out.')
    for code, n in hl_codes.items():
        if code not in {l['code'] for l in langs} and code not in {norm(h.split('.')[0]) for h in other_hosts}:
            warnings.append(f'hreflang mentions {NAMES.get(code, code)} ({code}) but the crawl found no '
                            f'{NAMES.get(code, code)} pages on this domain.')
    if len(langs) > 1 and pages:
        share = round(100 * with_hreflang / len(pages))
        if share < 90:
            warnings.append(f'Only {share}% of pages tell Google about their translations (hreflang). The rest are '
                            'matched by their address, which is less reliable.')

    out = {'mode': mode, 'plugin': plugin, 'default': default, 'languages': langs,
           'x_default': x_default.most_common(1)[0][0] if x_default else '', 'warnings': warnings, 'site': site}
    if save:
        (paths.resolve(crawl_dir) / 'languages.json').write_text(json.dumps(out, indent=1, ensure_ascii=False),
                                                                 encoding='utf-8')
    return out


def load_or_detect(crawl_dir, fetch=True):
    f = paths.resolve(crawl_dir) / 'languages.json'
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    return detect(crawl_dir, fetch=fetch)


# ---------------------------------------------------------------- translation clusters

def clusters(crawl_dir, info=None, save=True):
    """Group pages that are translations of each other. hreflang links (both ways or one way) first; pages without
    any hreflang link fall back to "same path after removing the language prefix". Every cluster has an id, every
    page is in at most one cluster, and each member says how it was found (hreflang | prefix-fallback)."""
    info = info or load_or_detect(crawl_dir)
    _, host, pages = load_crawl(crawl_dir)
    prefixes = [l['prefix'] for l in info['languages']]
    by_path = {}
    for u in pages:
        by_path.setdefault(path_of(u['url']), u['url'])
    lang = {p: lang_of_path(p, info) for p in by_path}

    parent = {p: p for p in by_path}

    def find(p):
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    via_hreflang = set()
    for u in pages:
        p = path_of(u['url'])
        for e in u.get('hreflang') or []:
            href = e.get('url') or ''
            if norm(e.get('lang')) == 'x-default' or host_of(href) != host:
                continue
            q = path_of(href)
            if q in by_path and q != p and lang[q] != lang[p]:
                parent[find(q)] = find(p)
                via_hreflang.update((p, q))

    groups = defaultdict(list)
    for p in by_path:
        if p in via_hreflang:
            groups[find(p)].append(p)
    found_by = {p: 'hreflang' for p in via_hreflang}

    # fallback: pages with no hreflang link, matched on the path without its language prefix
    by_stripped = {}
    for root, members in groups.items():
        for p in members:
            by_stripped.setdefault(strip_prefix(p, prefixes), root)
    loose = defaultdict(list)
    for p in by_path:
        if p in via_hreflang:
            continue
        s = strip_prefix(p, prefixes)
        root = by_stripped.get(s)
        if root and lang[p] not in {lang[m] for m in groups[root]}:
            groups[root].append(p)
            found_by[p] = 'prefix-fallback'
        else:
            loose[s].append(p)
    for s, members in loose.items():
        if len({lang[p] for p in members}) >= 2:
            groups[members[0]] = members
            for p in members:
                found_by[p] = 'prefix-fallback'

    order = {l['code']: i for i, l in enumerate(info['languages'])}
    out, page_cluster = [], {}
    for members in sorted(groups.values(), key=lambda ms: min(ms)):
        if len(members) < 2:
            continue
        cid = f'c{len(out) + 1:04d}'
        ms = sorted(members, key=lambda p: (order.get(lang[p], 99), p))
        out.append({'id': cid, 'members': [{'url': by_path[p], 'path': p, 'lang': lang[p], 'found_by': found_by[p]}
                                           for p in ms]})
        for p in ms:
            page_cluster[by_path[p]] = cid
    res = {'clusters': out, 'page_cluster': page_cluster,
           'counts': {'clusters': len(out), 'pages': len(page_cluster),
                      'by_hreflang': sum(1 for c in out for m in c['members'] if m['found_by'] == 'hreflang'),
                      'by_prefix_fallback': sum(1 for c in out for m in c['members']
                                                if m['found_by'] == 'prefix-fallback')}}
    if save:
        (paths.resolve(crawl_dir) / 'translations.json').write_text(json.dumps(res, indent=1, ensure_ascii=False),
                                                                    encoding='utf-8')
    return res


def load_or_cluster(crawl_dir, info=None):
    f = paths.resolve(crawl_dir) / 'translations.json'
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    return clusters(crawl_dir, info)


# ---------------------------------------------------------------- page types

# One table, easy to extend: (page type, URL words in any language, schema types, list/single pair).
# A "list" type becomes its single type when another path segment follows it (/rooms/deluxe/ -> room).
PAGE_TYPES = [
    ('rooms', {'rooms', 'room', 'suites', 'suite', 'accommodation', 'accommodations', 'apartments', 'apartment',
               'villas', 'chalets', 'zimmer', 'gastezimmer', 'gästezimmer', 'unterkunft', 'номера', 'номер',
               'комнаты', 'размещение', 'غرف', 'الغرف', 'غرفة', 'الإقامة', 'chambres', 'chambre', 'camere', 'pokoje',
               'pokoj', 'pokoje-hotelowe', 'pokoje-a-apartmany', 'habitaciones', 'odalar', 'kamers', 'номери'},
     {'HotelRoom', 'Suite', 'Room'}, 'room'),
    ('dining', {'dining', 'restaurant', 'restaurants', 'bar', 'bars', 'food', 'cuisine', 'ресторан', 'рестораны',
                'restaurants-bars', 'essen', 'gastronomie', 'kulinarik', 'مطاعم', 'مطعم', 'المطاعم', 'ristoranti',
                'ristorante', 'restauracja', 'restaurace', 'restoranlar'},
     {'Restaurant', 'FoodEstablishment', 'BarOrPub', 'CafeOrCoffeeShop'}, None),
    ('offers', {'offers', 'offer', 'deals', 'deal', 'packages', 'package', 'promotions', 'specials', 'angebote',
                'angebot', 'pauschalen', 'предложения', 'акции', 'спецпредложения', 'عروض', 'العروض', 'offerte',
                'ofertas', 'oferty', 'nabidky', 'kampanyalar'},
     {'Offer', 'AggregateOffer'}, 'offer'),
    ('meetings-events', {'meetings', 'meeting', 'events', 'event', 'conference', 'conferences', 'mice', 'business',
                         'banquets', 'tagungen', 'veranstaltungen', 'мероприятия', 'конференции', 'фуршеты',
                         'الفعاليات', 'فعاليات', 'مؤتمرات', 'الاجتماعات', 'اجتماعات', 'eventi', 'konferencje'},
     {'EventVenue'}, None),
    ('weddings', {'weddings', 'wedding', 'hochzeit', 'hochzeiten', 'свадьбы', 'свадьба', 'زفاف', 'حفلات-الزفاف',
                  'الأعراس', 'matrimoni', 'wesela', 'svatby'}, set(), None),
    ('spa-wellness', {'spa', 'wellness', 'fitness', 'gym', 'health-club', 'спа', 'велнес', 'фитнес', 'سبا',
                      'السبا', 'العافية', 'benessere'}, {'DaySpa', 'HealthClub', 'ExerciseGym'}, None),
    ('facilities', {'facilities', 'amenities', 'services', 'pool', 'pools', 'beach', 'leisure', 'activities',
                    'kids-club', 'ausstattung', 'einrichtungen', 'freizeit', 'удобства', 'услуги', 'инфраструктура',
                    'المرافق', 'مرافق', 'خدمات', 'الخدمات', 'servizi', 'udogodnienia'}, set(), None),
    ('gallery', {'gallery', 'galleries', 'photos', 'photo-gallery', 'media', 'galerie', 'bilder', 'галерея', 'фото',
                 'фотогалерея', 'معرض', 'معرض-الصور', 'الصور', 'galleria', 'galeria'}, {'ImageGallery'}, None),
    ('location', {'location', 'map', 'directions', 'getting-here', 'getting-there', 'how-to-get-here', 'lage',
                  'anfahrt', 'расположение', 'как-добраться', 'الموقع', 'موقعنا', 'posizione', 'lokalizacja'},
     set(), None),
    ('contact', {'contact', 'contact-us', 'contacts', 'kontakt', 'kontakte', 'контакты', 'связаться', 'اتصل-بنا',
                 'اتصل', 'تواصل-معنا', 'تواصل', 'contatti', 'contacto', 'kontakty', 'iletisim'}, {'ContactPage'},
     None),
    ('about', {'about', 'about-us', 'our-story', 'who-we-are', 'uber-uns', 'über-uns', 'ueber-uns', 'о-нас',
               'о-компании', 'об-отеле', 'من-نحن', 'عن', 'عنا', 'chi-siamo', 'o-nas', 'hakkimizda'}, {'AboutPage'},
     None),
    ('faq', {'faq', 'faqs', 'questions', 'help', 'haufige-fragen', 'häufige-fragen', 'вопросы', 'чаво',
             'الأسئلة-الشائعة', 'الأسئلة', 'domande-frequenti', 'sss'}, {'FAQPage'}, None),
    ('blog-list', {'blog', 'blogs', 'news', 'articles', 'stories', 'journal', 'insights', 'press', 'nachrichten',
                   'новости', 'блог', 'статьи', 'مدونة', 'المدونة', 'أخبار', 'الأخبار', 'notizie', 'aktualnosci'},
     {'Blog'}, 'blog-post'),
    ('legal', {'privacy', 'privacy-policy', 'terms', 'terms-and-conditions', 'terms-conditions', 'cookies',
               'cookie-policy', 'imprint', 'impressum', 'datenschutz', 'agb', 'legal', 'disclaimer', 'sitemap',
               'политика-конфиденциальности', 'конфиденциальность', 'الخصوصية', 'سياسة-الخصوصية', 'الشروط',
               'الشروط-والأحكام', 'privacy-policy-2'}, set(), None),
    ('careers', {'careers', 'career', 'jobs', 'vacancies', 'join-us', 'work-with-us', 'karriere', 'jobs-karriere',
                 'вакансии', 'карьера', 'وظائف', 'الوظائف', 'lavora-con-noi', 'kariera'}, {'JobPosting'}, None),
    ('booking', {'book', 'booking', 'book-now', 'reservation', 'reservations', 'reserve', 'buchen', 'buchung',
                 'бронирование', 'забронировать', 'حجز', 'احجز', 'احجز-الآن', 'prenota', 'rezerwacja'},
     {'ReserveAction'}, None),
]
SINGLE_SCHEMA = {'BlogPosting': 'blog-post', 'NewsArticle': 'blog-post', 'Article': 'blog-post'}
ALL_TYPES = [t for t, *_ in PAGE_TYPES] + ['home', 'room', 'offer', 'blog-post', 'other']


def _schema_types(u):
    out = set()
    for block in u.get('json_ld') or []:
        nodes = block.get('@graph', [block]) if isinstance(block, dict) else block if isinstance(block, list) else []
        for n in nodes:
            if isinstance(n, dict):
                t = n.get('@type')
                out.update(str(x) for x in (t if isinstance(t, list) else [t]) if x)
    return out


def _match(token_source, whole_only=False):
    """The PAGE_TYPES row a segment (or H1 word) belongs to: the whole segment, else (unless whole_only) one of its
    hyphen-separated words."""
    s = token_source.lower()
    for row in PAGE_TYPES:
        if s in row[1]:
            return row
    if whole_only:
        return None
    for tok in re.split(r'[-_\s]+', s):
        for row in PAGE_TYPES:
            if tok and tok in row[1]:
                return row
    return None


def page_type(url, page=None, info=None, home_paths=()):
    """home, rooms, room, dining, offers, offer, meetings-events, weddings, spa-wellness, facilities, gallery,
    location, contact, about, faq, blog-list, blog-post, legal, careers, booking or other. home_paths: the paths that
    are a home page (the site's "/" and each hotel's own root path, in every language)."""
    page = page or {}
    p = path_of(url)
    prefixes = [l['prefix'] for l in (info or {}).get('languages', [])]
    s = strip_prefix(p, prefixes)
    if s == '/' or p in home_paths:
        return 'home'
    segs = [x for x in s.strip('/').split('/') if x]
    # skip the segments that only say which hotel it is (/hotels/<hotel>/...)
    for hp in sorted(home_paths, key=len, reverse=True):
        if hp != '/' and p.startswith(hp):
            segs = [x for x in p[len(hp):].strip('/').split('/') if x]
            break
    # 1. a whole URL segment, 2. schema, 3. a word inside a segment ("our-rooms", "news-item"), 4. the H1
    def by_segments(whole_only):
        for i, seg in enumerate(segs):
            row = _match(seg, whole_only)
            if row:
                return row[3] if row[3] and i < len(segs) - 1 else row[0]
        return None
    found = by_segments(True)
    if found:
        return found
    types = _schema_types(page)
    for t, single in SINGLE_SCHEMA.items():
        if t in types:
            return single
    for name, _words, schema, single in PAGE_TYPES:
        if types & schema:
            return single or name
    found = by_segments(False)
    if found:
        return found
    h1 = str(page.get('h1') or '').strip()
    if h1:
        for word in re.split(r'[\s,.:;!?|/–—]+', h1.lower()):
            row = _match(word) if word else None
            if row:
                return row[0]
    return 'other'
