"""on-page engine + titles: capabilities, checks, worklist, validation, apply / undo / verify, documents.

A fake WordPress MCP stands in for the site (no network): "adapter" uses the tool names observed on a real Rank Math
site (mcp-adapter-seo-get-posts...), "yoast" a single-post Yoast-style server with other field names, "abilities" an
abilities server (discover-abilities / execute-ability).
"""
import csv
import json
from types import SimpleNamespace
from urllib.parse import quote

import pytest

from hotel_seo_tools import copylint, group, languages, sites
from hotel_seo_tools.onpage import apply, capabilities, changes, context, engine, verify
from hotel_seo_tools.onpage.activities import titles

from conftest import alternates, hotel_ld, page, write

SITE = 'https://seaview.com'


# ---------------------------------------------------------------- fake WordPress MCP

def _tool(name, desc, props, read):
    return {'name': name, 'short': sites.short(name), 'read_only': read, 'description': desc,
            'input_schema': {'type': 'object', 'properties': props}}


ADAPTER_TOOLS = [
    _tool('mcp-adapter-content-integrations-status', 'Report what this WordPress site supports', {}, True),
    _tool('mcp-adapter-seo-get-posts', 'Read SEO fields of posts from the active SEO plugin (Rank Math or Yoast): '
          'title, description', {'post_ids': {'type': 'array'}, 'post_type': {'type': 'string'}}, True),
    _tool('mcp-adapter-seo-update-posts', 'Write SEO fields in the active SEO plugin on up to 100 posts per call',
          {'posts': {'type': 'array', 'items': {'type': 'object', 'properties': {
              'post_id': {}, 'title': {}, 'description': {}, 'robots': {}}}}, 'dry_run': {}}, False),
    _tool('mcp-adapter-seo-get-settings', 'Read the SEO plugin\'s site-wide settings', {'group': {}}, True),
    _tool('mcp-adapter-resolve-url', 'Turn page URLs into the posts that render them', {'urls': {'type': 'array'}}, True),
    _tool('mcp-adapter-get-post', 'Read one post of any post type in full', {'post_id': {}, 'slug': {}}, True),
    _tool('mcp-adapter-list-posts', 'Query posts of any post type', {'post_type': {}}, True),
    _tool('mcp-adapter-list-media', 'Page through the media library', {'missing_alt': {}}, True),
    _tool('mcp-adapter-update-media', 'Set the alt text of media items', {'items': {'type': 'array', 'items': {
        'type': 'object', 'properties': {'attachment_id': {}, 'alt_text': {}}}}}, False),
    _tool('mcp-adapter-polylang-get-post-translations', 'Show which languages a post exists in', {'post_id': {}}, True),
    _tool('mcp-adapter-polylang-link-post-translations', 'Link posts as translations', {'translations': {}}, False),
    _tool('mcp-adapter-redirects-list', 'List redirects', {}, True),
    _tool('mcp-adapter-redirects-create', 'Create a redirect', {'source': {}}, False),
    _tool('mcp-adapter-set-post-status', 'Change post status to publish or draft', {'post_id': {}}, False),
    _tool('mcp-adapter-purge-cache', 'Purge the page cache', {'post_ids': {}}, False),
]
YOAST_TOOLS = [
    _tool('get-yoast-meta', 'Get the Yoast SEO title and meta description of a post', {'post_id': {}}, True),
    _tool('update-yoast-meta', 'Update the Yoast SEO title and meta description of a post',
          {'post_id': {}, 'seo_title': {}, 'meta_description': {}}, False),
    _tool('get-posts-by-url', 'Find the posts for page URLs', {'urls': {}}, True),
]
ABILITIES = [
    {'name': 'yoast/get-seo-meta', 'description': 'Read SEO title and meta description of posts',
     'input_schema': {'properties': {'post_ids': {}}}, 'meta': {'annotations': {'readonly': True}}},
    {'name': 'yoast/update-seo-meta', 'description': 'Update SEO title and meta description of a post',
     'input_schema': {'properties': {'post_id': {}, 'title': {}, 'description': {}}}},
    {'name': 'site/resolve-url', 'description': 'Resolve URLs to posts', 'input_schema': {'properties': {'urls': {}}},
     'meta': {'annotations': {'readonly': True}}},
    {'name': 'site/get-everything', 'description': 'Undeclared: named like a read, but not declared read-only',
     'input_schema': {'properties': {}}},
]
ABILITY_TOOLS = [
    _tool('discover-abilities', 'List abilities', {}, True), _tool('get-ability-info', 'Ability info', {}, True),
    _tool('execute-ability', 'Run an ability', {'ability_name': {}, 'parameters': {}}, False),
]


