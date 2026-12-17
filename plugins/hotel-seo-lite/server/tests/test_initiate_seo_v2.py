import csv
import json
import re

import pytest

from hotel_seo_tools import group, keywords, languages, markets, snapshot


def rows(crawl):
    with open(crawl / 'pages.csv', encoding='utf-8-sig', newline='') as f:
        return {r['url']: r for r in csv.DictReader(f)}


def confirm(crawl, out_dir, site):
    """What initiate-seo does after the user says yes: save the proposal as it is, then partition."""
    det = group.detect(crawl)
    hotels = [{k: h[k] for k in ('slug', 'name', 'city', 'country', 'paths', 'markets', 'mirai_id')}
              for h in det['hotels']]
    reg = group.save(out_dir, {'name': 'Test', 'site': site}, hotels, det['languages'])
    return det, reg, group.partition(crawl, out_dir)


# ---------------------------------------------------------------- languages

def test_languages_single_english(single_en):
    info = languages.detect(single_en, fetch=False)
    assert info['mode'] == 'none'
    assert info['default'] == 'en'
    assert [l['code'] for l in info['languages']] == ['en']
    assert info['languages'][0]['hreflang'] == 'en'


def test_languages_single_multilingual(single_ml):
    info = languages.detect(single_ml, fetch=False)
    assert info['mode'] == 'subfolder'
    assert info['plugin'] == 'wpml'
    assert info['default'] == 'en'
    got = {l['code']: (l['prefix'], l['pages'], l['hreflang']) for l in info['languages']}
    assert got == {'en': ('/', 5, 'en-GB'), 'ar': ('/ar/', 5, 'ar'), 'ru': ('/ru/', 5, 'ru-RU')}
    assert info['x_default'] == 'https://seaview.com/'
    assert (single_ml / 'languages.json').exists()


def test_languages_group(group_site):
    info = languages.detect(group_site, fetch=False)
    assert info['mode'] == 'subfolder'
    assert info['plugin'] == 'polylang'
    assert [l['code'] for l in info['languages']] == ['en', 'ar']
    assert any('hreflang' in w for w in info['warnings'])          # gamma and the shared page have none


def test_languages_weglot(weglot):
    info = languages.detect(weglot, fetch=False)
    assert info['mode'] == 'js'
    assert info['plugin'] == 'weglot'
    assert any('Google may not see' in w for w in info['warnings'])


def test_language_needs_three_pages(tmp_path):
    from conftest import page, write
    s = 'https://tiny.com/'
    urls = [page(s, p) for p in ('/', '/a/', '/b/', '/c/')] + [page(s, '/de/', 'de'), page(s, '/de/a/', 'de')]
    crawl = write(tmp_path, 'tiny', s, urls)
    info = languages.detect(crawl, fetch=False)
    assert [l['code'] for l in info['languages']] == ['en']
    assert any('/de/' in w for w in info['warnings'])


def test_norm():
    assert languages.norm('en-GB') == 'en'
    assert languages.norm('zh_Hans') == 'zh'
    assert languages.norm('x-default') == 'x-default'


# ---------------------------------------------------------------- translation clusters

def test_clusters_translated_slugs(single_ml):
    info = languages.detect(single_ml, fetch=False)
    cl = languages.clusters(single_ml, info)
    assert cl['counts']['clusters'] == 5
    rooms = next(c for c in cl['clusters'] if any(m['path'] == '/rooms/' for m in c['members']))
    assert {m['lang']: m['path'] for m in rooms['members']} == {'en': '/rooms/', 'ar': '/ar/غرف/', 'ru': '/ru/nomera/'}
    assert all(m['found_by'] == 'hreflang' for m in rooms['members'])
    urls = [u for c in cl['clusters'] for u in (m['url'] for m in c['members'])]
    assert len(urls) == len(set(urls))                               # every page in at most one cluster
    assert json.loads((single_ml / 'translations.json').read_text(encoding='utf-8'))['counts']['clusters'] == 5


