"""keywords command: normalisation, scoring, page choice, tracked set, and an end-to-end run with fake Keyword
Planner / Serper answers (no Google or Serper call is ever made)."""
import json
import math
from urllib.parse import quote

import pytest

from hotel_seo_tools import group, keyword_research as kr, keywords, languages, pdf, serp

SITE = 'https://seaview.com'


# ---------------------------------------------------------------- normalisation and variants

def test_norm_arabic_forms_and_accents():
    assert kr.norm('فندق الإسكندرية') == kr.norm('فندق الاسكندريه')
    assert kr.norm('مستشفى') == kr.norm('مستشفي')
    assert kr.norm('Hôtel  Sharm-El-Sheikh!') == 'hotel sharm el sheikh'
    assert kr.norm('отель ёлка') == 'отель елка'
    assert kr.norm('Отель Й') == 'отель й'                         # й is its own Russian letter: kept


def test_variant_key_transliterations():
    k = kr.variant_key
    assert k('Sharm el Sheikh hotel') == k('sharm el sheik hotel') == k('sharm elsheikh hotel') == k('sharm hotel')
    assert k('Al Ghardaqa resort') == k('hurghada resort') == k('hurgada resort')
    assert k('el gouna hotel') == k('al gouna hotel')
    assert k('dubai hotel') != k('hurghada hotel')


def test_merge_candidates_keeps_gsc_and_merges_variants():
    seeds = [{'keyword': 'sharm el sheikh hotel', 'type': 'generic', 'norm': 'sharm el sheikh hotel'}]
    vrows = [{'keyword': 'sharm el sheikh hotel', 'volume': 900, 'monthly': []},
             {'keyword': 'sharm el sheik hotel', 'volume': 50, 'monthly': []},
             {'keyword': 'tiny query', 'volume': 0, 'monthly': []}] + \
            [{'keyword': f'idea {i}', 'volume': 100 - i, 'monthly': []} for i in range(10)]
    for v in vrows:
        v.update({k: '' for k in ('trend_12m_pct', 'peak', 'peak_avg', 'competition', 'low_top_bid', 'high_top_bid')})
    gsc = {'tiny query': {'query': 'tiny query', 'clicks': 1, 'impressions': 5, 'position': 9.0, 'pages': []},
           'sharm el sheik hotel': {'query': 'sharm el sheik hotel', 'clicks': 2, 'impressions': 40, 'position': 12.0,
                                    'pages': [{'page': SITE + '/', 'impressions': 40}]}}
    ideas = {f'idea {i}': {} for i in range(10)}
    out = kr.merge_candidates(seeds, ideas, vrows, gsc, {}, cap=3)
    kws = [r['keyword'] for r in out]
    assert 'tiny query' in kws                                       # every Search Console query with impressions
    lead = next(r for r in out if r['keyword'] == 'sharm el sheikh hotel')
    assert lead['variants'] == ['sharm el sheik hotel'] and lead['gsc_impressions'] == 40
    assert lead['sources'] == ['gsc', 'seed']
    assert len(out) == 3


def test_parse_market_and_nice():
    assert kr.parse_market('de-DE') == kr.parse_market('DE-de') == kr.parse_market('de_de') == \
        {'country': 'DE', 'lang': 'de'}
    with pytest.raises(ValueError):
        kr.parse_market('germany')
    assert [kr.nice(x) for x in (1287, 87, 4, 14800, 0)] == ['1,300', '87', '4', '15,000', '0']


# ---------------------------------------------------------------- scoring