class FakeWP:
    def __init__(self, style, posts):
        self.style = style
        self.posts = posts                      # post_id -> {url, lang, title, description}
        self.calls, self.writes, self.fail_post = [], [], None
        self.public_override = {}               # url -> title the public page shows instead

    def tools(self, site):
        return {'adapter': ADAPTER_TOOLS, 'yoast': YOAST_TOOLS, 'abilities': ABILITY_TOOLS,
                'readonly': [t for t in ADAPTER_TOOLS if t['short'] != 'seo-update-posts']}[self.style]

    def status(self, site):
        return {'connected': True, 'tools': len(self.tools(site))}

    def _resolve(self, urls):
        by_url = {v['url']: (k, v) for k, v in self.posts.items()}
        return {'results': [{'input': u, 'resolved': u in by_url, 'post_id': by_url[u][0] if u in by_url else 0,
                             'post_type': 'page', 'language': by_url[u][1]['lang'] if u in by_url else ''}
                            for u in urls]}

    def call(self, site, tool, args=None, _write_ok=False):
        args = args or {}
        if not sites.is_read_tool(tool, args) and not _write_ok:
            raise PermissionError('write refused')
        if sites.short(tool) == 'execute-ability' and not _write_ok:      # same rule as sites.call
            ab = next((a for a in ABILITIES if a['name'] == sites.ability_name(args)), None)
            if not ab or not sites.ability_read_only(ab):
                raise PermissionError('not declared read-only')
        self.calls.append((sites.short(tool), args))
        t = sites.short(tool)
        if t == 'execute-ability':
            t, args = args['ability_name'].split('/')[-1], args['parameters']
        if t == 'discover-abilities':
            return {'structured': {'abilities': ABILITIES}, 'text': ''}
        if t == 'content-integrations-status':
            return {'structured': {'site_tools': {'seo_provider': 'rank_math', 'page_cache': ['litespeed']},
                                   'polylang': {'active': True, 'languages': ['en', 'ar', 'ru'],
                                                'default_language': 'en'}, 'elementor': {'active': True}}}
        if t == 'seo-get-settings':
            return {'structured': {'settings': {'title_separator': '|', 'pt_page_title': '%title% %sep% %sitename%'}}}
        if t in ('resolve-url', 'get-posts-by-url'):
            return {'structured': self._resolve(args['urls'])}
        if t in ('seo-get-posts', 'get-seo-meta'):
            return {'structured': {'posts': [{'post_id': i, 'title': 'post title', 'seo': {
                'title': self.posts[i]['title'], 'description': self.posts[i]['description']}}
                for i in args['post_ids'] if i in self.posts]}}
        if t == 'get-yoast-meta':
            p = self.posts[args['post_id']]
            return {'structured': {'post_id': args['post_id'], 'seo_title': p['title'],
                                   'meta_description': p['description']}}
        if t == 'seo-update-posts':
            results = []
            for e in args['posts']:
                if e['post_id'] == self.fail_post:
                    results.append({'post_id': e['post_id'], 'success': False, 'error': 'bad field'})
                    continue
                self._set(e['post_id'], e.get('title'), e.get('description'))
                results.append({'post_id': e['post_id'], 'success': True})
            self.writes.append(args)
            return {'structured': {'success': True, 'results': results}, 'is_error': False, 'text': ''}
        if t in ('update-yoast-meta', 'update-seo-meta'):
            self._set(args['post_id'], args.get('seo_title', args.get('title')),
                      args.get('meta_description', args.get('description')))
            self.writes.append(args)
            return {'structured': {'success': True}, 'is_error': False, 'text': ''}
        if t == 'purge-cache':
            return {'structured': {'purged': ['litespeed']}, 'is_error': False, 'text': 'purged'}
        raise LookupError(f'{t} not faked')

    def _set(self, pid, title, desc):
        if title is not None:
            self.posts[pid]['title'] = title
        if desc is not None:
            self.posts[pid]['description'] = desc

    def public_html(self, url):
        p = next(v for v in self.posts.values() if v['url'] == url)
        t = self.public_override.get(url, p['title'])
        return f'<html><head><title>{t}</title><meta name="description" content="{p["description"]}"></head></html>'


# ---------------------------------------------------------------- site fixture

U = lambda p: SITE + quote(p, safe='/')     # noqa: E731
EN_DESC = ('Stay at Sea View Resort in Hurghada, on the Red Sea, with a private beach, pools and family rooms. '
           'Book direct on the official site.')