def test_clusters_prefix_fallback(group_site):
    info = languages.detect(group_site, fetch=False)
    cl = languages.clusters(group_site, info)
    by_path = {m['path']: (c['id'], m['found_by']) for c in cl['clusters'] for m in c['members']}
    assert by_path['/hotels/alpha/rooms/'][1] == 'hreflang'
    assert by_path['/hotels/gamma/rooms/'][1] == 'prefix-fallback'
    assert by_path['/hotels/gamma/rooms/'][0] == by_path['/ar/hotels/gamma/rooms/'][0]
    assert by_path['/room/alpha-king/'][0] == by_path['/ar/room/alpha-king/'][0]
    assert '/hotels/beta/' not in by_path                             # no translation: no cluster


# ---------------------------------------------------------------- hotels x languages

def test_detect_single_english(single_en):
    languages.detect(single_en, fetch=False)
    det = group.detect(single_en)
    assert det['type'] == 'single'
    h = det['hotels'][0]
    assert h['paths'] == {'en': ['/']}
    assert h['destination'] == 'dubai'
    assert h['country_code'] == 'AE'
    assert len(h['markets']) == 7


def test_detect_single_multilingual(single_ml):
    languages.detect(single_ml, fetch=False)
    det = group.detect(single_ml)
    h = det['hotels'][0]
    assert det['type'] == 'single'
    assert h['paths'] == {'en': ['/'], 'ar': ['/ar/'], 'ru': ['/ru/']}
    assert h['pages_by_lang'] == {'en': 5, 'ar': 5, 'ru': 5}
    assert h['destination'] == 'hurghada'                            # from "Al Ghardaqa"
    assert {'country': 'DE', 'lang': 'de'} in h['markets']


def test_detect_group(group_site):
    languages.detect(group_site, fetch=False)
    det = group.detect(group_site)
    assert det['type'] == 'group'
    hs = {h['slug']: h for h in det['hotels']}
    assert set(hs) == {'alpha', 'beta', 'gamma'}
    assert hs['alpha']['paths'] == {'en': ['/hotels/alpha/'], 'ar': ['/ar/hotels/alpha/']}
    assert hs['gamma']['paths'] == {'en': ['/hotels/gamma/'], 'ar': ['/ar/hotels/gamma/']}
    assert hs['beta']['paths'] == {'en': ['/hotels/beta/']}
    assert hs['beta']['missing_languages'] == ['ar']
    assert any('Beta Hotel has no Arabic pages' in w for w in det['warnings'])
    assert hs['gamma']['destination'] == 'hurghada' and hs['alpha']['destination'] == 'dubai'


def test_partition_group(group_site, tmp_path):
    languages.detect(group_site, fetch=False)
    _, reg, res = confirm(group_site, tmp_path / 'rosegroup.com', 'https://rosegroup.com/')
    r = rows(group_site)
    base = 'https://rosegroup.com'
    assert r[base + '/ar/hotels/alpha/rooms/']['hotel'] == 'alpha'
    assert r[base + '/ar/hotels/gamma/dining/']['hotel'] == 'gamma'
    assert r[base + '/ar/hotels/gamma/dining/']['lang'] == 'ar'
    assert r[base + '/room/alpha-king/']['hotel'] == 'alpha'          # shared post type, linked only from alpha
    assert r[base + '/ar/room/alpha-king/']['hotel'] == 'alpha'       # inherits its cluster's owner
    group_pages = [u for u, x in r.items() if x['hotel'] == 'group']
    assert sorted(group_pages) == sorted(base + p for p in ('/', '/about/', '/contact/', '/ar/', '/ar/about/',
                                                            '/ar/contact/'))
    assert res['pages_by_lang']['beta'] == {'en': 3}
    assert res['pages_by_lang']['alpha'] == {'en': 4, 'ar': 4}
    lang_file = json.loads((group_site / 'partition-lang.json').read_text(encoding='utf-8'))
    assert len(lang_file['gamma']['ar']) == 3
    assert set(json.loads((group_site / 'partition.json').read_text(encoding='utf-8'))) == \
        {'alpha', 'beta', 'gamma', 'group'}


