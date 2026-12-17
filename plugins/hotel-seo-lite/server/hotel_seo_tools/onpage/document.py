"""On-page documents: the proposal for a change (PDF + XLSX, grouped by translation cluster: every language of a page
side by side) and the status report.
"""
import json
import re
from collections import Counter, defaultdict
from datetime import date

from .. import group, languages, paths, pdf
from .. import keyword_research as kr
from . import activities, changes

FOOTER = 'Prepared by MetaHotels. Nothing changes on the website until you approve this list.'


def _lname(code):
    return languages.NAMES.get(code, code)


def _owner(domain, hotels):
    """The hotel's name when the document is about one hotel, else the group's."""
    reg = group.load(domain) or {}
    names = {h['slug']: h['name'] for h in reg.get('hotels') or []}
    hs = set(hotels)
    if reg.get('type') == 'single' or (len(hs) == 1 and 'group' not in hs):
        return names.get(next(iter(hs), ''), '') or next(iter(names.values()), str(domain))
    return (reg.get('group') or {}).get('name') or languages.host_of(str(domain))


def _lint(texts):
    from .. import copylint
    rep = copylint.report_units([{'kind': 'copy', 'text': t, 'where': w} for w, t in texts if t])
    problems = list(rep['problems']) + [f'{w}: em dash' for w, t in texts if '—' in str(t)]
    if problems:
        raise ValueError('document text failed copylint: ' + '; '.join(problems[:5]))


def _pos(p):
    return kr.pos_text(p, 'not yet') if p not in (None, '') else 'not yet'