PAGES = {   # path: (lang, title, description, cluster key)
    '/': ('en', 'Sea View Resort Hurghada | Red Sea Beach Hotel', EN_DESC, 'home'),
    '/rooms/': ('en', 'Rooms', 'Rooms.', 'rooms'),
    '/rooms/deluxe/': ('en', 'Deluxe Room Hurghada | Sea View Resort | Sea View Resort', EN_DESC.replace('Stay', 'Rest'),
                       'deluxe'),
    '/contact/': ('en', 'Contact Sea View Resort in Hurghada, Red Sea Coast', EN_DESC.replace('Stay', 'Visit'), 'contact'),
    '/dining/': ('en', 'BEST RESTAURANTS IN HURGHADA | SEA VIEW RESORT', EN_DESC.replace('Stay', 'Dine'), 'dining'),
    '/ar/': ('ar', 'Sea View Resort Hurghada | Red Sea Beach Hotel', '', 'home'),
    '/ar/غرف/': ('ar', 'غرف منتجع سي فيو في الغردقة | Sea View Resort', '', 'rooms'),
    '/ar/غرف/ديلوكس/': ('ar', 'غرفة ديلوكس مطلة على البحر في الغردقة | Sea View Resort', '', 'deluxe'),
    '/ar/اتصل-بنا/': ('ar', 'اتصل بمنتجع سي فيو في الغردقة على البحر الأحمر | Sea View Resort', '', 'contact'),
    '/ar/مطاعم/': ('ar', 'مطاعم منتجع سي فيو في الغردقة على البحر الأحمر | Sea View Resort', '', 'dining'),
    '/ru/': ('ru', 'Отель Sea View Resort в Хургаде на Красном море', '', 'home'),
    '/ru/nomera/': ('ru', 'Номера номера номера в Хургаде | Sea View Resort', '', 'rooms'),
    '/ru/nomera/deluks/': ('ru', 'Номер делюкс с видом на море в Хургаде | Sea View Resort', '', 'deluxe'),
    '/ru/kontakty/': ('ru', 'Контакты отеля Sea View Resort в Хургаде, Египет', '', 'contact'),
    '/ru/restorany/': ('ru', 'Рестораны отеля Sea View Resort в Хургаде, Египет', '', 'dining'),
}
MAP_ROWS = [  # en-GB keyword map
    ('sea view resort hurghada', 'brand', 590, 'high', 1.2, '/'),
    ('hurghada hotel rooms', 'room-offer', 1300, 'high', 12.0, '/rooms/'),
    ('deluxe room hurghada', 'room-offer', 320, 'medium', 2.0, '/rooms/deluxe/'),
    ('restaurants hurghada', 'feature', 880, 'high', 18.0, '/dining/'),
    ('red sea beach hotel', 'generic', 720, 'medium', 9.0, '/'),
]


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(changes, 'KEY_FILE', tmp_path / 'onpage.key')
    dom = tmp_path / 'seaview.com'
    dom.mkdir()
    by_cluster = {}
    for path, (lg, *_rest, cl) in PAGES.items():
        by_cluster.setdefault(cl, {})[lg] = path
    urls = []
    for path, (lg, title, desc, cl) in PAGES.items():
        m = by_cluster[cl]
        alts = alternates(SITE + '/', {'en-GB': m['en'], 'ar': m['ar'], 'ru-RU': m['ru']}, x_default='/')
        ld = hotel_ld('Sea View Resort', 'Al Ghardaqa', 'Egypt') if path == '/' else []
        p = page(SITE + '/', path, {'en': 'en-GB', 'ar': 'ar', 'ru': 'ru-RU'}[lg], title, hreflang=alts, json_ld=ld,
                 generator='WPML ver:4.6.9 stt:1,5,46')
        p['meta_description'] = desc
        urls.append(p)
    crawl = write(dom, 'crawl-2026-12-01', SITE + '/', urls, home_html='<html></html>')
    languages.detect(crawl, fetch=False)
    det = group.detect(crawl)
    h = det['hotels'][0]
    group.save(dom, {'name': 'Sea View', 'site': SITE + '/'},
               [{**{k: h[k] for k in ('slug', 'name', 'city', 'country', 'paths')},
                 'name': 'Sea View Resort', 'markets': [{'country': 'GB', 'lang': 'en'}, {'country': 'RU', 'lang': 'ru'}]}],
               det['languages'])
    group.partition(crawl, dom)
    with open(dom / 'keyword-map.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['market', 'lang', 'keyword', 'english', 'type', 'volume', 'score', 'priority', 'current_position',
                    'current_page', 'target_page', 'action', 'flags', 'evidence', 'other_language_page', 'why',
                    'edit_reason', 'generated_on'])
        for kw, t, v, pr, pos, path in MAP_ROWS:
            w.writerow(['en-GB', 'en', kw, '', t, v, v / 100, pr, pos, U(path), U(path), 'optimise', '', '', '', '', '',
                        '2026-12-05'])
    snap = dom / 'snapshot-2026-12-01'
    (snap / 'gsc' / 'ru').mkdir(parents=True)
    (snap / 'manifest.json').write_text(json.dumps({'manifest_version': 2, 'crawl_dir': str(crawl)}), encoding='utf-8')
    (snap / 'gsc' / 'ru' / 'query-page.json').write_text(json.dumps([
        {'query': 'отель хургада номера', 'page': U('/ru/nomera/'), 'clicks': 5, 'impressions': 200, 'position': 14.0},
        {'query': 'си вью резорт', 'page': U('/ru/'), 'clicks': 30, 'impressions': 300, 'position': 1.5}],
        ensure_ascii=False), encoding='utf-8')
    return dom