def test_page_types(single_en, single_ml, group_site, tmp_path):
    languages.detect(single_en, fetch=False)
    confirm(single_en, tmp_path / 'a', 'https://sunhotel.com/')
    r = rows(single_en)
    s = 'https://sunhotel.com'
    expect = {'/': 'home', '/rooms/': 'rooms', '/rooms/deluxe-king/': 'room', '/dining/': 'dining',
              '/offers/': 'offers', '/offers/summer-escape/': 'offer', '/contact-us/': 'contact',
              '/blog/': 'blog-list', '/blog/best-beaches/': 'blog-post', '/privacy-policy/': 'legal',
              '/gallery/': 'gallery'}
    assert {p: r[s + p]['page_type'] for p in expect} == expect

    languages.detect(single_ml, fetch=False)
    confirm(single_ml, tmp_path / 'b', 'https://seaview.com/')
    r = {x['url']: x for x in rows(single_ml).values()}
    from urllib.parse import quote
    s = 'https://seaview.com'
    assert r[s + quote('/ar/غرف/', safe='/')]['page_type'] == 'rooms'
    assert r[s + quote('/ar/غرف/ديلوكس/', safe='/')]['page_type'] == 'room'
    assert r[s + '/ru/nomera/']['page_type'] == 'other'               # transliterated slug: not in the table
    assert r[s + quote('/ar/اتصل-بنا/', safe='/')]['page_type'] == 'contact'
    assert r[s + '/ar/']['page_type'] == 'home'

    languages.detect(group_site, fetch=False)
    confirm(group_site, tmp_path / 'c', 'https://rosegroup.com/')
    r = rows(group_site)
    assert r['https://rosegroup.com/hotels/beta/']['page_type'] == 'home'
    assert r['https://rosegroup.com/ar/hotels/alpha/rooms/']['page_type'] == 'rooms'
    assert r['https://rosegroup.com/about/']['page_type'] == 'about'


def test_page_type_words_ru_de():
    info = {'default': 'en', 'languages': [{'code': 'en', 'prefix': '/'}, {'code': 'ru', 'prefix': '/ru/'},
                                           {'code': 'de', 'prefix': '/de/'}]}
    assert languages.page_type('https://x.com/ru/номера/', {}, info) == 'rooms'
    assert languages.page_type('https://x.com/de/zimmer/doppelzimmer/', {}, info) == 'room'
    assert languages.page_type('https://x.com/ru/kontakty/', {'h1': 'Контакты'}, info) == 'contact'
    assert languages.page_type('https://x.com/2024/05/news-item/', {'json_ld': [{'@type': 'BlogPosting'}]},
                               info) == 'blog-post'


# ---------------------------------------------------------------- registry v1 -> v2

V1 = {'type': 'group', 'group': {'name': 'Rose', 'site': 'https://rosegroup.com/', 'gsc_property': '',
                                 'ga4_property': ''},
      'hotels': [{'slug': 'alpha', 'name': 'Alpha', 'paths': ['/hotels/alpha/'], 'city': 'Dubai', 'country': 'AE',
                  'mirai_id': '1', 'booking_com_url': '', 'gsc_property': '', 'ga4_property': '', 'confirmed': True},
                 {'slug': 'gamma', 'name': 'Gamma', 'paths': ['/hotels/gamma/'], 'city': 'Hurghada',
                  'country': 'Egypt', 'mirai_id': '', 'booking_com_url': '', 'gsc_property': '',
                  'ga4_property': '', 'confirmed': True}],
      'confirmed_on': '2026-11-01'}


@pytest.mark.parametrize('name', ['site.json', 'group.json'])
def test_v1_upgrade(tmp_path, name):
    (tmp_path / name).write_text(json.dumps(V1), encoding='utf-8')
    reg = group.load(tmp_path)
    assert reg['version'] == 2 and reg['upgraded_from'] == 1
    assert reg['languages']['default'] == 'en'
    a = reg['hotels'][0]
    assert a['paths'] == {'en': ['/hotels/alpha/']}
    assert a['markets'][0] == {'country': 'GB', 'lang': 'en'}       # Dubai defaults
    assert reg['hotels'][1]['destination'] == 'hurghada'
    assert group.hotel_for('https://rosegroup.com/hotels/alpha/rooms/', reg) == 'alpha'
    assert group.default_paths(a, reg) == ['/hotels/alpha/']
    assert not group.is_single(reg)
    # saving writes v2
    saved = group.save(tmp_path, reg['group'], reg['hotels'])
    on_disk = json.loads((tmp_path / 'site.json').read_text(encoding='utf-8'))
    assert on_disk['version'] == 2 and on_disk['hotels'][0]['paths'] == {'en': ['/hotels/alpha/']}
    assert on_disk['hotels'][1]['country'] == 'EG'
    assert saved['type'] == 'group'