def test_scoring_maths():
    cfg = kr.config()
    base = {'volume': 1000, 'relevance': 3, 'peak_avg': None}
    s, vf, rf, wf = kr.score_one({**base, 'type': 'brand', 'position': 1}, cfg)
    assert wf == 1.0 and vf == pytest.approx(math.log10(1010)) and s == pytest.approx(round(vf, 4), abs=1e-4)
    assert kr.score_one({**base, 'type': 'feature', 'position': 2}, cfg)[3] == 0.5      # protect
    assert kr.score_one({**base, 'type': 'feature', 'position': 14}, cfg)[3] == 1.0     # close to page one
    assert kr.score_one({**base, 'type': 'feature', 'position': 35}, cfg)[3] == 0.7
    assert kr.score_one({**base, 'type': 'feature', 'position': None}, cfg)[3] == 0.6
    assert kr.score_one({**base, 'type': 'generic', 'position': 80}, cfg)[3] == 0.15
    assert kr.score_one({**base, 'type': 'feature', 'position': 14}, cfg, ota_share=0.8)[3] == 0.5
    assert kr.score_one({**base, 'type': 'feature', 'relevance': 2, 'position': 14}, cfg)[2] == 0.6
    seasonal = kr.score_one({'volume': 100, 'peak_avg': 900, 'relevance': 3, 'type': 'seasonal', 'position': None},
                            cfg)
    assert seasonal[1] == pytest.approx(math.log10(910)) and seasonal[3] == 0.5


def test_why_is_plain_and_rounded():
    w = kr.why({'volume': 1287, 'type': 'feature', 'position': 14}, 'Germany')
    assert w == 'People in Germany search this about 1,300 times a month; you are at position 14, close to page one.'
    assert '—' not in w


def test_trend_and_peak():
    monthly = [{'month': f'2026-{m:02d}', 'searches': 100} for m in range(1, 13)]
    for m in (10, 11, 12):
        monthly[m - 1]['searches'] = 600
    trend, peak, peak_avg = kr._trend(monthly)
    assert peak == 'peaks Oct to Dec' and peak_avg == 600 and trend == 500


# ---------------------------------------------------------------- page choice

def _page(path, t, lang='en'):
    return {'url': SITE + quote(path, safe='/'), 'page': SITE + quote(path, safe='/'), 'page_type': t, 'lang': lang,
            'title': path, 'h1': ''}


PAGES = [_page('/', 'home'), _page('/rooms/', 'rooms'), _page('/rooms/deluxe-sea-view/', 'room'),
         _page('/rooms/family-suite/', 'room'), _page('/ru/', 'home', 'ru'), _page('/ru/kontakty/', 'contact', 'ru'),
         _page('/faq/', 'faq')]


def test_map_gsc_page_wins():
    cfg = kr.config()
    r = {'keyword': 'sea view resort hurghada', 'type': 'room-offer',
         'gsc_pages': [{'page': SITE + '/', 'impressions': 300}]}
    t, flags, ev = kr.choose_page(r, 'en', [p for p in PAGES if p['lang'] == 'en'], PAGES, cfg)
    assert t == SITE + '/' and not flags and 'Search Console' in ev


def test_map_page_type_and_similarity():
    cfg = kr.config()
    en = [p for p in PAGES if p['lang'] == 'en']
    t, flags, _ = kr.choose_page({'keyword': 'family suite hurghada', 'type': 'room-offer', 'gsc_pages': []}, 'en',
                                 en, PAGES, cfg)
    assert t == SITE + '/rooms/family-suite/' and not flags
    t, flags, _ = kr.choose_page({'keyword': 'hotel room with balcony', 'type': 'room-offer', 'gsc_pages': []},
                                 'en', en, PAGES, cfg)
    assert 'ambiguous' in flags                                      # two room pages, no word matches
    t, flags, _ = kr.choose_page({'keyword': 'is parking free', 'type': 'question', 'gsc_pages': []}, 'en', en,
                                 PAGES, cfg)
    assert t == SITE + '/faq/'


def test_map_gap_missing_language_conflict():
    cfg = kr.config()
    ru = [p for p in PAGES if p['lang'] == 'ru']
    t, flags, ev = kr.choose_page({'keyword': 'отель с семейным номером', 'type': 'room-offer', 'gsc_pages': []},
                                  'ru', ru, PAGES, cfg)
    assert t == '' and flags == ['missing-language'] and '/rooms/' in ev
    t, flags, _ = kr.choose_page({'keyword': 'отель рядом с аэропортом', 'type': 'landmark', 'gsc_pages': []},
                                 'ru', ru, PAGES, cfg)
    assert t == SITE + '/ru/'                                         # location missing: home is the next fit
    t, flags, _ = kr.choose_page({'keyword': 'новогодний ужин', 'type': 'seasonal', 'gsc_pages': []}, 'ru', ru,
                                 PAGES, cfg)
    assert flags == ['gap']
    r = {'keyword': 'sea view hotel rooms', 'type': 'room-offer',
         'gsc_pages': [{'page': SITE + '/rooms/', 'impressions': 100}, {'page': SITE + '/', 'impressions': 80}]}
    t, flags, _ = kr.choose_page(r, 'en', [p for p in PAGES if p['lang'] == 'en'], PAGES, cfg)
    assert 'conflict' in flags and t == SITE + '/rooms/'
    assert kr._action({}, t, flags) == 'merge'