@pytest.fixture
def wp(site, monkeypatch):
    posts = {}
    for i, (path, (lg, title, desc, _)) in enumerate(PAGES.items(), 100):
        posts[i] = {'url': U(path), 'lang': lg, 'title': title, 'description': desc}
    fake = FakeWP('adapter', posts)
    monkeypatch.setattr(sites, 'tools', fake.tools)
    monkeypatch.setattr(sites, 'status', fake.status)
    monkeypatch.setattr(sites, 'call', fake.call)
    monkeypatch.setattr(verify, 'fetch', fake.public_html)
    return fake


# ---------------------------------------------------------------- pixel widths

def test_pixel_widths_per_script():
    latin = 'Family Suite with Sea View | Sea View Resort'
    assert copylint.text_px(latin) == copylint.title_px(latin) and 380 < copylint.text_px(latin) < 460
    ru = 'Семейный люкс с видом на море | Sea View Resort'
    ar = 'جناح عائلي مطل على البحر | منتجع سي فيو'
    assert copylint.text_px(ru) > copylint.text_px('Semeinyi lyuks s vidom na more | Sea View Resort') - 40
    assert copylint.text_px(ar) / len(ar) < copylint.text_px(latin) / len(latin)    # joined Arabic is narrower
    assert copylint.text_px('Ж') > copylint.text_px('ж') > 0
    assert copylint.text_px('بَ') == copylint.text_px('ب')                          # harakat take no width
    assert titles.meta_chars('i' * 150) < 155 < titles.meta_chars('M' * 150)


# ---------------------------------------------------------------- capabilities

@pytest.mark.parametrize('style', ['adapter', 'yoast', 'abilities'])
def test_capability_mapping(site, wp, style):
    wp.style = style
    c = capabilities.detect(str(site), refresh=True)
    ops = c['operations']
    assert ops['read_seo_meta']['status'] == ops['write_seo_meta']['status'] == 'supported'
    assert ops['resolve_url']['status'] == 'supported'
    if style == 'adapter':
        assert ops['write_seo_meta']['short'] == 'seo-update-posts' and ops['write_seo_meta']['style'] == 'batch'
        assert ops['write_seo_meta']['fields'] == {'post_id': 'post_id', 'write_title': 'title',
                                                   'write_description': 'description', 'write_robots': 'robots'}
        assert ops['purge_cache']['short'] == 'purge-cache' and c['seo_plugin'] == 'Rank Math'
        assert c['title_templates']['by_type']['page'] == '%title% %sep% %sitename%'
        assert ops['read_schema']['status'] == 'unsupported' and 'read schema' in ops['read_schema']['reason']
    if style == 'yoast':
        assert ops['write_seo_meta']['style'] == 'single'
        assert ops['write_seo_meta']['fields']['write_title'] == 'seo_title'
        assert ops['write_seo_meta']['fields']['write_description'] == 'meta_description'
        assert ops['purge_cache']['status'] == 'unsupported'
    if style == 'abilities':
        assert c['server'] == 'abilities'
        assert ops['write_seo_meta']['via'] == 'execute-ability' and ops['write_seo_meta']['ability'] == \
            'yoast/update-seo-meta'
        seo = capabilities.read_seo(c, [100])
        assert seo[100]['title'] == PAGES['/'][1]
        # reads through execute-ability are allowed; writes are not, outside apply
        with pytest.raises(PermissionError):
            sites.call(c['site'], 'execute-ability', {'ability_name': 'yoast/update-seo-meta', 'parameters': {}})


def test_unmapped_write_becomes_manual(site, wp):
    wp.style = 'readonly'
    engine.check(str(site), 'titles', lang='en')
    engine.save_drafts(str(site), 'titles', [{
        'url': U('/rooms/'), 'title': 'Hurghada Hotel Rooms with Red Sea Views | Sea View Resort',
        'keyword': 'hurghada hotel rooms', 'why': 'Says what the page offers and names the hotel.'}])
    res = engine.propose(str(site), 'titles', render=False)
    c, _ = changes.load(str(site), res['change_id'])
    it = next(i for i in c['items'] if not i['kept'])
    assert it['manual'] and 'write' in it['manual_reason'] and res['manual_tasks'] == 1
    assert changes.blocked(it).startswith('manual task')


# ---------------------------------------------------------------- check rules