def test_v1_single_upgrade(tmp_path):
    v1 = {'hotels': [{'slug': 'sun', 'name': 'Sun', 'paths': ['/'], 'city': 'Dubai'}], 'group': {}}
    (tmp_path / 'site.json').write_text(json.dumps(v1), encoding='utf-8')
    reg = group.load(tmp_path)
    assert reg['type'] == 'single' and group.is_single(reg)
    assert group.hotel_dir(tmp_path, 'sun', reg) == tmp_path


def test_save_rejects_unknown_language(tmp_path):
    with pytest.raises(ValueError, match='add the language first'):
        group.save(tmp_path, {}, [{'slug': 'x', 'paths': {'en': ['/'], 'de': ['/de/']}}])


def test_edit_site(group_site, tmp_path):
    languages.detect(group_site, fetch=False)
    out = tmp_path / 'rosegroup.com'
    confirm(group_site, out, 'https://rosegroup.com/')
    reg, done, again = group.edit(out, {'add_market': [{'hotel': 'beta', 'country': 'kw', 'lang': 'ar'}],
                                        'remove_market': [{'hotel': 'beta', 'country': 'IN', 'lang': 'en'}],
                                        'rename_hotel': [{'hotel': 'gamma', 'name': 'Gamma Beach Resort'}]})
    beta = next(h for h in reg['hotels'] if h['slug'] == 'beta')
    assert {'country': 'KW', 'lang': 'ar'} in beta['markets']
    assert {'country': 'IN', 'lang': 'en'} not in beta['markets']
    assert not again
    reg, done, again = group.edit(out, {'add_language': [{'code': 'ru'}],
                                        'set_paths': [{'hotel': 'beta', 'lang': 'ru', 'paths': ['/ru/hotels/beta/']}]})
    assert again and {'code': 'ru', 'prefix': '/ru/'} in reg['languages']['list']
    assert '| Gamma Beach Resort' in group.table(reg)


# ---------------------------------------------------------------- markets

def test_markets():
    assert markets.destination('Al Ghardaqa') == 'hurghada'
    assert markets.destination('الغردقة') == 'hurghada'
    assert markets.destination('Sharm El Sheikh') == 'sharm-el-sheikh'
    assert markets.destination('Sheikh Zayed Road, Dubai') == 'dubai'
    assert markets.destination('Paris') == ''
    dest, ms = markets.defaults('Dahab')
    assert dest == 'dahab' and ms[0] == {'country': 'KZ', 'lang': 'ru'}
    # every site language gets a market (#8); Russia is swapped for Kazakhstan (#14)
    dest, ms = markets.defaults('Dibba Al-Fujairah', 'AE', langs=['en', 'ar', 'ru', 'es', 'fr', 'zh', 'de'])
    assert {m['lang'] for m in ms} == {'en', 'ar', 'ru', 'es', 'fr', 'zh', 'de'}
    assert {'country': 'KZ', 'lang': 'ru'} in ms and {'country': 'AE', 'lang': 'ar'} in ms
    assert not any(m['country'] == 'RU' for m in ms) and len(ms) <= 7
    dest, ms = markets.defaults('Hurghada', 'EG', langs=['en', 'ar', 'zh'])
    assert {'zh', 'ar'} <= {m['lang'] for m in ms} and len(ms) <= 7
    dest, ms = markets.defaults('Amman', 'Jordan')
    assert dest == '' and ms == [{'country': 'JO', 'lang': 'ar'}, {'country': 'GB', 'lang': 'en'}]
    assert all(len(markets.defaults(c)[1]) <= 7 for c in ('Dubai', 'Hurghada', 'Cairo'))
    assert markets.load()['status'].startswith('draft')


# ---------------------------------------------------------------- exact slice filters