# ---------------------------------------------------------------- end to end (fake APIs)

def _fake_monthly(v):
    return [{'month': f'2026-{m:02d}', 'searches': v} for m in range(1, 13)]


@pytest.fixture
def site(single_ml, tmp_path, monkeypatch):
    """seaview.com after initiate-seo: site.json v2, pages.csv, a v2 snapshot with a Russian Search Console slice."""
    monkeypatch.setattr(kr.paths, 'work_dir', lambda: tmp_path)
    monkeypatch.setattr(kr, 'CACHE_DIR', tmp_path / 'cache')
    languages.detect(single_ml, fetch=False)
    det = group.detect(single_ml)
    h = det['hotels'][0]
    dom = tmp_path / 'seaview.com'
    group.save(dom, {'name': 'Sea View', 'site': SITE + '/'},
               [{k: h[k] for k in ('slug', 'name', 'city', 'country', 'paths', 'markets')}], det['languages'])
    group.partition(single_ml, dom)
    snap = dom / 'snapshot-2026-12-01'
    (snap / 'gsc' / 'ru').mkdir(parents=True)
    (snap / 'gsc' / 'all').mkdir(parents=True)
    (snap / 'places').mkdir()
    (snap / 'manifest.json').write_text(json.dumps({'manifest_version': 2, 'crawl_dir': str(single_ml),
                                                    'hotels': {}, 'type': 'single'}), encoding='utf-8')
    (snap / 'gsc' / 'all' / 'property.json').write_text(json.dumps(
        {'property': 'sc-domain:seaview.com', 'filter': None, 'from': '2025-08-01', 'to': '2026-11-28'}),
        encoding='utf-8')
    (snap / 'gsc' / 'ru' / 'query-page.json').write_text(json.dumps([
        {'query': 'си вью резорт хургада', 'page': SITE + '/ru/', 'clicks': 40, 'impressions': 300, 'position': 1.4},
        {'query': 'отель хургада номера', 'page': SITE + '/ru/nomera/', 'clicks': 5, 'impressions': 200,
         'position': 14.0}], ensure_ascii=False), encoding='utf-8')
    (snap / 'places' / 'nearby.json').write_text(json.dumps({'places': {
        'hotel': [{'name': 'Rival Beach Hotel', 'distance_m': 300}],
        'attraction': [{'name': 'Hurghada Marina', 'name_local': 'Марина Хургады', 'distance_m': 2000}]}},
        ensure_ascii=False), encoding='utf-8')
    return dom


