"""/hotel-seo-lite report <domain>: the final report for the hotel, from the files the other commands saved.

Reads only what is in the work folder (no Google, Serper or WordPress calls):
- the latest on-page check of every activity (onpage/<activity>/<day>/check.json) and every change file;
- each hotel's keyword map (keyword-map.csv);
- each hotel's latest Business Profile scorecard (gbp/optimize/<day>/check.json) and review insights
  (gbp/reviews/<day>/insights-data.json).

Writes "SEO Report - <owner> - <date>.pdf" and .xlsx in <domain>/report/: at a glance per hotel and language, then per
hotel: what changed on the site, problems still open (what to do, who does it), keywords, Business Profile, reviews;
then proposals waiting for approval, what was not checked, and how the report was made.
"""
import csv
import json
import re
from collections import defaultdict
from datetime import date

from . import group, languages, paths, pdf
from . import keyword_research as kr

MAX_EXAMPLES = 3
# findings whose "manual" is a marker for the proposal step, not words for the reader
TASKS = {'h_missing_h1': 'In the page builder, give the page one main heading (H1), usually the page name',
         'h_multiple_h1': 'In the page builder, keep one main heading (H1) and make the others H2'}
STATUS_WORDS = {'ok': 'good', 'improve': 'can be better', 'problem': 'needs fixing', 'not checked': 'not checked'}


def _json(f):
    return json.loads(f.read_text(encoding='utf-8'))


def _lname(code):
    return languages.NAMES.get(code, code)


def _path(url):
    return languages.path_of(url) or '/'


def _latest(folder, name):
    """The newest <folder>/<day>/<name>, or None."""
    fs = sorted(folder.glob(f'*/{name}'), key=lambda f: f.parent.name) if folder.exists() else []
    return fs[-1] if fs else None


def _onpage(base):
    """Per activity: the latest finding of every page (newest check wins), the check dates, warnings, and the
    change files (newest last)."""
    from .onpage import activities
    out = {}
    for act_dir in sorted(base.glob('*')) if base.exists() else []:
        try:
            act = activities.get(act_dir.name)
        except ValueError:
            continue
        runs = sorted(r for r in act_dir.glob('*') if (r / 'check.json').exists())
        if not runs:
            continue
        pages, warnings = {}, []
        for r in runs:
            chk = _json(r / 'check.json')
            for p in chk['pages']:
                pages[(p['hotel'], p['lang'], p['url'])] = p
            warnings = chk.get('warnings') or []
        changes = sorted((c for r in act_dir.glob('*') for c in [*r.glob('change-*.json')]),
                         key=lambda f: (_json(f).get('created') or '', f.name))
        out[act_dir.name] = {'label': act.label, 'plain': act.plain, 'last': runs[-1].name, 'pages': pages,
                             'warnings': warnings, 'changes': [_json(c) for c in changes]}
    return out


def _done(changes):
    """Items written to the site (and whether the public page showed them), and the findings they fixed."""
    done, fixed = [], set()
    for c in changes:
        res = c.get('results') or {}
        for it in c['items']:
            st = res.get(it['item_id']) or {}
            if st.get('status') != 'written' or it.get('kept'):
                continue
            done.append({**it, 'change_id': c['id'], 'live': st.get('verified') == 'live',
                         'on': (st.get('written_at') or st.get('at') or c.get('created') or '')[:10]})
            fid = (it.get('checks') or {}).get('finding')
            if fid:
                fixed.add(fid)
    return done, fixed


def _waiting(changes):
    """The newest proposal not yet applied (older ones were replaced by it)."""
    open_ = [c for c in changes if c.get('status') in ('proposed', 'approved')]
    return open_[-1] if open_ else None


def _cap(t):
    t = str(t or '')
    return t[:1].upper() + t[1:]


def _task(f):
    m = f.get('manual') or ''
    return TASKS.get(f['code'], m) if len(m) < 20 else m


def _keywords(hdir):
    f = hdir / 'keyword-map.csv'
    if not f.exists():
        return None
    with open(f, encoding='utf-8-sig', newline='') as fh:
        rows = [r for r in csv.DictReader(fh) if not r.get('market', '').startswith('#')]
    return rows