def _reg_single_ml():
    return group.upgrade({'version': 2, 'type': 'single', 'group': {},
                          'languages': {'default': 'en', 'list': [{'code': 'en', 'prefix': '/'},
                                                                  {'code': 'ar', 'prefix': '/ar/'},
                                                                  {'code': 'ru', 'prefix': '/ru/'}]},
                          'hotels': [{'slug': 'sea', 'name': 'Sea', 'paths': {'en': ['/'], 'ar': ['/ar/'],
                                                                              'ru': ['/ru/']}}]})


def test_filters_single_default_excludes_other_languages():
    reg = _reg_single_ml()
    h = reg['hotels'][0]
    inc, exc = snapshot.slice_paths(h, reg, 'en')
    assert (inc, exc) == (['/'], ['/ar/', '/ru/'])
    f = snapshot.slice_filters('seaview.com', inc, exc)
    assert f['gsc'] == [{'groupType': 'and', 'filters': [
        {'dimension': 'page', 'operator': 'includingRegex',
         'expression': r'^https?://(?:www\.)?seaview\.com(?:)(?:[/?#]|$)'},
        {'dimension': 'page', 'operator': 'excludingRegex',
         'expression': r'^https?://(?:www\.)?seaview\.com(?:/(?:ar|ru))(?:[/?#]|$)'}]}]
    assert f['ga4'] == {'andGroup': {'expressions': [
        {'filter': {'fieldName': 'landingPage', 'stringFilter': {
            'matchType': 'PARTIAL_REGEXP', 'value': '^(?:)(?:[/?#]|$)', 'caseSensitive': False}}},
        {'notExpression': {'filter': {'fieldName': 'landingPage', 'stringFilter': {
            'matchType': 'PARTIAL_REGEXP', 'value': '^(?:/(?:ar|ru))(?:[/?#]|$)', 'caseSensitive': False}}}}]}}
    # behaviour (Python re agrees with RE2 on this subset)
    ok = lambda u: re.search(f['include'], u) and not re.search(f['exclude'], u)   # noqa: E731
    assert ok('https://seaview.com/rooms/')
    assert ok('https://www.seaview.com/')
    assert ok('https://seaview.com/arabian-nights/')                 # /ar only as a whole folder
    assert not ok('https://seaview.com/ar/')
    assert not ok('https://seaview.com/ru/nomera/')
    assert not ok('https://evil.com/?u=https://seaview.com/')


def test_filters_single_all_is_whole_site():
    reg = _reg_single_ml()
    inc, exc = snapshot.slice_paths(reg['hotels'][0], reg)
    assert exc == []
    assert snapshot.slice_filters('seaview.com', inc, exc)['gsc'] is not None   # '/' plus the folders: exact anyway
    assert snapshot.slice_filters('seaview.com', ['/'], [])['gsc'] is None


def test_filters_group_language_slice():
    reg = group.upgrade({'version': 2, 'type': 'group', 'group': {},
                         'languages': {'default': 'en', 'list': [{'code': 'en', 'prefix': '/'},
                                                                 {'code': 'ar', 'prefix': '/ar/'}]},
                         'hotels': [{'slug': 'alpha', 'name': 'A',
                                     'paths': {'en': ['/hotels/alpha/'], 'ar': ['/ar/hotels/alpha/']}}]})
    h = reg['hotels'][0]
    inc, exc = snapshot.slice_paths(h, reg, 'en')
    assert (inc, exc) == (['/hotels/alpha/'], [])
    f = snapshot.slice_filters('rosegroup.com', inc, exc)
    assert f['gsc'][0]['filters'] == [{'dimension': 'page', 'operator': 'includingRegex',
                                       'expression': r'^https?://(?:www\.)?rosegroup\.com(?:/hotels/alpha)(?:[/?#]|$)'}]
    assert re.search(f['include'], 'https://rosegroup.com/hotels/alpha/rooms/')
    assert not re.search(f['include'], 'https://rosegroup.com/ar/hotels/alpha/rooms/')
    assert not re.search(f['include'], 'https://rosegroup.com/hotels/alpha-2/')
    inc, exc = snapshot.slice_paths(h, reg, 'ar')
    f = snapshot.slice_filters('rosegroup.com', inc, exc)
    assert f['include'] == r'^https?://(?:www\.)?rosegroup\.com(?:/ar/hotels/alpha)(?:[/?#]|$)'
    inc, exc = snapshot.slice_paths(h, reg)
    f = snapshot.slice_filters('rosegroup.com', inc, exc)
    assert f['include'] == r'^https?://(?:www\.)?rosegroup\.com(?:/(?:ar/)?hotels/alpha)(?:[/?#]|$)'