@pytest.fixture
def fake_apis(monkeypatch):
    calls = {'ideas': 0, 'volumes': 0, 'serp': 0, 'gsc': 0}

    def ideas(seeds, url, out_dir, countries, lang, limit=None, country_code=''):
        calls['ideas'] += 1
        assert countries == ('KZ',) and lang == 'ru'                  # the market's country and language
        return {'checked': True, 'rows': [{'keyword': 'отель хургада all inclusive', 'avg_monthly_searches': 1300,
                                           'competition': 'HIGH', 'low_top_bid': 0.2, 'high_top_bid': 0.9}]}

    def volumes(kws, out_dir='.', countries=('AE',), language='en', country_code='', save=True):
        calls['volumes'] += 1
        assert countries == ('KZ',) and language == 'ru'
        v = {'си вью резорт хургада': 320, 'отель хургада номера': 2400, 'отель хургада all inclusive': 1300,
             'новый год хургада отель': 200}
        return {'checked': True, 'rows': [{'keyword': k, 'avg_monthly_searches': v.get(kr.norm(k), 10),
                                           'competition': 'LOW', 'low_top_bid': 0.1, 'high_top_bid': 0.5,
                                           'monthly': _fake_monthly(v.get(kr.norm(k), 10)), 'close_variants': []}
                                          for k in kws]}

    def gsc_rows(prop, s, e, dims, groups=None):
        calls['gsc'] += 1
        assert groups[0]['filters'][-1] == {'dimension': 'country', 'operator': 'equals', 'expression': 'kaz'}
        return [{'query': 'си вью резорт хургада', 'page': SITE + '/ru/', 'clicks': 30, 'impressions': 250,
                 'position': 1.2}]

    def rank(keyword, site, prefixes, hotel_name, city, country='', hl='en', pages=3, rival_names=(), gl=None):
        calls['serp'] += 1
        return {'keyword': keyword, 'position': 2, 'url': site, 'credits': 1,
                'above': [{'position': 1, 'title': 'x', 'domain': 'booking.com'}],
                'composition': {'mix': {'booking site': 8, 'own hotel': 1, 'other': 1}}, 'map_pack': {'shown': True},
                'gl': gl}

    from hotel_seo_tools import snapshot
    monkeypatch.setattr(kr.bing, 'configured', lambda: (False, 'no key'))
    monkeypatch.setattr(keywords, 'ideas', ideas)
    monkeypatch.setattr(keywords, 'volumes', volumes)
    monkeypatch.setattr(snapshot, 'gsc_rows', gsc_rows)
    monkeypatch.setattr(serp, 'rank', rank)
    monkeypatch.setattr(kr.time, 'sleep', lambda s: None)
    return calls


SEEDS = [{'keyword': 'си вью резорт хургада', 'type': 'brand'},
         {'keyword': 'Sea View Resort Hurghada', 'type': 'brand'},
         {'keyword': 'отель хургада номера', 'type': 'room-offer'},
         {'keyword': 'новый год хургада отель', 'type': 'seasonal'},
         {'keyword': 'отель хургада номера', 'type': 'room-offer'},          # duplicate
         {'keyword': 'hurghada family hotel', 'type': 'feature'}]            # Latin in ru-KZ: warning


def _label_all(dom, slug):
    rows = kr.keyword_candidates(dom, slug, 'ru-KZ')['rows']
    labels = []
    for r in rows:
        k = kr.norm(r['keyword'])
        t = {'си вью резорт хургада': 'brand', 'sea view resort hurghada': 'brand',
             'отель хургада номера': 'room-offer', 'новый год хургада отель': 'seasonal',
             'отель хургада all inclusive': 'feature', 'hurghada family hotel': 'feature'}.get(k, 'generic')
        labels.append({'keyword': r['keyword'], 'keep': True, 'type': t, 'intent': 'book', 'relevance': 3,
                       'variant_group': '', 'english': '' if k == 'новый год хургада отель' else f'meaning of {k}'})
    labels.append({'keyword': 'Rival Beach Hotel', 'keep': True, 'type': 'competitor', 'intent': 'navigational',
                   'relevance': 0})
    return kr.save_keyword_labels(dom, slug, 'ru-KZ', labels)