def _pg(url, lang, title, desc=EN_DESC, keywords=(), source='keyword-map', members=()):
    return {'hotel': 'sea-view', 'hotel_name': 'Sea View Resort', 'group_name': '', 'is_group_page': False,
            'lang': lang, 'url': url, 'path': url, 'cluster': url, 'page_type': 'room', 'h1': '', 'shown_title': title,
            'shown_description': desc, 'seo_title': title, 'seo_description': desc, 'post_id': 1, 'post_type': 'page',
            'value_source': 'site', 'cluster_members': list(members), 'keywords': list(keywords),
            'keyword_source': source, 'keyword_note': '', 'brand': 'Sea View Resort',
            'brand_names': ['Sea View Resort'], 'facts': [], 'facts_file': ''}


def _ctx(pages):
    return SimpleNamespace(pages=pages, shown={p['url']: {'title': p['shown_title']} for p in pages},
                           corpus='private beach pools', confirmed=lambda p: '', map_rows=lambda s: [], caps=None)


def _codes(pages, url):
    res = titles.check(_ctx(pages))
    return {x['code'] for p in res['pages'] if p['url'] == url for x in p['problems']}, res


def test_check_flags_each_rule():
    kw = [{'keyword': 'family suite hurghada', 'type': 'room-offer', 'volume': 500, 'priority': 'high',
           'position': 14.0, 'score': 3}]
    pages = [
        _pg('/a/', 'en', '', ''),                                                                    # missing
        _pg('/b/', 'en', 'Deluxe Room Hurghada | Sea View Resort'),
        _pg('/c/', 'en', 'Deluxe Room Hurghada | Sea View Resort'),                                   # duplicate
        _pg('/d/', 'en', 'Rooms'),                                                                    # short, brand
        _pg('/e/', 'en', 'Family Suite Hurghada with Two Bedrooms, Sea Views, Balcony, Breakfast and Late '
                         'Checkout | Sea View Resort'),                                               # too wide
        _pg('/f/', 'en', 'Spa Hurghada | Sea View Resort', keywords=kw),                              # keyword missing
        _pg('/g/', 'en', 'Room room room in Hurghada | Sea View Resort'),                             # stuffing
        _pg('/h/', 'en', 'Best Rooms in Hurghada from AED 300 | Sea View Resort'),                    # claim
        _pg('/i/', 'en', 'SUITES AND ROOMS IN HURGHADA | SEA VIEW RESORT'),                           # caps
        _pg('/j/', 'en', 'Deluxe Suite | Sea View Resort | Sea View Resort'),                         # double brand
        _pg('/k/', 'ar', 'Deluxe Suite with sea view in Hurghada | Sea View Resort', desc='غرفة'),   # wrong script
        _pg('/l/', 'ru', 'Семейный люкс в Хургаде с видом на море | Sea View Resort', desc='x' * 40),  # meta short
        _pg('/m/', 'de', 'Rooms with the best view and family beach | Sea View Resort'),              # english on de
    ]
    expect = {'/a/': 'title_missing', '/c/': 'title_duplicate', '/d/': 'title_too_short', '/e/': 'title_too_wide',
              '/f/': 'keyword_missing', '/g/': 'stuffing', '/h/': 'claim', '/i/': 'all_caps', '/j/': 'double_brand',
              '/k/': 'wrong_language', '/l/': 'description_too_short', '/m/': 'wrong_language'}
    for url, code in expect.items():
        assert code in _codes(pages, url)[0], (url, code, _codes(pages, url)[0])
    assert 'brand_missing' in _codes(pages, '/d/')[0] and 'description_missing' in _codes(pages, '/a/')[0]
    # Latin brand inside an Arabic title is fine
    ok = _pg('/n/', 'ar', 'غرف عائلية مطلة على البحر في الغردقة | Sea View Resort', desc='')
    assert 'wrong_language' not in _codes([ok], '/n/')[0]
    # a page carrying the English page's title
    en = _pg('/o/', 'en', 'Family Rooms in Hurghada | Sea View Resort')
    ar = _pg('/ar/o/', 'ar', 'Family Rooms in Hurghada | Sea View Resort', members=[{'lang': 'en', 'url': '/o/'}])
    assert 'same_as_other_language' in _codes([en, ar], '/ar/o/')[0]


def test_protect_what_works():
    kw = [{'keyword': 'deluxe room hurghada', 'type': 'room-offer', 'volume': 320, 'priority': 'medium',
           'position': 2.0, 'score': 2}]
    p = _pg('/x/', 'en', 'Deluxe Room Hurghada with Sea View | Sea View Resort', keywords=kw)
    _, res = _codes([p], '/x/')
    assert res['pages'][0]['kept'] == 'currently #2 for "deluxe room hurghada": kept as is'


# ---------------------------------------------------------------- engine on the fixture site

