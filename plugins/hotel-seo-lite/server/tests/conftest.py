"""Small fixture crawls in the LibreCrawl export shape (crawl.json: urls, links, stats), written to a temp folder.

single_en   one hotel, English only (Dubai)
single_ml   one hotel in /, /ar/, /ru/ with translated slugs (Arabic percent-encoded, as crawlers report them) and
            full hreflang (Hurghada)
group       3 hotels under /hotels/ in 2 countries with /ar/; beta has no Arabic pages; gamma's pages carry no
            hreflang (matched by prefix); a shared post type /room/alpha-king/ linked only from alpha
weglot      English pages only, translated in the browser by Weglot (home.html)
"""
import json
from urllib.parse import quote

import pytest


def page(site, path, lang='en', title='', h1='', hreflang=None, json_ld=None, generator=''):
    return {'url': site.rstrip('/') + quote(path, safe='/'), 'status_code': 200,
            'content_type': 'text/html; charset=UTF-8', 'redirects': [], 'title': title or path, 'h1': h1 or title,
            'meta_description': '', 'lang': lang, 'canonical_url': '', 'robots': '', 'generator': generator,
            'hreflang': hreflang or [], 'json_ld': json_ld or [], 'images': [], 'linked_from': []}


def alternates(site, mapping, x_default=None):
    """hreflang entries for a set of translations {hreflang code: path}."""
    out = [{'lang': code, 'url': site.rstrip('/') + quote(p, safe='/')} for code, p in mapping.items()]
    if x_default:
        out.append({'lang': 'x-default', 'url': site.rstrip('/') + x_default})
    return out


def hotel_ld(name, city, country):
    return [{'@context': 'https://schema.org', '@type': 'Hotel', 'name': name,
             'address': {'@type': 'PostalAddress', 'addressLocality': city, 'addressCountry': country}}]