def _num(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def build(domain, hotel=None, render_pdf=True):
    reg = group.load(domain)
    if not reg:
        raise FileNotFoundError('no site.json: run /hotel-seo-lite initiate-seo first')
    root = paths.resolve(domain)
    hotels = [h for h in reg['hotels'] if not hotel or h['slug'] == hotel]
    if not hotels:
        raise LookupError(f'no hotel {hotel!r} in site.json; hotels: {", ".join(h["slug"] for h in reg["hotels"])}')
    is_group = reg.get('type') == 'group'
    owner = (hotels[0]['name'] if (hotel or not is_group) else reg['group'].get('name') or hotels[0]['name'])
    today = date.today().isoformat()
    onpage = _onpage(root / 'onpage')

    # every on-page activity: open findings (not fixed by a written change), done items, waiting proposals
    done_all, open_all, waiting, not_run = [], [], [], []
    from .onpage import activities
    for name in activities.names():
        a = onpage.get(name)
        if not a:
            not_run.append(activities.get(name).label)
            continue
        done, fixed = _done(a['changes'])
        done_all += [dict(d, area=a['label']) for d in done]
        for (slug, lg, url), p in a['pages'].items():
            if p.get('kept'):
                continue
            for f in p.get('findings') or []:
                if f['id'] not in fixed:
                    open_all.append(dict(f, area=a['label'], hotel=slug, lang=lg, url=url,
                                         problem=f.get('problem') or a['plain'].get(f['code'], f['code'])))
        open_ids = {f['id'] for p in a['pages'].values() if not p.get('kept') for f in p.get('findings') or []}
        w = _waiting(a['changes'])
        if w:
            items = [i for i in w['items'] if not i.get('kept')]
            ids = {(i.get('checks') or {}).get('finding') for i in items} - {None}
            waiting.append({'area': a['label'], 'id': w['id'], 'status': w['status'], 'created': w.get('created', ''),
                            'changes': sum(not i.get('manual') for i in items),
                            'tasks': sum(bool(i.get('manual')) for i in items),
                            'confirm': sum(bool(i.get('confirm')) or '[CONFIRM' in str(i.get('new')) for i in items),
                            'hotels': {i['hotel'] for i in items}, 'stale': bool(ids) and not ids & open_ids})
    if not hotel and is_group and any(x['hotel'] not in {h['slug'] for h in hotels} for x in open_all + done_all):
        hotels = hotels + [{'slug': 'group', 'name': 'The whole site', 'paths': {}}]
    slugs = {h['slug'] for h in hotels}
    done_all = [d for d in done_all if d['hotel'] in slugs]
    open_all = [f for f in open_all if f['hotel'] in slugs]
    waiting = [w for w in waiting if not w['hotels'] or w['hotels'] & slugs]

    sections, sheets, warnings_top = [], {}, []
    # at a glance
    glance = []
    for h in hotels:
        for lg in h['paths']:
            op = [f for f in open_all if f['hotel'] == h['slug'] and f['lang'] == lg]
            dn = [d for d in done_all if d['hotel'] == h['slug'] and d['lang'] == lg]
            glance.append(([h['name']] if is_group else []) + [_lname(lg), str(len({f['url'] for f in op})),
                          str(sum(bool(f.get('manual')) for f in op)), str(len(dn)), str(sum(d['live'] for d in dn))])
    gcols = (['Hotel'] if is_group else []) + ['Language', 'Pages with open problems', 'Tasks for the web team',
                                               'Changes made', 'Seen live']
    sections.append({'title': 'At a glance', 'why': 'Open problems come from the latest check of each area; a '
                     'change counts as made when it was written to the site, and as seen live when the public page '
                     'showed it.', 'blocks': [{'table': {'columns': gcols, 'rows': glance}}]})
    sheets['At a glance'] = (gcols, glance)

    xl_open, xl_done, xl_kw, xl_gbp = [], [], [], []
    for h in hotels:
        slug = h['slug']
        hdir = group.hotel_dir(domain, slug, reg) if slug != 'group' else None
        blocks = []
        # what changed
        dn = sorted((d for d in done_all if d['hotel'] == slug), key=lambda d: (d['area'], d['url'], d['lang']))
        blocks.append({'h3': 'What changed on the site'})
        if dn:
            blocks.append({'table': {'columns': ['Area', 'Page', 'Language', 'Before', 'After', 'Seen live'],
                                     'rows': [[d['area'], _path(d['url']), _lname(d['lang']), str(d['old'])[:160],
                                               str(d['new'])[:160], 'yes' if d['live'] else 'not yet']
                                              for d in dn[:60]]}})
            if len(dn) > 60:
                blocks.append({'note': f'{len(dn) - 60} more in the spreadsheet.'})
        else:
            blocks.append({'p': 'Nothing has been written to the site yet.'})
        xl_done += [[h['name'], d['area'], d['url'], _lname(d['lang']), d['field'], str(d['old']), str(d['new']),
                     'yes' if d['live'] else 'not yet', d['change_id']] for d in dn]
        # open problems, grouped by area and problem
        op = [f for f in open_all if f['hotel'] == slug]
        groups = defaultdict(list)
        for f in op:
            groups[(f['area'], f['problem'])].append(f)
        blocks.append({'h3': 'Problems still open'})
        if groups:
            rows = []
            for (area, prob), fs in sorted(groups.items(), key=lambda kv: (kv[0][0], -len(kv[1]))):
                urls = sorted({f['url'] for f in fs})
                todo = next((_task(f) for f in fs if f.get('manual')), '')
                who = 'web team' if todo else 'written through the site connection after your approval'
                ex = ', '.join(_path(u) for u in urls[:MAX_EXAMPLES]) + (f' and {len(urls) - MAX_EXAMPLES} more'
                                                                        if len(urls) > MAX_EXAMPLES else '')
                rows.append([area, prob, str(len(urls)), ', '.join(sorted({_lname(f['lang']) for f in fs})), ex,
                             _cap(todo or 'new text') + f' ({who}).'])
            blocks.append({'table': {'columns': ['Area', 'Problem', 'Pages', 'Languages', 'For example', 'What to do'],
                                     'rows': rows}})
        else:
            blocks.append({'p': 'No open problems in the areas checked.'})
        xl_open += [[h['name'], f['area'], f['problem'], f['url'], _lname(f['lang']), f.get('detail', ''),
                     _task(f) or (str(f.get('suggested')) if f.get('suggested') else ''),
                     'web team' if f.get('manual') else 'site connection'] for f in op]
        if not hdir:
            sections.append({'title': h['name'], 'why': 'Pages that belong to no single hotel, such as the group home '
                             'page in each language.', 'blocks': blocks})
            continue
        # keywords
        kw = _keywords(hdir)
        blocks.append({'h3': 'Keywords'})
        if kw:
            per = defaultdict(list)
            for r in kw:
                per[r['market']].append(r)
            rows = []
            for m, rs in sorted(per.items()):
                high = [r for r in rs if r.get('priority') == 'high']
                ranked = [r for r in rs if _num(r.get('current_position')) and _num(r['current_position']) <= 10]
                top = sorted(rs, key=lambda r: -_num(r.get('volume')))[:3]
                rows.append([m, str(len(rs)), str(len(high)), str(len(ranked)),
                             '; '.join(f"{r['keyword']} ({_num(r.get('volume'))}/month)" for r in top)])
            blocks.append({'table': {'columns': ['Market', 'Keywords', 'High priority', 'On Google page 1 now',
                                                 'Most searched'], 'rows': rows}})
            xl_kw += [[h['name'], r['market'], r['keyword'], r.get('english', ''), r.get('priority', ''),
                       _num(r.get('volume')), r.get('current_position', ''), r.get('target_page', '')] for r in kw]
        else:
            blocks.append({'p': 'No keyword research yet (run `/hotel-seo-lite keywords`).'})
        # Business Profile
        blocks.append({'h3': 'Google Business Profile'})
        g = _latest(hdir / 'gbp' / 'optimize', 'check.json')
        if g:
            gc = _json(g)
            rows = [[r['label'], STATUS_WORDS.get(r['status'], r['status']), _cap(r['reason'])]
                    for r in gc['scorecard']]
            blocks.append({'p': f"Checked {kr.day_text(gc.get('checked_on') or g.parent.name)}."})
            blocks.append({'table': {'columns': ['Area', 'Result', 'Why'], 'rows': rows}})
            xl_gbp += [[h['name'], r[0], r[1], r[2]] for r in rows]
        else:
            blocks.append({'p': 'Not checked (run `/hotel-seo-lite gbp optimize` once the profile is linked).'})
        # reviews
        rv = _latest(hdir / 'gbp' / 'reviews', 'insights-data.json')
        if rv:
            d = _json(rv)
            topics = d.get('topics') or []
            names = [t.get('label') or t.get('topic') or str(t) for t in topics[:5]] if isinstance(topics, list) \
                else list(topics)[:5]
            blocks.append({'h3': 'Google reviews'})
            blocks.append({'ul': [f"{d.get('reviews', 0)} reviews from {kr.day_text(d['from'])} to "
                                  f"{kr.day_text(d['to'])}, average {d.get('rating')} stars.",
                                  f"{d.get('reply_rate_pct')}% answered, usually within {d.get('median_reply_days')} "
                                  'days.'] + ([f"Most talked about: {', '.join(map(str, names))}."] if names else [])})
        sections.append({'title': h['name'] if is_group or len(hotels) > 1 else 'The hotel', 'blocks': blocks})

    # waiting for approval
    if waiting:
        rows = [[w['area'], w['id'], kr.day_text(w['created']) if w['created'] else '', str(w['changes']),
                 str(w['tasks']), str(w['confirm']),
                 'out of date: the latest check no longer finds these problems; do not approve' if w['stale']
                 else 'approved, not applied yet' if w['status'] == 'approved' else 'waiting for your approval']
                for w in waiting]
        cols = ['Area', 'Proposal', 'Made', 'Changes', 'Web team tasks', 'Facts to confirm', 'Status']
        sections.append({'title': 'Waiting for your approval', 'why': 'Nothing in these proposals is on the site '
                         'yet. Each one has its own PDF and spreadsheet; approve all or part of it in a message.',
                         'blocks': [{'table': {'columns': cols, 'rows': rows}}]})
        sheets['Waiting'] = (cols, rows)
    # not checked
    gaps = [f'{a}: not checked yet.' for a in not_run]
    gaps += sorted({re.sub(r'\s*\([^()]*\)$', '', w) for a in onpage.values() for w in a['warnings']
                    if not hotel or any(h['name'] in w for h in hotels) or not any(x['name'] in w for x in reg['hotels'])})
    if gaps:
        sections.append({'title': 'Not checked', 'blocks': [{'ul': gaps}]})
    # how it was made
    how = [f"{a['label']}: checked {kr.day_text(a['last'])}." for _, a in sorted(onpage.items())]
    sections.append({'title': 'How this report was made', 'why': 'From the results the other commands saved; '
                     'nothing was read again for it. Run a check again for today\'s picture.',
                     'blocks': [{'ul': how or ['No on-page checks yet.']}]})

    doc = {'hotel': owner, 'title': 'SEO Report', 'date': kr.day_text(today), 'sections': sections,
           'warnings_top': warnings_top, 'footer': 'Prepared by MetaHotels.'}
    pdf.validate(doc)
    out = root / 'report'
    out.mkdir(parents=True, exist_ok=True)
    base = re.sub(r'[<>:"/\\|?*]', '-', f'SEO Report - {owner} - {today}')
    files = []
    if render_pdf:
        files.append(pdf.render(doc, out, name=base + '.pdf')['file'])
    from openpyxl import Workbook
    from .onpage.document import _sheet
    wb = Workbook()
    wb.remove(wb.active)
    for name, (cols, rows) in sheets.items():
        _sheet(wb, name, cols, rows)
    _sheet(wb, 'Open problems', ['Hotel', 'Area', 'Problem', 'Page', 'Language', 'Detail', 'What to do', 'Who'],
           xl_open)
    _sheet(wb, 'Changes made', ['Hotel', 'Area', 'Page', 'Language', 'Field', 'Before', 'After', 'Seen live',
                                'Proposal'], xl_done)
    _sheet(wb, 'Keywords', ['Hotel', 'Market', 'Keyword', 'English', 'Priority', 'Searches/month', 'Position now',
                            'Target page'], xl_kw)
    _sheet(wb, 'Business Profile', ['Hotel', 'Area', 'Result', 'Why'], xl_gbp)
    wb.save(out / (base + '.xlsx'))
    files.append(str(out / (base + '.xlsx')))
    (out / f'report-{today}.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding='utf-8')
    return {'files': files, 'open_problems': len(open_all), 'pages_with_problems': len({f['url'] for f in open_all}),
            'web_team_tasks': sum(bool(f.get('manual')) for f in open_all), 'changes_made': len(done_all),
            'seen_live': sum(d['live'] for d in done_all), 'waiting': [w['id'] for w in waiting],
            'not_checked': gaps}