def change_doc(domain, c, chk):
    act = activities.get(c['activity'])
    items = c['items']
    owner = _owner(domain, sorted({it['hotel'] for it in items}) or c['scope'].get('hotels') or [])
    hotel_names = {p['hotel']: p.get('hotel_name', p['hotel']) for p in chk['pages']}
    page_by_url = {p['url']: p for p in chk['pages']}
    counts = defaultdict(Counter)
    for it in items:
        k = (hotel_names.get(it['hotel'], it['hotel']), it['lang'])
        counts[k]['kept' if it['kept'] else 'manual' if it['manual'] else 'confirm' if it['confirm'] else 'change'] += 1
    n = Counter()
    for v in counts.values():
        n.update(v)
    multi_hotel = len({h for h, _ in counts}) > 1
    def pl(k, one, many):
        return one if k == 1 else many
    summary = [f"{n['change']} {pl(n['change'], 'change', 'changes')} ready to apply once you approve "
               f"{pl(n['change'], 'it', 'them')}, across {len(counts)} "
               f"{'hotel and language pairs' if multi_hotel else pl(len(counts), 'language', 'languages')}."]
    if n['confirm']:
        summary.append(f"{n['confirm']} {pl(n['confirm'], 'needs', 'need')} a fact confirmed by the hotel first "
                       "(marked [CONFIRM]).")
    if n['manual']:
        summary.append(f"{n['manual']} {pl(n['manual'], 'change has', 'changes have')} to be made in wp-admin through Claude in Chrome: "
                       "the site's connection cannot make them.")
    if n['kept']:
        u = act.unit
        summary.append(f"{n['kept']} {pl(n['kept'], u + ' is', u + 's are')} kept as "
                       f"{pl(n['kept'], 'it is, because it already works', 'they are, because they already work')}.")
    secs = [{'title': 'Summary', 'blocks': [{'ul': summary}, {'table': {
        'columns': (['Hotel'] if multi_hotel else []) + ['Language', 'Changes', 'Need [CONFIRM]', 'Chrome tasks', 'Kept'],
        'rows': [([h] if multi_hotel else []) + [_lname(lg), str(v['change']), str(v['confirm']), str(v['manual']),
                                                 str(v['kept'])] for (h, lg), v in sorted(counts.items())]}}]}]
    warn = list(c.get('warnings') or [])
    if warn:
        secs[0]['blocks'].insert(0, {'warning': ' '.join(warn)})
    # the changes, one block per translation cluster
    by_cl = defaultdict(list)
    for it in items:
        if not it['kept']:
            by_cl[it['cluster']].append(it)
    blocks = []
    default = ((group.load(domain) or {}).get('languages') or {}).get('default', 'en')
    main_path = {p['cluster']: p['url'] for p in chk['pages'] if p['lang'] == default}
    order = sorted(by_cl, key=lambda cl: (min(x['hotel'] for x in by_cl[cl]),
                                          languages.path_of(main_path.get(cl) or by_cl[cl][0]['url'])))
    d = act.doc
    for cl in order:
        its = sorted(by_cl[cl], key=lambda x: (x['lang'], x['field'] != 'title'))
        first = page_by_url.get(its[0]['url'], {})
        head = languages.path_of(main_path.get(cl) or its[0]['url'])
        blocks.append({'h3': f"{head} ({first.get('page_type', 'page').replace('-', ' ')})"
                             + (f" · {hotel_names.get(its[0]['hotel'], '')}" if multi_hotel else '')})
        if d.get('figures'):
            blocks += d['figures'](its, chk)
        cols, rows = d.get('change_table', _change_table)(its)
        blocks.append({'table': {'columns': cols, 'rows': rows}})
    secs.append({'title': 'The changes', 'why': d.get('changes_why', 'Each block is one page, with every language '
                 'side by side. "Ranks now" is Google\'s average position for the search (Search Console).'),
                 'blocks': blocks or [{'p': 'No changes in this proposal.'}]})
    kept = [it for it in items if it['kept']]
    cols, rows = d.get('kept_table', _kept_table)(kept)
    secs.append({'title': 'Kept as they are', 'blocks': [{'table': {'columns': cols, 'rows': rows}}]
                 if kept else [{'p': f'No {act.unit} was kept as it is.'}]})
    manual = [it for it in items if it['manual'] and not it['kept']]
    if manual:
        why, cols, rows = d.get('manual_table', _manual_table)(manual)
        secs.append({'title': 'Chrome tasks', 'why': why, 'blocks': [{'table': {'columns': cols, 'rows': rows}}]})
    miss = chk.get('missing_translations') or []
    if act.unit == 'page' or miss:
        secs.append({'title': 'Missing translations', 'why': 'Pages that exist in some of the hotel\'s languages '
                     'only. A page that does not exist cannot rank in that language.',
                     'blocks': [{'table': {'columns': ['Page', 'Type', 'Missing in'],
                                           'rows': [[f"`{languages.path_of(m['url'])}`", m['page_type'],
                                                     ', '.join(_lname(x) for x in m['missing'])] for m in miss[:80]]}}]
                     if miss else [{'p': 'Every page in this list exists in all of the hotel\'s languages.'}]})
    src = {'keyword-map': 'the keyword research (keyword map)',
           'search-console-only': 'current Search Console searches (keyword research has not run for every market)'}
    caps = chk.get('capabilities') or {}
    method = d['method'](chk, c) if d.get('method') else [f"Checked {len(chk['pages'])} pages on {kr.day_text(chk['generated_on'])}: what Google shows (from the crawl) and what "
              f"the SEO plugin stores ({caps.get('seo_plugin') or 'not read'}).",
              f"Searches to target come from {src.get(c.get('keyword_source'), 'the keyword research')}.",
              'Title width is measured in pixels, as Google shows it (about 580 pixels on a computer screen), with the '
              'real letter widths for Arabic and Cyrillic.',
              'Every change is checked again on the site just before it is written. A value someone changed in the '
              'meantime is left alone.',
              'Changes go live in batches of 10, with the old values saved so any batch can be undone.']
    secs.append({'title': 'How this was done', 'blocks': [{'ul': method}]})
    _lint([(f'summary {i}', t) for i, t in enumerate(summary)] + [(f'method {i}', t) for i, t in enumerate(method)])
    return {'hotel': owner, 'title': 'On-page Proposal', 'date': kr.day_text(c['created'][:10]),
            'subtitle': f"{act.label} · change {c['id']}", 'sections': secs, 'footer': FOOTER}