def test_end_to_end(site, fake_apis, tmp_path):
    dom = str(site)
    slug = group.load(dom)['hotels'][0]['slug']
    src = kr.keyword_sources(dom, slug, 'ru-KZ')
    assert src['gsc_language_queries'] == 2 and src['gsc_country_queries'] == 1
    assert 'Марина Хургады' in src['place_names'] and 'хургада' in src['place_names']
    assert src['pages_in_language'] == 5 and src['competitor_hotels'] == ['Rival Beach Hotel']

    res = kr.save_keyword_seeds(dom, slug, 'ru-KZ', SEEDS)
    assert res['seeds'] == 5
    assert any('duplicate' in w for w in res['warnings'])
    assert any('hurghada family hotel' in w and 'latin' in w for w in res['warnings'])
    assert not any('Sea View Resort Hurghada' in w for w in res['warnings'])   # Latin brand: fine

    res = kr.keyword_expand(dom, slug, 'ru-KZ')
    assert res['keyword_planner']['ideas_calls'] == 1 and res['keyword_planner']['volume_calls'] == 1
    before = dict(fake_apis)
    res = kr.keyword_expand(dom, slug, 'ru-KZ')                      # cached: no Keyword Planner call
    assert fake_apis['ideas'] == before['ideas'] and fake_apis['volumes'] == before['volumes']
    assert res['keyword_planner']['ideas_calls'] == 0 and res['keyword_planner']['volume_calls'] == 0
    kdir = group.hotel_dir(dom, slug) / 'keywords' / 'ru-KZ'
    for f in ('sources.json', 'seeds.json', 'ideas.csv', 'volumes.csv', 'candidates.csv'):
        assert (kdir / f).exists()
    first = kr._csv_read(kdir / 'candidates.csv')[0]
    assert first['market'] == 'ru-KZ' and first['generated_on'] and first['data_to'] == '2026-11-28'

    lab = _label_all(dom, slug)
    assert lab['still_to_label'] == 0 and lab['not_candidates'] == ['Rival Beach Hotel']

    est = kr.keyword_serp_check(dom, slug, 'ru-KZ', top_n=3)
    assert est['max_credits'] > 0 and fake_apis['serp'] == 0           # estimate only: nothing spent
    kr.keyword_serp_check(dom, slug, 'ru-KZ', top_n=3, confirm=True)
    serp_json = json.loads((kdir / 'serp.json').read_text(encoding='utf-8'))
    assert all(e['market']['gl'] == 'kz' for e in serp_json['results'].values())

    sc = kr.keyword_score(dom, slug, 'ru-KZ')
    scored = {r['keyword']: r for r in kr.load_scored(kdir)}
    assert scored['отель хургада номера']['why'].startswith('People in Kazakhstan search this about 2,400 times')
    assert scored['новый год хургада отель']['peak'] == ''           # flat fake months: no peak
    assert set(sc['by_priority']) <= {'high', 'medium', 'low'}

    m = kr.build_keyword_map(dom, slug)
    rows = {r['keyword']: r for r in kr._csv_read(group.hotel_dir(dom, slug) / 'keyword-map.csv')}
    assert rows['отель хургада номера']['target_page'] == SITE + '/ru/nomera/'      # Search Console page wins
    assert rows['си вью резорт хургада']['target_page'] == SITE + '/ru/'
    assert rows['новый год хургада отель']['action'] == 'create page'               # no offer / blog page: gap
    assert m['rows'] == len(scored)

    brands = [k for k, r in scored.items() if r['type'] == 'brand']
    with pytest.raises(ValueError, match='track'):
        kr.save_tracked_keywords(dom, slug, 'ru-KZ', brands[:1])
    with pytest.raises(ValueError, match='brand'):
        kr.save_tracked_keywords(dom, slug, 'ru-KZ', [k for k in scored if k not in brands])
    tr = kr.save_tracked_keywords(dom, slug, 'ru-KZ', list(scored))
    data = json.loads((group.hotel_dir(dom, slug) / 'tracked.json').read_text(encoding='utf-8'))
    base = {k['keyword']: k['baseline_position'] for k in data['markets']['ru-KZ']['keywords']}
    assert base['си вью резорт хургада'] == 1.2 and tr['tracked'] == len(scored)

    draft = kr.build_keyword_document(dom)
    need = draft['needs'][slug]
    assert need['meanings'] == ['новый год хургада отель']
    assert len(need['briefs']) == 1
    bad = {'hotels': {slug: {'summary': ['One — two.', 'b', 'c', 'd', 'e'], 'briefs': {}, 'meanings': {}}}}
    res = kr.build_keyword_document(dom, narrative=bad)
    assert not res['rendered']
    assert any('em dash' in p for p in res['problems'])
    assert any('English meaning missing' in p for p in res['problems'])
    assert any('brief missing' in p for p in res['problems'])

    narrative = {'hotels': {slug: {
        'summary': ['Most guests who search for you come from Russia.',
                    'Your own name is in the top 3 in Russia.',
                    'Rooms in Hurghada get about 2,400 searches a month from Russia.',
                    'A New Year page in Russian would serve a seasonal search.',
                    'We will follow 6 searches each month.'],
        'briefs': {k: 'A Russian page on New Year at the hotel: dinner, dates, prices [CONFIRM].'
                   for k in need['briefs']},
        'meanings': {'новый год хургада отель': 'Hurghada hotel New Year'}}}}
    res = kr.build_keyword_document(dom, narrative=narrative, render_pdf=False)
    assert res['rendered'], res
    out = json.loads((site / f'keyword-research-{kr.today()}' / 'keyword-research.json').read_text(encoding='utf-8'))
    doc = out['documents'][0]
    pdf.validate(doc)                                                # the document JSON is valid for pdf.py
    assert doc['title'] == 'Keyword Research'
    text = json.dumps(doc, ensure_ascii=False)
    assert 'Hurghada hotel New Year' in text and '\\u04' not in text
    assert '—' not in text

    from openpyxl import load_workbook
    xlsx = next(f for f in res['files'] if f.endswith('.xlsx'))
    wb = load_workbook(xlsx)
    assert wb.sheetnames == ['Summary', 'Opportunities', 'Keyword map', 'Pages to create', 'Tracked', 'Method']
    opp = wb['Opportunities']
    assert [c.value for c in opp[1]][:4] == ['Hotel', 'Market', 'Keyword', 'In English']
    assert opp.freeze_panes == 'A2' and opp.auto_filter.ref
    assert 'си вью резорт хургада' in [c.value for c in opp['C']]   # Cyrillic survives the round trip


