"""Bing in keyword research: the key, the two keyword calls, and that Bing never blocks or changes Google's research.
Bing is never called."""
import json
import time
from datetime import date, timedelta

import pytest
import requests

from hotel_seo_tools import apikeys, bing, group, keyword_research as kr
from test_keywords import SEEDS, _label_all, fake_apis, site  # noqa: F401 - fixtures

KEY = 'secret-bing-key'


@pytest.fixture
def key(tmp_path, monkeypatch):
    monkeypatch.setattr(apikeys.paths, 'work_dir', lambda: tmp_path)
    monkeypatch.setattr(bing, 'CONFIG', tmp_path / 'bing.json')
    (tmp_path / '.env').write_text(f'BING_WEBMASTER_API_KEY={KEY}\n', encoding='utf-8')
    return tmp_path


def test_key_from_env_then_saved(key):
    assert bing.key() == KEY and bing.configured()[0] and KEY in apikeys.secrets()
    bing.CONFIG.write_text(json.dumps({'api_key': 'saved'}), encoding='utf-8')
    assert bing.key() == KEY                                        # .env first
    (key / '.env').unlink()
    assert bing.key() == 'saved'
    bing.CONFIG.write_text('broken', encoding='utf-8')
    ok, why = bing.configured()
    assert not ok and 'BING_WEBMASTER_API_KEY' in why


def test_errors_never_show_the_key(key, monkeypatch):
    def down(url, params=None, timeout=0):
        raise requests.ConnectionError(f'{url}?apikey={params["apikey"]}')
    monkeypatch.setattr(requests, 'get', down)
    with pytest.raises(RuntimeError) as e:
        bing.related('hotel', 'GB', 'en')
    assert KEY not in str(e.value)

    class R:
        status_code, text = 400, f'bad key {KEY}'
    monkeypatch.setattr(requests, 'get', lambda *a, **k: R)
    with pytest.raises(RuntimeError, match='400') as e:
        bing.related('hotel', 'GB', 'en')
    assert KEY not in str(e.value)


def test_related_and_own_searches(monkeypatch):
    seen = {}
    ms = lambda days: f'/Date({int((time.time() - days * 86400) * 1000)}-0700)/'   # noqa: E731

    def call(method, **p):
        seen[method] = p
        return {'GetRelatedKeywords': [{'Query': 'a', 'Impressions': 5, 'BroadImpressions': 9},
                                       {'Query': 'b', 'Impressions': 50, 'BroadImpressions': 90}],
                'GetUserSites': [{'Url': 'https://www.seaview.com/'}],
                'GetQueryStats': [
                    {'Query': 'x', 'Impressions': 10, 'Clicks': 1, 'AvgImpressionPosition': 4, 'Date': ms(7)},
                    {'Query': 'x', 'Impressions': 30, 'Clicks': 2, 'AvgImpressionPosition': 8, 'Date': ms(14)},
                    {'Query': 'old', 'Impressions': 10, 'Clicks': 1, 'AvgImpressionPosition': 4, 'Date': ms(200)}],
                }[method]
    monkeypatch.setattr(bing, '_call', call)
    assert [r['keyword'] for r in bing.related('q', 'DE', 'de')] == ['b', 'a']
    p = seen['GetRelatedKeywords']
    assert (p['country'], p['language']) == ('de', 'de-DE')
    assert date.fromisoformat(p['endDate']) - date.fromisoformat(p['startDate']) == timedelta(days=28)
    assert bing.own_searches('https://seaview.com/') == {'x': {'impressions': 40, 'clicks': 3, 'position': 7.0}}
    assert bing.own_searches('https://other.com/') is None
    monkeypatch.setattr(bing, '_call', lambda *a, **k: [{'Something': 1}])
    with pytest.raises(RuntimeError, match='expected form'):
        bing.related('q', 'DE', 'de')


def _prepare(site):  # noqa: F811
    dom, slug = str(site), group.load(str(site))['hotels'][0]['slug']
    kr.keyword_sources(dom, slug, 'ru-KZ')
    kr.save_keyword_seeds(dom, slug, 'ru-KZ', SEEDS)
    return dom, slug


def test_bing_adds_ideas_and_columns(site, fake_apis, tmp_path, monkeypatch):  # noqa: F811
    asked = []

    def related(q, country, lang):
        asked.append(q)
        return [{'keyword': 'отель хургада номера', 'impressions': 70}] + \
            [{'keyword': f'{q} бинг {i}', 'impressions': 60 - i} for i in range(30)]
    monkeypatch.setattr(kr.bing, 'configured', lambda: (True, ''))
    monkeypatch.setattr(kr.bing, 'related', related)
    monkeypatch.setattr(kr.bing, 'own_searches', lambda s: {'Отель Хургада номера': {'position': 12.0}})
    dom, slug = _prepare(site)
    res = kr.keyword_expand(dom, slug, 'ru-KZ')
    assert res['bing']['status'] == 'ok' and res['bing']['calls'] == len(asked) == 5
    kdir = group.hotel_dir(dom, slug) / 'keywords' / 'ru-KZ'
    rows = {r['keyword']: r for r in kr.load_candidates(kdir)}
    r = rows['отель хургада номера']
    assert (r['bing_impressions'], r['bing_position'], r['volume']) == (70, 12.0, 2400)     # Google's volume kept
    only = [r for r in rows.values() if r['sources'] == ['bing']]
    assert 0 < len(only) <= 5 * kr.BING_NEW_PER_SEED
    kr.keyword_expand(dom, slug, 'ru-KZ')
    assert len(asked) == 5                                           # cached for 30 days
    _label_all(dom, slug)
    kr.keyword_score(dom, slug, 'ru-KZ')
    assert {r['keyword']: r for r in kr.load_scored(kdir)}['отель хургада номера']['bing_position'] == 12.0
    kr.build_keyword_map(dom, slug)
    data = {**kr.hotel_data(dom, slug), 'domain': dom}
    from openpyxl import load_workbook
    ws = load_workbook(kr._xlsx(tmp_path / 'o.xlsx', [data], kr.today()))['Opportunities']
    head = [c.value for c in ws[1]]
    line = next(r for r in ws.iter_rows(min_row=2, values_only=True) if r[2] == 'отель хургада номера')
    assert dict(zip(head, line))['Bing impressions'] == 70 and len(head) == len(line) == 14


def test_bing_problem_never_stops_the_research(site, fake_apis, monkeypatch):  # noqa: F811
    def broken(*a, **k):
        raise RuntimeError('Bing: 400 key refused')
    dom, slug = _prepare(site)
    without = kr.keyword_expand(dom, slug, 'ru-KZ')
    assert without['bing']['status'].startswith('skipped')
    monkeypatch.setattr(kr.bing, 'configured', lambda: (True, ''))
    monkeypatch.setattr(kr.bing, 'related', broken)
    monkeypatch.setattr(kr.bing, 'own_searches', broken)
    res = kr.keyword_expand(dom, slug, 'ru-KZ')
    assert 'key refused' in res['bing']['status'] and res['candidates'] == without['candidates']