def _change_table(its):
    rows = []
    for it in its:
        status = ' (Chrome)' if it['manual'] else ' [CONFIRM]' if it['confirm'] and '[CONFIRM' not in it['new'] \
            else ''
        rows.append([_lname(it['lang']), 'Title' if it['field'] == 'title' else 'Description',
                     it['old'] or '(empty)', it['new'] + status, it['keyword'] or '',
                     kr.nice(it['volume']) if it['volume'] else '', _pos(it['position']), it['why']])
    return ['Language', 'Field', 'Now', 'Proposed', 'Search it targets', 'Searches a month', 'Ranks now', 'Why'], rows


def _kept_table(kept):
    return ['Page', 'Language', 'Title now', 'Reason'], \
        [[f"`{languages.path_of(it['url'])}`", _lname(it['lang']), it['old'], it['why']] for it in kept]


def _manual_table(manual):
    return ('The site\'s connection cannot make these changes, so they are made by hand in WordPress (SEO plugin box '
            'on each page).', ['Page', 'Language', 'Field', 'New value', 'Why by hand'],
            [[f"`{languages.path_of(it['url'])}`", _lname(it['lang']), it['field'], it['new'], it['manual_reason']]
             for it in manual])


def _sheet(wb, name, columns, rows, widths=None):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    ws = wb.create_sheet(name)
    ws.append(columns)
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='12355B')
    for r in rows:
        ws.append([('' if v is None else v) for v in r])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, str) and kr.script_of(cell.value) in ('arabic', 'hebrew'):
                cell.alignment = Alignment(horizontal='right', readingOrder=2, wrap_text=True)
    ws.freeze_panes = 'A2'
    if rows:
        ws.auto_filter.ref = f'A1:{get_column_letter(len(columns))}{len(rows) + 1}'
    for i, col in enumerate(columns, 1):
        w = (widths or {}).get(col) or min(70, max([len(str(col))] + [len(str(r[i - 1])) for r in rows[:200]]) + 2)
        ws.column_dimensions[get_column_letter(i)].width = w
    return ws


def change_xlsx(path, c, chk):
    from openpyxl import Workbook
    custom = activities.get(c['activity']).doc.get('xlsx')
    if custom:
        return custom(path, c, chk, _sheet, changes)
    wb = Workbook()
    wb.remove(wb.active)
    res = c.get('results') or {}
    cols = ['Item', 'Hotel', 'Language', 'Page', 'Field', 'Now', 'Proposed', 'Search it targets', 'Searches a month',
            'Ranks now', 'Why', 'Status', 'Length (px)']

    def row(it):
        st = (res.get(it['item_id']) or {}).get('verified') or (res.get(it['item_id']) or {}).get('status') or \
            changes.blocked(it) or c['status']
        return [it['item_id'], it['hotel'], it['lang'], it['url'], it['field'], it['old'], it['new'], it['keyword'],
                it['volume'], it['position'], it['why'], st, (it.get('checks') or {}).get('length_px')]
    _sheet(wb, 'Changes', cols, [row(it) for it in c['items'] if not it['kept'] and not it['manual']],
           {'Now': 50, 'Proposed': 50, 'Why': 50, 'Page': 45})
    _sheet(wb, 'Kept', ['Hotel', 'Language', 'Page', 'Title now', 'Reason'],
           [[it['hotel'], it['lang'], it['url'], it['old'], it['why']] for it in c['items'] if it['kept']])
    _sheet(wb, 'Manual tasks', ['Hotel', 'Language', 'Page', 'Field', 'New value', 'Why by hand'],
           [[it['hotel'], it['lang'], it['url'], it['field'], it['new'], it['manual_reason']]
            for it in c['items'] if it['manual'] and not it['kept']])
    _sheet(wb, 'Missing translations', ['Hotel', 'Page', 'Type', 'Missing in'],
           [[m['hotel'], m['url'], m['page_type'], ', '.join(m['missing'])]
            for m in chk.get('missing_translations') or []])
    _sheet(wb, 'Method', ['Item', 'Detail'], [
        ['Change id', c['id']], ['Created', c['created']], ['Keyword source', c.get('keyword_source', '')],
        ['Title width', 'Pixels at Google\'s desktop size (Arial 20 px), max 580; Arabic and Cyrillic use Arial\'s '
                        'own letter widths.'],
        ['Meta description', '120 to 155 characters, or the same width in other scripts.'],
        ['Apply', 'Only after approval; batches of 10; a value changed on the site since the proposal is skipped.']],
        {'Detail': 100})
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return str(path)