def test_arabic_round_trip_and_rtl(tmp_path):
    rows = [['الغردقة فندق', 'x']]
    data = [{'hotel': 'H', 'slug': 'h', 'domain': str(tmp_path), 'markets': [], 'pages_to_make': [], 'tracked': {}}]
    from openpyxl import Workbook, load_workbook
    p = tmp_path / 'a.xlsx'
    wb = Workbook()
    ws = wb.active
    ws.append(rows[0])
    wb.save(p)
    assert load_workbook(p).active['A1'].value == 'الغردقة فندق'
    assert kr.script_of('الغردقة فندق') == 'arabic' and kr.script_of('Sea View') == 'latin'
    html = pdf.build_html(pdf.validate({'hotel': 'H', 'title': 'Keyword Research', 'date': '5 Dec', 'sections': [
        {'title': 'T', 'blocks': [{'table': {'columns': ['a'], 'rows': [['الغردقة فندق']]}}]}]}))
    assert '<td dir="auto"' in html and 'الغردقة فندق' in html
    assert data  # keeps the shape documented for _xlsx


def test_language_ids_used_by_markets_are_known():
    langs = {m['lang'] for d in kr.markets.load()['destinations'].values() for m in d.get('markets', [])}
    assert langs <= set(keywords.LANG)


@pytest.mark.skipif(not pytest.importorskip('playwright'), reason='playwright missing')
def test_pdf_renders_arabic_and_cyrillic(tmp_path):
    doc = {'hotel': 'Sea View Resort', 'title': 'Keyword Research', 'date': '5 Dec 2026', 'sections': [
        {'title': 'Top opportunities: Egypt (Arabic)', 'blocks': [{'table': {
            'columns': ['Search', 'In English', 'Searches a month'],
            'rows': [['فندق في الغردقة مع شاطئ خاص', 'hotel in Hurghada with a private beach', '1,300'],
                     ['отель хургада номера', 'Hurghada hotel rooms', '2,400']]}}]}],
        'footer': 'Prepared by MetaHotels.'}
    try:
        res = pdf.render(doc, tmp_path, keep_html=True, name='Keyword Research - Sea View Resort - 5 Dec 2026.pdf')
    except Exception as e:  # noqa: BLE001 - no Chromium on this machine
        pytest.skip(f'Chromium not available: {e}')
    assert res['file'].endswith('Keyword Research - Sea View Resort - 5 Dec 2026.pdf')
    assert (tmp_path / 'Keyword Research - Sea View Resort - 5 Dec 2026.pdf').stat().st_size > 5000


def test_month_span_and_plain_english():
    from hotel_seo_tools import keyword_research as kr
    assert kr.month_span([6, 7, 8]) == 'Jun to Aug'
    assert kr.month_span([12, 1, 2]) == 'Dec to Feb'
    assert kr.month_span([1, 6, 12]) == 'Dec to Jan and Jun'
    assert kr.plain_english('dibba mountain park resort') and not kr.plain_english('hôtel dibba')
    assert not kr.plain_english('фуджейра')