def test_filters_translated_slug_both_encodings():
    f = snapshot.slice_filters('seaview.com', ['/ru/отели/sea/'], [])
    assert re.search(f['include'], 'https://seaview.com/ru/отели/sea/')
    assert re.search(f['include'], 'https://seaview.com/ru/%D0%BE%D1%82%D0%B5%D0%BB%D0%B8/sea/')
    assert re.search(f['include'], 'https://seaview.com/ru/%d0%be%d1%82%d0%b5%d0%bb%d0%b8/sea/')


def test_filters_many_paths_stay_short():
    """A group hotel whose room and facility pages sit in shared /room/ and /facility/ folders, in 7 languages:
    the old one-alternative-per-path regex passed 5,000 characters and Search Console answered HTTP 500."""
    langs = ['', '/ar', '/de', '/es', '/fr', '/ru', '/zh']
    inc = [f'{l}/{p}/' for l in langs for p in ['hotels/grand-palace-resort']
           + [f'room/deluxe-sea-view-room-{i}' for i in range(12)]
           + [f'facility/infinity-pool-and-spa-{i}' for i in range(9)]]
    f = snapshot.slice_filters('rosegroup.com', inc, [])
    assert len(f['include']) < 1000
    for p in inc:
        assert re.search(f['include'], 'https://rosegroup.com' + p + 'gallery/')
    for u in ['/room/', '/room/deluxe-sea-view-room-1-2/', '/it/room/deluxe-sea-view-room-1/', '/ar/hotels/other/',
              '/facility/infinity-pool-and-spa-99/', '/arhotels/grand-palace-resort/']:
        assert not re.search(f['include'], 'https://rosegroup.com' + u), u
    # a folder inside another one adds nothing
    assert snapshot.path_regex(['/hotels/a/', '/hotels/a/room/b/']) == '^(?:/hotels/a)(?:[/?#]|$)'


def test_gsc_rows_refuses_too_long_filter(monkeypatch):
    monkeypatch.setattr(snapshot, '_gsc_session', lambda: pytest.fail('must not call the API'))
    groups = [{'groupType': 'and', 'filters': [{'dimension': 'page', 'operator': 'includingRegex',
                                                'expression': 'x' * (snapshot.GSC_REGEX_MAX + 1)}]}]
    with pytest.raises(RuntimeError, match='page filter too long'):
        snapshot.gsc_rows('sc-domain:x.com', '2026-01-01', '2026-02-01', ['query'], groups)


def test_ga4_legacy_prefix_filter_is_anchored():
    from hotel_seo_tools import ga4
    f = ga4._filter(['/hotels/x/'])
    rx = f['filter']['stringFilter']['value']
    assert re.search(rx, '/hotels/x/rooms/') and not re.search(rx, '/ar/hotels/x/')
    assert ga4._filter(['/']) is None


# ---------------------------------------------------------------- snapshot pieces

def test_index_sample():
    rs = [{'url': f'https://x.com/{t}/{i}/', 'page_type': t, 'indexable': 'True'}
          for t, n in [('home', 1), ('rooms', 1), ('room', 6), ('dining', 4), ('offers', 3), ('offer', 5),
                       ('contact', 1), ('other', 9)] for i in range(n)]
    rs.append({'url': 'https://x.com/noindex/', 'page_type': 'home', 'indexable': 'False'})
    s = snapshot.index_sample(rs)
    assert len(s) == 15
    assert s[0] == 'https://x.com/home/0/' and 'https://x.com/noindex/' not in s
    assert not any('/other/' in u for u in s)
    assert {u.split('/')[3] for u in s} <= {'home', 'rooms', 'room', 'offer', 'dining', 'offers'}


