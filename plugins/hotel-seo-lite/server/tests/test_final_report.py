"""report: the final report from saved results: changes made, open problems with who fixes them, proposals waiting
(and out of date ones), what was not checked."""
import json

from hotel_seo_tools import final_report
from hotel_seo_tools.onpage import apply, changes, engine

from onpage_wp import swp  # noqa: F401 - fixture
from test_onpage_booking import booky, _check, _fs  # noqa: F401 - fixture
from test_onpage_titles import U, site  # noqa: F401 - fixture


def test_report_counts_changes_and_open_problems(booky, swp):
    chk = _check(booky)
    k = _fs(chk, 'book_lang')[0]['id']
    engine.save_drafts(booky, 'booking', [{'finding': k, 'accept': True, 'why': 'Russian page, English booking.'}])
    res = engine.propose(booky, 'booking', render=False)
    changes.approve(booky, res['change_id'], 'all', '"approve all" (user, 6 Dec)')
    apply.apply(booky, res['change_id'], res['change_id'])
    r = final_report.build(booky, render_pdf=False)
    assert r['changes_made'] == 1 and res['change_id'] not in r['waiting']
    assert r['web_team_tasks'] >= 1                                 # the page without a booking button
    assert any('Titles' in g for g in r['not_checked'])
    doc = json.loads(next((booky / 'report').glob('report-*.json')).read_text(encoding='utf-8'))
    text = json.dumps(doc, ensure_ascii=False)
    assert 'lang=ru' in text and '/dining/' in text and 'No booking button on the page' in text
    assert (booky / 'report').glob('SEO Report - *.xlsx')


def test_proposal_for_problems_gone_is_out_of_date(booky, swp):
    k = _fs(_check(booky), 'book_no_button')[0]['id']
    engine.save_drafts(booky, 'booking', [{'finding': k, 'accept': True, 'why': 'No way to book from the page.'}])
    res = engine.propose(booky, 'booking', render=False)
    swp.posts[swp._post(U('/dining/'))[0]]['body'] = '<p>Dinner.</p><div data-mirai-id="55"></div>'
    import shutil
    from hotel_seo_tools.onpage.activities import common
    shutil.rmtree(common.html_cache_dir(booky))                     # read the pages again, as the next day would
    engine.check(booky, 'booking')
    r = final_report.build(booky, render_pdf=False)
    doc = json.loads(next((booky / 'report').glob('report-*.json')).read_text(encoding='utf-8'))
    waiting = next(s for s in doc['sections'] if s['title'] == 'Waiting for your approval')
    row = next(x for x in waiting['blocks'][0]['table']['rows'] if x[1] == res['change_id'])
    assert row[-1].startswith('out of date')
    assert r['pages_with_problems'] >= 1