def test_check_worklist_and_keyword_fallback(site, wp):
    res = engine.check(str(site), 'titles')
    assert res['pages'] == 15
    assert any(w.startswith('Keyword research not run for ru-RU') for w in res['warnings'])
    assert any('Arabic has no market' in w for w in res['warnings'])
    chk = json.loads(open(res['file'], encoding='utf-8').read())
    pg = {p['url']: p for p in chk['pages']}
    assert pg[U('/ru/nomera/')]['keyword_source'] == 'search-console-only'
    assert pg[U('/ru/nomera/')]['keywords'][0]['keyword'] == 'отель хургада номера'
    assert pg[U('/ar/غرف/')]['keyword_source'] == 'default-language'
    assert pg[U('/ar/غرف/')]['keywords'][0]['keyword'] == 'hurghada hotel rooms'
    assert pg[U('/rooms/')]['current']['seo_title'] == 'Rooms'                 # read through the MCP
    codes = {x['code'] for x in pg[U('/ar/')]['problems']}
    assert 'same_as_other_language' in codes
    assert {'stuffing'} <= {x['code'] for x in pg[U('/ru/nomera/')]['problems']}
    wl = engine.worklist(str(site), 'titles')
    rooms = next(e for e in wl['entries'] if any(l['url'] == U('/rooms/') for l in e['languages']))
    assert sorted(l['lang'] for l in rooms['languages']) == ['ar', 'en', 'ru']    # one entry per cluster
    assert 'natively' in wl['rules']


def test_validation_errors(site, wp):
    engine.check(str(site), 'titles')
    bad = [
        {'url': U('/rooms/'), 'title': 'Rooms rooms rooms Hurghada hotel rooms | Sea View Resort',
         'keyword': 'hurghada hotel rooms', 'why': 'x'},                                              # stuffing
        {'url': U('/ar/غرف/'), 'title': 'Hurghada hotel rooms by the Red Sea | Sea View Resort',
         'keyword': 'hurghada hotel rooms', 'why': 'x'},                                              # wrong script
        {'url': U('/dining/'), 'title': 'Hurghada Hotel Rooms and Restaurants by the Sea | Sea View Resort',
         'keyword': 'hurghada hotel rooms', 'why': 'x'},                                              # cannibalisation
        {'url': U('/contact/'), 'title': 'Contact the hotel in Hurghada on the Red Sea coast',
         'keyword': 'hurghada', 'why': 'x'},                                                          # brand missing
    ]
    res = engine.save_drafts(str(site), 'titles', bad)
    errs = {r['url']: ' '.join(r['errors']) for r in res['rejected']}
    assert 'repeated' in errs[U('/rooms/')]
    assert 'latin script' in errs[U('/ar/غرف/')]
    assert 'belongs to' in errs[U('/dining/')] and '/rooms/' in errs[U('/dining/')]
    assert 'hotel name' in errs[U('/contact/')]
    assert res['saved'] == 0
    good = {'url': U('/dining/'), 'title': 'Restaurants in Hurghada by the Red Sea | Sea View Resort',
            'description': 'Four restaurants at Sea View Resort in Hurghada, from Red Sea seafood to Italian, open to '
                           'hotel guests. Book a table [CONFIRM].',
            'keyword': 'restaurants hurghada', 'why': 'Puts the search people use first and drops the capitals.'}
    res = engine.save_drafts(str(site), 'titles', [good])
    assert res['saved'] == 1 and any('[CONFIRM]' in w for w in res['accepted'][0]['warnings'])
    prop = engine.propose(str(site), 'titles', render=False)
    c, _ = changes.load(str(site), prop['change_id'])
    desc = next(i for i in c['items'] if i['field'] == 'description')
    assert desc['confirm'] and changes.blocked(desc) == 'needs [CONFIRM] from the hotel first'


# ---------------------------------------------------------------- apply / undo / verify

DRAFTS = [
    {'url': U('/rooms/'), 'title': 'Hurghada Hotel Rooms by the Red Sea | Sea View Resort',
     'keyword': 'hurghada hotel rooms', 'why': 'The page had a one-word title.'},
    {'url': U('/dining/'), 'title': 'Restaurants in Hurghada by the Red Sea | Sea View Resort',
     'keyword': 'restaurants hurghada', 'why': 'Drops the capitals and the unproven "best".'},
    {'url': U('/ar/'), 'title': 'منتجع سي فيو الغردقة على البحر الأحمر | Sea View Resort',
     'keyword': 'sea view resort hurghada', 'why': 'The Arabic home page had the English title.'},
    {'url': U('/ru/nomera/'), 'title': 'Номера отеля в Хургаде у Красного моря | Sea View Resort',
     'keyword': 'отель хургада номера', 'why': 'Removes the repeated word.'},
]


def _proposed(site):
    engine.check(str(site), 'titles')
    res = engine.save_drafts(str(site), 'titles', DRAFTS)
    assert res['saved'] == 4, res['rejected']
    return engine.propose(str(site), 'titles', render=False)['change_id']