def test_totals_check(tmp_path):
    for sl, rows_ in {'all': [100, 900], 'en': [60, 500], 'ar': [40, 400]}.items():
        d = tmp_path / 'gsc' / sl
        d.mkdir(parents=True)
        (d / 'months.json').write_text(json.dumps([{'date': '2026-01-01', 'clicks': rows_[0],
                                                    'impressions': rows_[1]}]), encoding='utf-8')
    out = snapshot.totals_check(tmp_path, ['en', 'ar'])
    assert out['search_console']['ok'] and out['search_console']['clicks_sum_of_languages'] == 100
    (tmp_path / 'gsc' / 'ar' / 'months.json').write_text(json.dumps([{'clicks': 10, 'impressions': 400}]),
                                                         encoding='utf-8')
    assert not snapshot.totals_check(tmp_path, ['en', 'ar'])['search_console']['ok']


def test_read_old_manifest(tmp_path):
    old = {'domain': 'x.com', 'type': 'single', 'hotels': {'sun': {
        'name': 'Sun', 'paths': ['/'], 'sources': {
            'search_console': {'status': 'ok', 'files': []}, 'ga4': {'status': 'skipped', 'reason': 'x'},
            'business_profile': {'status': 'ok', 'files': []},
            'keyword_volumes': {'status': 'ok', 'files': ['keywords/gsc-query-volumes.json']}}}},
        'site_wide': {}}
    f = tmp_path / 'manifest.json'
    f.write_text(json.dumps(old), encoding='utf-8')
    m = snapshot.read_manifest(f)
    h = m['hotels']['sun']
    assert m['manifest_version'] == 1
    assert set(h['all']) == {'search_console', 'ga4'}
    assert 'keyword_volumes' in h['sources'] and h['languages'] == {}


def test_keyword_language_ids():
    assert {k: keywords.LANG[k] for k in ('pl', 'cs', 'uk', 'nl', 'es', 'tr', 'fa')} == \
        {'pl': 1030, 'cs': 1021, 'uk': 1036, 'nl': 1010, 'es': 1003, 'tr': 1037, 'fa': 1064}
    langs = {m['lang'] for d in markets.load()['destinations'].values() for m in d.get('markets', [])}
    assert langs <= set(keywords.LANG)                                # every default market's language is known


# ---------------------------------------------------------------- collect_snapshot end to end (fake APIs)

