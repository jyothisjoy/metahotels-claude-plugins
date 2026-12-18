"""ru-RU: the Wordstat plan and guide, reading results in every shape, and a run up to the document. Yandex is never
called."""
import os
import time

import pytest

from hotel_seo_tools import group, keyword_research as kr, pdf, wordstat
from test_keywords import site  # noqa: F401 - fixture

PHRASES = [{'phrase': p, 'english': e} for p, e in (
    ('отель хургада', 'hotel Hurghada'), ('си вью хургада', 'Sea View Hurghada'),
    ('отели хургады 5 звезд', '5 star hotels'), ('новый год хургада', 'New Year Hurghada'),
    ('хургада первая линия', 'Hurghada beachfront'))]
# the page text as Chrome gives it (2026-12-18)
PAGE = '''Title: Топ запросов — Яндекс Вордстат
URL: https://wordstat.yandex.ru/?pageType=top-queries&view=table&regions={region}&query=x
12
Запрос
Общее число запросов «отель хургада» за 16.11.2026 – 15.12.2026: 112 111
Число запросов

Запросы со словами

35 734 отели в хургаде

811 хургада 1 отели

1 7 морей отель хургада
Показать ещё
© 2004–2026ООО «Яндекс»
'''


def _slug(site):  # noqa: F811
    return str(site), group.load(str(site))['hotels'][0]['slug']


def test_reads_downloads_in_every_shape(tmp_path):
    want = [('отель хургада', 12345), ('отель хургада 5 звезд', 2400)]
    for i, (d, enc) in enumerate(((';', 'utf-8-sig'), (',', 'utf-8'), ('\t', 'utf-16'), (';', 'cp1251'))):
        for swap in (False, True):
            cells = [('Запрос', 'Число запросов'), ('отель хургада', '12\u00a0345'), ('отель хургада 5 звезд', '2400')]
            f = tmp_path / f'{i}{swap}.csv'
            f.write_bytes('\n'.join(d.join(reversed(c) if swap else c) for c in cells).encode(enc))
            assert wordstat.read_file(f) == want, (d, enc, swap)
    from openpyxl import Workbook
    wb = Workbook()
    for r in (['Запрос', 'Число', 'Похожие', 'Число'], ['отель хургада', 12345, 'туры в египет', 900]):
        wb.active.append(r)
    wb.save(tmp_path / 'x.xlsx')
    assert wordstat.read_file(tmp_path / 'x.xlsx') == [('отель хургада', 12345), ('туры в египет', 900)]


def test_reads_the_page_and_checks_the_region(tmp_path):
    f = tmp_path / 'p.txt'
    f.write_text(PAGE.format(region=225), encoding='utf-8')
    assert wordstat.read_file(f) == [('отели в хургаде', 35734), ('хургада 1 отели', 811),
                                     ('7 морей отель хургада', 1)]
    for region in ('210', '', '225,210'):
        f.write_text(PAGE.format(region=region), encoding='utf-8')
        with pytest.raises(ValueError, match='not Russia'):
            wordstat.read_file(f)


def test_net_total_counts_overlap_once():
    rows = [{'keyword': k, 'volume': v} for k, v in (
        ('отель хургада', 1000), ('отели в хургаде', 900), ('отель хургада 5 звезд', 300), ('аквапарк', 50))]
    assert wordstat.net_total(rows, kr.norm) == 1050


def test_newer_result_wins(tmp_path):
    d = wordstat.folder(tmp_path)
    d.mkdir()
    for name, n, age in (('a.csv', 10, 5), ('b.csv', 20, 90)):
        (d / name).write_text(f'отель;{n}\n', encoding='utf-8')
        os.utime(d / name, (time.time() - age * 86400,) * 2)
    rows, files = wordstat.load(tmp_path, kr.norm)
    assert rows['отель']['avg_monthly_searches'] == 10 and [f['file'] for f in files] == ['b.csv', 'a.csv']


def test_plan_rules_and_guide(site):  # noqa: F811
    dom, slug = _slug(site)
    with pytest.raises(ValueError, match='Keyword Planner'):
        wordstat.plan(dom, slug, 'ru-AE', PHRASES)                  # Yandex is for Russia only
    with pytest.raises(ValueError, match='5 to 15'):
        wordstat.plan(dom, slug, 'ru-RU', PHRASES[:2])
    with pytest.raises(ValueError, match='English'):
        wordstat.plan(dom, slug, 'ru-RU', [{'phrase': 'отель'}])
    res = wordstat.plan(dom, slug, 'ru-RU', PHRASES[:4] + [{'phrase': 'отель <b>', 'english': '"x"'}])
    with open(res['guide'], encoding='utf-8') as f:
        page = f.read()
    assert 'отель &lt;b&gt;' in page and page.count('Open in Wordstat</a>') == 5
    assert all('regions=225&query=%D' in p['link'] for p in res['phrases'])