def test_apply_needs_approval_and_named_review_language(site, wp):
    group.edit(site, {'review_required': ['ar']})
    cid = _proposed(site)
    assert apply.apply(str(site), cid, cid)['applied'] is False                       # no approval yet
    assert not wp.writes
    with pytest.raises(ValueError):
        changes.approve(str(site), cid, 'all', '')                                    # approval must quote the user
    changes.approve(str(site), cid, 'all', 'User: "approve all"')
    assert apply.apply(str(site), cid, 'wrong')['applied'] is False                   # confirm = change id
    res = apply.apply(str(site), cid, cid)
    assert res['written'] == 3
    assert any(n['lang'] == 'ar' and 'approve ar' in n['reason'] for n in res['not_applied'])
    assert res['cache']['purged']
    posts = {v['url']: v for v in wp.posts.values()}
    assert posts[U('/ar/')]['title'] == PAGES['/ar/'][1]                              # untouched


def test_apply_skips_changed_items_writes_batches_and_history(site, wp):
    cid = _proposed(site)
    changes.approve(str(site), cid, {'langs': ['en', 'ar', 'ru']}, 'User: "approve en, ar and ru"')
    pid = next(k for k, v in wp.posts.items() if v['url'] == U('/dining/'))
    wp.posts[pid]['title'] = 'Someone else edited this'
    res = apply.apply(str(site), cid, cid)
    assert res['written'] == 3
    assert res['skipped'][0]['url'] == U('/dining/') and 'changed on the site' in res['skipped'][0]['reason']
    assert wp.posts[pid]['title'] == 'Someone else edited this'
    batch = json.loads(open(res['batches'][0]['file'], encoding='utf-8').read())
    assert batch['items'][0]['before'] and batch['items'][0]['after'] and batch['status'] == 'written'
    hist = (site / 'onpage' / 'history.jsonl').read_text(encoding='utf-8').splitlines()
    assert json.loads(hist[-1])['change_id'] == cid and 'approve en' in json.loads(hist[-1])['note']


def test_apply_stops_on_first_error(site, wp, monkeypatch):
    monkeypatch.setattr(apply, 'BATCH_SIZE', 1)
    cid = _proposed(site)
    changes.approve(str(site), cid, {'langs': ['en', 'ar', 'ru']}, 'User: "go ahead with all languages"')
    wp.fail_post = next(k for k, v in wp.posts.items() if v['url'] == U('/dining/'))
    res = apply.apply(str(site), cid, cid)
    assert res['stopped'] and 'stopped after an error' in res['stopped']
    c, _ = changes.load(str(site), cid)
    states = [c['results'][it['item_id']]['status'] for it in c['items'] if it['item_id'] in c['results']]
    assert 'failed' in states and 'not sent' in states
    assert c['status'] == 'partly applied'


def test_undo_restores_only_untouched_items(site, wp):
    cid = _proposed(site)
    changes.approve(str(site), cid, {'langs': ['en', 'ar', 'ru']}, 'User: "approve en ar ru"')
    res = apply.apply(str(site), cid, cid)
    bid = res['batches'][0]['batch_id']
    rooms = next(k for k, v in wp.posts.items() if v['url'] == U('/rooms/'))
    dining = next(k for k, v in wp.posts.items() if v['url'] == U('/dining/'))
    wp.posts[dining]['title'] = 'Edited by the hotel after us'
    assert apply.undo(str(site), bid, 'nope')['undone'] is False
    u = apply.undo(str(site), bid, bid)
    assert wp.posts[rooms]['title'] == 'Rooms'                                        # restored
    assert wp.posts[dining]['title'] == 'Edited by the hotel after us'                # left alone
    assert u['left_as_is'][0]['url'] == U('/dining/')


def test_verify_live_and_overridden(site, wp):
    cid = _proposed(site)
    changes.approve(str(site), cid, {'langs': ['en', 'ar', 'ru']}, 'User: "approve en ar ru"')
    apply.apply(str(site), cid, cid)
    wp.public_override[U('/rooms/')] = 'Rooms - Sea View Resort'          # the theme prints its own title
    v = verify.verify(str(site), 'titles', cid)
    states = {p['url']: p['state'] for p in v['problems']}
    assert states == {U('/rooms/'): 'overridden'} and v['counts']['live'] == 3


def test_status_coverage(site, wp):
    cid = _proposed(site)
    changes.approve(str(site), cid, {'langs': ['en', 'ar', 'ru']}, 'User: "approve en ar ru"')
    apply.apply(str(site), cid, cid)
    st = engine.status(str(site), render=False)
    en = next(r for r in st['rows'] if r['lang'] == 'en')
    assert en['high_keywords'] == 3 and en['applied'] == 2
    assert en['coverage'] == 100           # brand on /, rooms on /rooms/, restaurants on /dining/ after the change
    assert 'titles' in en['last_check']