def write(tmp_path, name, site, urls, links=(), home_html=''):
    d = tmp_path / name
    d.mkdir()
    data = {'urls': urls, 'links': list(links), 'issues': [], 'crawl_id': 1, 'status': 'completed',
            'stats': {'baseUrl': site}}
    (d / 'crawl.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    if home_html:
        (d / 'home.html').write_text(home_html, encoding='utf-8')
    return d


@pytest.fixture
def single_en(tmp_path):
    s = 'https://sunhotel.com/'
    ld = hotel_ld('Sun Hotel Dubai', 'Al Barsha, Dubai', 'United Arab Emirates')
    urls = [page(s, '/', 'en-US', 'Sun Hotel Dubai | Official Site', json_ld=ld)] + [
        page(s, p, 'en-US', t) for p, t in [
            ('/rooms/', 'Rooms'), ('/rooms/deluxe-king/', 'Deluxe King'), ('/rooms/family-suite/', 'Family Suite'),
            ('/dining/', 'Dining'), ('/offers/', 'Offers'), ('/offers/summer-escape/', 'Summer'),
            ('/contact-us/', 'Contact'), ('/blog/', 'Blog'), ('/blog/best-beaches/', 'Beaches'),
            ('/privacy-policy/', 'Privacy'), ('/gallery/', 'Gallery')]]
    return write(tmp_path, 'single_en', s, urls, home_html='<html lang="en-US"><body>no plugin</body></html>')


ML_PAGES = [  # en path, ar path, ru path, type
    ('/', '/ar/', '/ru/'),
    ('/rooms/', '/ar/غرف/', '/ru/nomera/'),
    ('/rooms/deluxe/', '/ar/غرف/ديلوكس/', '/ru/nomera/deluks/'),
    ('/contact/', '/ar/اتصل-بنا/', '/ru/kontakty/'),
    ('/dining/', '/ar/مطاعم/', '/ru/restorany/'),
]


@pytest.fixture
def single_ml(tmp_path):
    s = 'https://seaview.com/'
    urls = []
    for en, ar, ru in ML_PAGES:
        alts = alternates(s, {'en-GB': en, 'ar': ar, 'ru-RU': ru}, x_default='/')
        ld = hotel_ld('Sea View Resort', 'Al Ghardaqa', 'Egypt') if en == '/' else []
        urls += [page(s, en, 'en-GB', f'EN {en}', hreflang=alts, json_ld=ld, generator='WPML ver:4.6.9 stt:1,5,46'),
                 page(s, ar, 'ar', f'AR {ar}', hreflang=alts, generator='WPML ver:4.6.9 stt:1,5,46'),
                 page(s, ru, 'ru-RU', f'RU {ru}', hreflang=alts, generator='WPML ver:4.6.9 stt:1,5,46')]
    return write(tmp_path, 'single_ml', s, urls, home_html='<html><link rel="stylesheet" href="/wpml-ls.css"></html>')


GROUP_HOTELS = [('alpha', 'Alpha Hotel', 'Dubai', 'AE'), ('beta', 'Beta Hotel', 'Dubai', 'AE'),
                ('gamma', 'Gamma Resort', 'Hurghada', 'EG')]


@pytest.fixture
def group_site(tmp_path):
    s = 'https://rosegroup.com/'
    urls, links = [], []
    # group pages, with hreflang
    for en in ('/', '/about/', '/contact/'):
        ar = '/ar' + en
        alts = alternates(s, {'en': en, 'ar': ar})
        urls += [page(s, en, 'en', f'Group {en}', hreflang=alts), page(s, ar, 'ar', f'Group AR {en}', hreflang=alts)]
    for slug, name, city, cc in GROUP_HOTELS:
        base = f'/hotels/{slug}/'
        for sub in ('', 'rooms/', 'dining/'):
            en = base + sub
            ld = hotel_ld(name, city, cc) if not sub else []
            if slug == 'alpha':           # full hreflang
                alts = alternates(s, {'en': en, 'ar': '/ar' + en})
                urls += [page(s, en, 'en', f'{name} {sub}', h1=name if not sub else '', hreflang=alts, json_ld=ld),
                         page(s, '/ar' + en, 'ar', f'{name} AR {sub}', hreflang=alts)]
            elif slug == 'gamma':         # Arabic pages, no hreflang anywhere: matched by prefix
                urls += [page(s, en, 'en', f'{name} {sub}', h1=name if not sub else '', json_ld=ld),
                         page(s, '/ar' + en, 'ar', f'{name} AR {sub}')]
            else:                         # beta: English only
                urls.append(page(s, en, 'en', f'{name} {sub}', h1=name if not sub else '', json_ld=ld))
    # a shared post type linked only from alpha, with an Arabic copy that has no hreflang
    urls += [page(s, '/room/alpha-king/', 'en', 'Alpha King Room'), page(s, '/ar/room/alpha-king/', 'ar', 'AR King')]
    links += [{'source_url': s + 'hotels/alpha/rooms/', 'target_url': s + 'room/alpha-king/'},
              {'source_url': s + 'hotels/alpha/', 'target_url': s + 'room/alpha-king/'}]
    return write(tmp_path, 'group', s, urls, links, home_html='<html><body class="pll-lang-en"></body></html>')


@pytest.fixture
def weglot(tmp_path):
    s = 'https://jshotel.com/'
    urls = [page(s, p, 'en', p) for p in ('/', '/rooms/', '/dining/', '/contact/')]
    html = '<html><head><script src="https://cdn.weglot.com/weglot.min.js"></script></head></html>'
    return write(tmp_path, 'weglot', s, urls, home_html=html)


@pytest.fixture(autouse=True)
def _no_live_ga4(monkeypatch):
    """Tests never call Google: GA4 lookups answer 'cannot read'."""
    from hotel_seo_tools import ga4
    monkeypatch.setattr(ga4, 'find_property', lambda host: (None, 'tests'))
    monkeypatch.setattr(ga4, 'key_events', lambda prop: None)