def test_russia_run(site, tmp_path, monkeypatch):  # noqa: F811
    from hotel_seo_tools import keywords, snapshot
    monkeypatch.setattr(snapshot, 'gsc_rows', lambda *a, **k: [])
    for fn in ('ideas', 'volumes'):
        monkeypatch.setattr(keywords, fn, lambda *a, **k: pytest.fail('Keyword Planner called for Russia'))
    dom, slug = _slug(site)
    kr.keyword_sources(dom, slug, 'ru-RU')
    kr.save_keyword_seeds(dom, slug, 'ru-RU', [{'keyword': 'си вью резорт хургада', 'type': 'brand'},
                                               {'keyword': 'отель хургада', 'type': 'generic'}])
    with pytest.raises(kr.Skip, match='wordstat_plan'):
        kr.keyword_expand(dom, slug, 'ru-RU')
    planned = wordstat.plan(dom, slug, 'ru-RU', PHRASES)
    with pytest.raises(kr.Skip, match='no Wordstat results'):
        wordstat.import_results(dom, slug, 'ru-RU')
    with open(planned['phrases'][0]['save_page_as'], 'w', encoding='utf-8') as f:      # read in Chrome
        f.write('URL: https://wordstat.yandex.ru/?regions=225&query=x\n12 000 отель хургада\n'
                '2 400 отель хургада 5 звезд\n')
    for name, text in (('two', 'новый год в хургаде;700\n'), ('three', 'nothing here\n')):
        (tmp_path / name).mkdir()
        (tmp_path / name / 'wordstat.csv').write_text(text, encoding='utf-8')           # downloads, same name
    files = [str(tmp_path / x / 'wordstat.csv') for x in ('two', 'three', 'two')]
    res = wordstat.import_results(dom, slug, 'ru-RU', files)
    assert len(res['files']) == 3 and res['searches'] == 3
    assert sum('problem' in f for f in res['files']) == 1
    assert [p['phrase'] for p in res['phrases_missing']] == ['си вью хургада', 'хургада первая линия']

    res = kr.keyword_expand(dom, slug, 'ru-RU')
    assert res['ideas'] == 3 and res['without_a_number'] >= 1
    rows = kr.keyword_candidates(dom, slug, 'ru-RU')['rows']
    kr.save_keyword_labels(dom, slug, 'ru-RU', [
        {'keyword': r['keyword'], 'keep': True, 'type': 'brand' if 'вью' in r['keyword'] else 'generic',
         'intent': 'book', 'relevance': 3, 'english': 'x'} for r in rows])
    kr.keyword_score(dom, slug, 'ru-RU')
    kdir = group.hotel_dir(dom, slug) / 'keywords' / 'ru-RU'
    why = {r['keyword']: r['why'] for r in kr.load_scored(kdir)}
    assert why['отель хургада'].startswith('About 12,000 Yandex searches a month in Russia contain these words; on Goog')
    assert why['си вью резорт хургада'].startswith('Not in the Yandex results')
    kr.build_keyword_map(dom, slug)
    data = kr.hotel_data(dom, slug)
    assert data['markets'][0]['source'] == 'yandex' and data['markets'][0]['searches'] == 12700
    doc = kr._doc_hotel(data, {'summary': ['a'] * 5}, kr.today())
    pdf.validate(doc)
    assert 'Yandex Wordstat' in str(doc) and 'Keyword Planner' not in str(doc) and '13,000 (Yandex)' in str(doc)
    data['domain'] = dom
    kr._xlsx(tmp_path / 'o.xlsx', [data], kr.today())
    pdf.validate(kr._doc_group([data, data], {'summary': ['a']}, kr.today(), 'G'))


def test_google_and_yandex_are_never_added():
    base = {'action': 'create page', 'lang': 'ru', 'type': 'feature', 'other_language_page': '',
            'keyword': 'отель аквапарк'}
    g, = kr._pages_to_make([{**base, 'volume': '100', 'market': 'ru-KZ'}, {**base, 'volume': '5000',
                                                                          'market': 'ru-RU'}])
    assert (g['searches'], g['searches_yandex']) == (100, 5000)
    assert kr.searches_text(100, 5000) == '100 + 5,000 (Yandex)'