# ---------------------------------------------------------------- documents

def test_documents_render_arabic_and_russian(site, wp, tmp_path):
    cid = _proposed(site)
    from hotel_seo_tools.onpage import document
    from openpyxl import load_workbook
    try:
        files = document.render_change(str(site), cid)
    except Exception as e:  # noqa: BLE001 - no Chromium here: check the document data and the XLSX
        if 'Executable' not in str(e) and 'playwright' not in str(e).lower():
            raise
        files = document.render_change(str(site), cid, render_pdf=False)
    xlsx = next(f for f in files if f.endswith('.xlsx'))
    assert xlsx.endswith(f'On-page Titles - Sea View Resort - {cid[7:11]}-{cid[11:13]}-{cid[13:15]}.xlsx')
    wb = load_workbook(xlsx)
    assert wb.sheetnames == ['Changes', 'Kept', 'Manual tasks', 'Missing translations', 'Method']
    vals = [c.value for c in wb['Changes']['G']]
    assert DRAFTS[2]['title'] in vals and DRAFTS[3]['title'] in vals
    assert wb['Changes'].freeze_panes == 'A2'
    doc = json.loads((site / 'onpage' / 'titles').glob('*/document-*.json').__next__().read_text(encoding='utf-8'))
    text = json.dumps(doc, ensure_ascii=False)
    assert doc['title'] == 'On-page Proposal' and 'منتجع سي فيو' in text and 'Номера отеля' in text
    assert '—' not in ''.join(s['title'] for s in doc['sections'])
    blocks = next(s for s in doc['sections'] if s['title'] == 'The changes')['blocks']
    rooms = next(i for i, b in enumerate(blocks) if b.get('h3', '').startswith('/rooms/ '))
    assert [r[0] for r in blocks[rooms + 1]['table']['rows']] == ['English', 'Russian']   # one block, side by side


def test_pages_scope_takes_whole_cluster(site, wp):
    res = engine.check(str(site), 'titles', pages='/rooms/')
    chk = json.loads(open(res['file'], encoding='utf-8').read())
    assert {p['url'] for p in chk['pages']} == {U(p) for p in ('/rooms/', '/rooms/deluxe/', '/ar/غرف/', '/ar/غرف/ديلوكس/',
                                                               '/ru/nomera/', '/ru/nomera/deluks/')}


def test_execute_ability_read_gate(site, wp):
    wp.style = 'abilities'
    with pytest.raises(PermissionError):           # named like a read but not declared read-only
        sites.call('seaview.com', 'execute-ability', {'ability_name': 'site/get-everything', 'parameters': {}})
    with pytest.raises(PermissionError):           # two names: which one runs is up to the server
        sites.call('seaview.com', 'execute-ability', {'ability_name': 'site/resolve-url',
                                                      'name': 'yoast/update-seo-meta', 'parameters': {}})
    assert not sites.is_read_tool('execute-ability', {})
    assert sites.ability_read_only({'annotations': {'readOnlyHint': True}})
    assert not sites.ability_read_only({'annotations': {'readOnlyHint': True, 'destructiveHint': True}})
    assert not sites.ability_read_only({'name': 'x/get-posts'})


def test_undo_refuses_edited_or_mismatched_batch(site, wp):
    cid = _proposed(site)
    changes.approve(str(site), cid, {'langs': ['en', 'ar', 'ru']}, 'User: "approve en ar ru"')
    res = apply.apply(str(site), cid, cid)
    bid, bf = res['batches'][0]['batch_id'], res['batches'][0]['file']
    assert apply.undo(str(site), '../x', '../x')['undone'] is False
    b = json.loads(open(bf, encoding='utf-8').read())
    b['items'][0]['before'] = 'Injected value'                        # someone edits the before value
    open(bf, 'w', encoding='utf-8').write(json.dumps(b, ensure_ascii=False))
    r = apply.undo(str(site), bid, bid)
    assert r['undone'] is False and 'edited' in r['reason']
    assert all(v['title'] != 'Injected value' for v in wp.posts.values())


def test_cjk_full_width_and_superlatives():
    from hotel_seo_tools import copylint
    from hotel_seo_tools.onpage.activities import titles as t
    assert copylint.text_px('迪拜山地公园') == 6 * 20          # one em each at 20 px (#17)
    assert copylint.text_px('迪拜') > copylint.text_px('Di')
    for s in ('最优价格保证', '最佳餐厅', '第一家'):            # #20
        assert t.SUPERLATIVE.search(s)


def test_sizes_compare_across_unit_scripts():
    from hotel_seo_tools.onpage.activities import titles as t
    assert t._numbers('36 m²') == t._numbers('36 м²') == t._numbers('٣٦ م²') == t._numbers('36平方米') == {'36 m2'}
    assert t._numbers('227 م²') != t._numbers('80 m²')