@pytest.mark.parametrize('fixture', ['group_site', 'single_ml'])
def test_collect_slices_add_up(request, tmp_path, monkeypatch, fixture):
    """A fake Search Console / GA4 returns one click / session per crawled page that the slice's filter lets
    through. Exact slices: the languages add up to the hotel's all/ total, and no page is counted twice."""
    from hotel_seo_tools import bing, ga4, gbp, indexing
    crawl = request.getfixturevalue(fixture)
    data = json.loads((crawl / 'crawl.json').read_text(encoding='utf-8'))
    urls = [u['url'] for u in data['urls']]
    site = 'https://' + languages.host_of(urls[0]) + '/'
    languages.detect(crawl, fetch=False)
    out = tmp_path / 'site'
    confirm(crawl, out, site)

    def through(groups, url):
        for g in groups or []:
            for f in g['filters']:
                hit = re.search(f['expression'], url)
                if (f['operator'] == 'includingRegex') != bool(hit):
                    return False
        return True

    def ga4_through(expr, path):
        if not expr:
            return True
        if 'andGroup' in expr:
            return all(ga4_through(e, path) for e in expr['andGroup']['expressions'])
        if 'notExpression' in expr:
            return not ga4_through(expr['notExpression'], path)
        sf = expr['filter']['stringFilter']
        if expr['filter']['fieldName'] != 'landingPage':
            return True
        return bool(re.search(sf['value'], path))

    from urllib.parse import urlparse
    monkeypatch.setattr(snapshot, 'find_gsc_property', lambda host: 'sc-domain:' + host)
    monkeypatch.setattr(snapshot, 'gsc_rows', lambda prop, s, e, dims, groups=None: [
        {'date': '2026-01-01', 'clicks': sum(through(groups, u) for u in urls), 'impressions': 0}])
    monkeypatch.setattr(ga4, 'find_property', lambda host: ('properties/1', 'x'))
    monkeypatch.setattr(ga4, 'period', lambda prop, s, e, f=None: {
        'all': {'sessions': sum(ga4_through(f, urlparse(u).path) for u in urls)}})
    monkeypatch.setattr(ga4, 'report', lambda *a, **k: [])
    monkeypatch.setattr(indexing, 'inspect_all', lambda prop, site_, out_dir, **k: {
        'checked': True, 'inspected': k.get('extra_urls') or 'all'})
    monkeypatch.setattr(gbp, 'configured', lambda: (False, 'Business Profile is not set up on this machine'))
    monkeypatch.setattr(bing, 'configured', lambda: (False, 'Bing: not set up'))
    monkeypatch.setattr(snapshot, '_places', lambda *a: (_ for _ in ()).throw(snapshot.Skip('no map in tests')))
    monkeypatch.setattr(snapshot.paths, 'work_dir', lambda: tmp_path)

    res = snapshot.collect(str(out), str(crawl))
    assert res['totals_not_adding_up'] == {}
    m = snapshot.read_manifest(res['manifest'])
    assert m['manifest_version'] == 2 and m['pages_csv'].endswith('pages.csv')
    for slug, h in m['hotels'].items():
        hdir = out / f'snapshot-{m["date"]}' if m['type'] == 'single' else out / f'snapshot-{m["date"]}' / 'hotels' / slug
        check = json.loads((hdir / 'totals-check.json').read_text(encoding='utf-8'))
        assert check['search_console']['ok'] and check['ga4']['ok']
        assert check['search_console']['all']['clicks'] > 0
        for code, sl in h['languages'].items():
            if code in h['paths']:
                assert sl['search_console']['status'] == 'ok' and sl['index_sample']['status'] == 'ok'
                assert (hdir / 'gsc' / code / 'queries.json').exists()
            else:
                assert sl['search_console']['status'] == 'skipped'
    if fixture == 'group_site':
        assert 'beta/languages/ar/search_console' in res['not_ok']
        gamma = out / f'snapshot-{m["date"]}' / 'hotels' / 'gamma' / 'gsc'
        sums = {sl: json.loads((gamma / sl / 'months.json').read_text(encoding='utf-8'))[0]['clicks']
                for sl in ('all', 'en', 'ar')}
        assert sums == {'all': 6, 'en': 3, 'ar': 3}
    else:
        sea = out / f'snapshot-{m["date"]}' / 'gsc'
        sums = {sl: json.loads((sea / sl / 'months.json').read_text(encoding='utf-8'))[0]['clicks']
                for sl in ('all', 'en', 'ar', 'ru')}
        assert sums == {'all': 15, 'en': 5, 'ar': 5, 'ru': 5}
    assert 'keywords' not in json.dumps(m['hotels'])                  # Keyword Planner is no longer in the snapshot


def test_unrendered_gtranslate_shortcode_is_not_the_plugin():
    from hotel_seo_tools import languages as lg
    hay = lg.UNRENDERED_SHORTCODE.sub(' ', '<div class="elementor-shortcode">[gtranslate]</div><link id="pll-css">')
    found = next(name for name, _, rx in lg.PLUGINS if __import__('re').search(rx, hay, 2))
    assert found == 'polylang'


def test_places_fall_back_to_site_structured_data(tmp_path, monkeypatch):
    from hotel_seo_tools import group as g, geo, snapshot as sn
    crawl = tmp_path / 'crawl-2026-12-11'
    crawl.mkdir()
    (crawl / 'crawl.json').write_text(json.dumps({'urls': [{'url': 'https://x.com/', 'json_ld': [
        {'@context': 'https://schema.org', '@graph': [{'@type': 'Hotel', 'geo': {'latitude': '25.6', 'longitude':
                                                                                  '56.2'}}]}]}]}), encoding='utf-8')
    monkeypatch.setattr(g, 'latest_crawl', lambda d: crawl)
    monkeypatch.setattr(geo, 'geocode', lambda q: {'found': False})
    monkeypatch.setattr(geo, 'nearby', lambda lat, lon: {'lat': lat})
    files = sn._places({'name': 'H', 'paths': {'en': ['/']}}, None, tmp_path / 'places', 'x.com')
    loc = json.loads(open(files[0], encoding='utf-8').read())
    assert loc['lat'] == 25.6 and 'structured data' in loc['source']