def _name(c, owner, kind='On-page'):
    act = c['activity'].replace('-', ' ').title()
    return re.sub(r'[<>:"/\\|?*]', '-', f"{kind} {act} - {owner} - {c['created'][:10]}")


def render_change(domain, change_id, render_pdf=True):
    c, f = changes.load(domain, change_id)
    chk = json.loads((f.parent / 'check.json').read_text(encoding='utf-8'))
    doc = change_doc(domain, c, chk)
    pdf.validate(doc)
    base = _name(c, doc['hotel'])
    files = []
    if render_pdf:
        files.append(pdf.render(doc, f.parent, name=base + '.pdf')['file'])
    files.append(change_xlsx(f.parent / (base + '.xlsx'), c, chk))
    (f.parent / f'document-{change_id}.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False),
                                                         encoding='utf-8')
    return files


def render_status(domain, data, render_pdf=True):
    reg = group.load(domain)
    owner = reg['group'].get('name') or reg['hotels'][0]['name']
    acts = sorted({a for r in data['rows'] for a in r['last_check']})
    opens = sorted({k for r in data['rows'] for k in r.get('open') or {}})
    rows = []
    for r in sorted(data['rows'], key=lambda r: (r['hotel'], r['lang'])):
        rows.append(([r['hotel_name']] if reg['type'] == 'group' else []) + [_lname(r['lang'])] +
                    [kr.day_text(r['last_check'][a]) if a in r['last_check'] else 'not yet' for a in acts] +
                    [str((r.get('open') or {}).get(k, '')) for k in opens] +
                    [str(r['open_problems']), str(r.get('decided', 0)), str(r['proposed']), str(r['applied']),
                     str(r['verified']),
                     f"{r['coverage']}%" if r['coverage'] is not None else 'no keyword research'])
    cols = (['Hotel'] if reg['type'] == 'group' else []) + ['Language'] + [f'Checked: {a}' for a in acts] + \
        opens + ['Pages with problems (all checks)', 'Decided: leave', 'Proposed', 'Applied', 'Live (verified)',
                 'Main searches in titles']
    doc = {'hotel': owner, 'title': 'On-page Report', 'date': kr.day_text(data['generated_on']),
           'sections': [{'title': 'Where each hotel and language stands', 'why':
                         'Open problems leave out what was fixed and seen live, and what was left on purpose '
                         '("Decided: leave"). Applied counts every change written, including the ones seen live. '
                         '"Main searches in titles" is the share of high-priority searches whose target page has the '
                         'search in its title.', 'blocks': [{'table': {'columns': cols, 'rows': rows}}]}],
           'footer': 'Prepared by MetaHotels.'}
    pdf.validate(doc)
    out = paths.resolve(domain) / 'onpage' / 'status'
    base = re.sub(r'[<>:"/\\|?*]', '-', f"On-page Status - {owner} - {data['generated_on']}")
    files = []
    if render_pdf:
        files.append(pdf.render(doc, out, name=base + '.pdf')['file'])
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, 'Status', cols, rows)
    out.mkdir(parents=True, exist_ok=True)
    wb.save(out / (base + '.xlsx'))
    files.append(str(out / (base + '.xlsx')))
    return files
