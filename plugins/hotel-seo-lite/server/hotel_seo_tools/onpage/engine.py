"""The on-page engine: check -> worklist -> drafts -> propose for any activity (onpage/activities/), plus status.

Folders: <domain>/onpage/<activity>/<date>/ holds check.json, worklist.json, drafts.json, change-<id>.json, the
documents and batches/. The newest dated folder with a check.json is the current run of an activity.
Nothing here writes to the website.
"""
import json
from collections import Counter, defaultdict
from datetime import date

from .. import facts, group, paths
from .. import keyword_research as kr
from . import activities, capabilities, changes, context


class Ctx:
    """What an activity's check / validate / to_items gets."""

    def __init__(self, domain, caps=None, pages=None, warnings=None):
        self.domain = domain
        self.reg = group.load(domain)
        self.caps = caps
        self.pages = pages or []
        self.warnings = warnings or []
        self.shown = {p['url']: {'title': p.get('shown_title') or p.get('seo_title') or '',
                                 'description': p.get('shown_description') or ''} for p in self.pages}
        self.corpus = context.site_corpus(domain)
        self._maps = {}

    def confirmed(self, page):
        return facts.norm(' \n '.join(page.get('facts') or []))

    def map_rows(self, slug):
        if slug not in self._maps:
            hdir = paths.resolve(self.domain) if slug == 'group' else group.hotel_dir(self.domain, slug, self.reg)
            self._maps[slug] = context._map_rows(hdir)
        return self._maps[slug]


def _json(path, data=None):
    if data is None:
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
    return str(path)


def current_run(domain, activity):
    base = paths.resolve(domain) / 'onpage' / activity
    runs = sorted((p for p in base.glob('*') if (p / 'check.json').exists()), key=lambda p: p.name) \
        if base.exists() else []
    if not runs:
        raise FileNotFoundError(f'no {activity} check yet: run onpage_check("{domain}", "{activity}") first')
    return runs[-1]


def _caps(domain, act, refresh=False):
    try:
        return capabilities.detect(domain, refresh)
    except Exception as e:  # noqa: BLE001 - no MCP: everything becomes a manual task
        return {'site': capabilities.site_of(domain), 'connected': False, 'reason': str(e)[:200],
                'operations': {op: {'status': 'unsupported', 'reason': f'could not read the site\'s MCP: {str(e)[:120]}'}
                               for op in capabilities.OPERATIONS}}


def check(domain, activity, hotel=None, lang=None, pages=None, live=True):
    act = activities.get(activity)
    caps = _caps(domain, act) if live else None
    plist, warns = context.pages(domain, hotel, lang, pages, caps, live)
    if not act.needs_keywords:          # keyword warnings mean nothing to an activity that uses no keywords
        warns = [w for w in warns if not w.startswith('Keyword research not run') and 'has no market' not in w]
    if not plist:
        raise ValueError('no pages in this scope (check --hotel / --lang / --pages against site.json)')
    ctx = Ctx(domain, caps, plist, warns)
    res = act.check(ctx)
    reg = ctx.reg
    hotel_langs = {h['slug']: set(h['paths']) for h in reg['hotels']}
    clusters = defaultdict(set)
    for p in res['pages']:
        clusters[p['cluster']].add((p['hotel'], p['lang']))
        for m in p.get('cluster_members') or []:
            clusters[p['cluster']].add((p['hotel'], m['lang']))
    missing = []
    for cl, hl in clusters.items():
        hs = {h for h, _ in hl}
        for h in hs:
            have = {l for hh, l in hl if hh == h}
            lacking = sorted(hotel_langs.get(h, set()) - have)
            page = next(p for p in res['pages'] if p['cluster'] == cl)
            if lacking and not (lang and lang not in lacking):
                missing.append({'hotel': h, 'cluster': cl, 'url': page['url'], 'page_type': page['page_type'],
                                'missing': lacking})
    missing += [m for m in res.get('missing_translations') or [] if m not in missing]   # e.g. untranslated pages
    warns = list(warns) + [w for w in res.get('warnings') or [] if w not in warns]       # the activity's own
    run = changes.run_dir(domain, activity)
    unsupported = {op: (caps or {}).get('operations', {}).get(op, {}).get('reason', 'not checked')
                   for op in act.operations if not caps or not capabilities.supported(caps, op)}
    data = {'activity': activity, 'generated_on': date.today().isoformat(), 'domain': str(domain),
            'scope': {'hotels': [hotel] if hotel else sorted({p['hotel'] for p in res['pages']}),
                      'langs': [lang] if lang else sorted({p['lang'] for p in res['pages']}), 'pages': pages or ''},
            'keyword_source': 'keyword-map' if all(p['keyword_source'] == 'keyword-map' for p in res['pages'])
            else 'search-console-only' if any(p['keyword_source'] == 'search-console-only' for p in res['pages'])
            else 'keyword-map',
            'warnings': warns, 'unsupported': unsupported,
            'capabilities': capabilities.summary(caps) if caps else None,
            'pages': res['pages'], 'missing_translations': missing}
    f = _json(run / 'check.json', data)
    counts = defaultdict(lambda: {'pages': 0, 'with_problems': 0, 'kept': 0})
    code_pages, code_items = defaultdict(set), defaultdict(set)
    for p in res['pages']:
        k = f"{p['hotel']} / {p['lang']}"
        counts[k]['pages'] += 1
        counts[k]['with_problems'] += bool(p['problems']) and not p['kept']
        counts[k]['kept'] += bool(p['kept'])
        for x in p['problems']:
            code_pages[x['code']].add(p['url'])
            if x.get('image'):          # alt-text: one finding per image, so count images and pages apart
                code_items[x['code']].add((p['lang'], x['image']))
    top = []
    for c in sorted(code_pages, key=lambda c: (-len(code_pages[c]), c))[:10]:
        row = {'problem': act.plain.get(c, c), 'pages': len(code_pages[c])}
        if code_items.get(c):
            row['images'] = len(code_items[c])
        top.append(row)
    return {'file': f, 'pages': len(res['pages']), 'per_hotel_language': dict(counts),
            'top_problems': top,
            'missing_translations': len(missing), 'warnings': warns, 'unsupported': unsupported,
            'next': f'onpage_worklist("{domain}", "{activity}") and write drafts' if any(
                p['problems'] and not p['kept'] for p in res['pages']) else 'nothing to fix'}


def worklist(domain, activity, offset=0, limit=40):
    act = activities.get(activity)
    run = current_run(domain, activity)
    chk = _json(run / 'check.json')
    wl = act.worklist(chk)
    _json(run / 'worklist.json', {'generated_on': date.today().isoformat(), 'entries': wl})
    drafted = {act.key(d) for d in (_json(run / 'drafts.json') or {}).get('drafts', [])}
    page = wl[offset:offset + limit]
    for e in page:
        for lg in e['languages']:
            lg['drafted'] = lg.get('key', lg['url']) in drafted
    return {'activity': activity, 'total_clusters': len(wl), 'offset': offset,
            'next_offset': offset + limit if offset + limit < len(wl) else None, 'rules': act.rules,
            'warnings': chk['warnings'], 'entries': page}


def save_drafts(domain, activity, drafts):
    """Validate drafts with the activity's rules; valid ones are stored in drafts.json (a later draft for the same
    page replaces the earlier one). Returns errors per page so Claude can fix and resend."""
    act = activities.get(activity)
    run = current_run(domain, activity)
    chk = _json(run / 'check.json')
    stored = {act.key(d): d for d in (_json(run / 'drafts.json') or {}).get('drafts', [])}
    incoming = [dict(d) for d in drafts or []]
    allp = list({**stored, **{act.key(d): d for d in incoming}}.values())
    ctx = Ctx(domain, capabilities.detect(domain) if capabilities.cache_file(domain).exists() else None)
    res = act.validate(allp, chk, ctx)
    ok, bad = [], []
    for d in incoming:
        k = act.key(d)
        r = res.get(k or '?', {'errors': ['missing ' + ('url' if act.unit == 'page' else 'key fields')],
                               'warnings': []})
        if r['errors']:
            bad.append({'url': d.get('url'), 'key': k, 'errors': r['errors'], 'warnings': r['warnings']})
        else:
            d['_warnings'] = r['warnings']
            stored[k] = d
            ok.append({'url': d.get('url'), 'key': k, 'warnings': r['warnings']})
    _json(run / 'drafts.json', {'activity': activity, 'saved_on': date.today().isoformat(),
                                'drafts': list(stored.values())})
    todo = {lg.get('key', lg['url']) for e in act.worklist(chk) for lg in e['languages'] if lg['needs']}
    return {'saved': len(ok), 'rejected': bad, 'accepted': ok, 'drafted_total': len(stored),
            'still_to_draft': len(todo - set(stored)),
            'next': 'fix the rejected drafts and send them again' if bad else
            ('more drafts: onpage_worklist(offset=...)' if todo - set(stored) else f'onpage_propose("{domain}", '
                                                                                    f'"{activity}")')}


def propose(domain, activity, render=True):
    act = activities.get(activity)
    run = current_run(domain, activity)
    chk = _json(run / 'check.json')
    drafts = (_json(run / 'drafts.json') or {}).get('drafts', [])
    ctx = Ctx(domain, _caps(domain, act))
    res = act.validate(drafts, chk, ctx)
    invalid = [act.key(d) for d in drafts if res.get(act.key(d), {}).get('errors')]
    if invalid:
        return {'proposed': False, 'reason': 'some saved drafts no longer pass the checks (the map or another draft '
                'changed): send them again', 'pages': invalid[:20]}
    items = act.to_items(drafts, chk, ctx)
    c = changes.make(domain, activity, chk['scope'], items, chk['keyword_source'], run,
                     {'warnings': chk['warnings'], 'label': act.label})
    files = []
    if render:
        from . import document
        files = document.render_change(domain, c['id'])
    n = Counter('kept' if it['kept'] else 'manual' if it['manual'] else 'confirm' if it['confirm'] else 'change'
                for it in c['items'])
    review = changes.review_required(domain) & {it['lang'] for it in c['items']}
    return {'proposed': True, 'change_id': c['id'], 'changes': n.get('change', 0), 'needs_confirm': n.get('confirm', 0),
            'manual_tasks': n.get('manual', 0), 'kept': n.get('kept', 0), 'files': files,
            'review_required_languages': sorted(review),
            'next': 'Show the document. Approval must come from the user in a later message; then onpage_approve '
                    'with their words. ' + (f'Languages {", ".join(sorted(review))} must be named in the approval.'
                                            if review else '')}


def _settled(act_dir):
    """What is settled since a check, per run folder name: {'run': {'fixed': set, 'decided': set}} of keys: finding
    ids, ('img', lang, image) for alt-text, ('field', url, field) for titles. Fixed = a change verified live; decided =
    a skip / keep in the drafts or a kept item in a change."""
    out = {}
    for r in sorted(act_dir.glob('*')):
        if not r.is_dir():
            continue
        s = out.setdefault(r.name, {'fixed': set(), 'decided': set()})

        def keys(d, checks=None):
            ch = checks or {}
            ks = set()
            for v in (d.get('finding'), ch.get('finding')):
                if v:
                    ks.add(v)
            img, lg = d.get('image') or ch.get('image'), d.get('lang')
            if img and lg:
                ks.add(('img', lg, img))
            if d.get('url') and d.get('field'):
                ks.add(('field', d['url'], d['field']))
            return ks
        dr = r / 'drafts.json'
        if dr.exists():
            try:
                data = json.loads(dr.read_text(encoding='utf-8'))
            except ValueError:
                data = {}
            for d in data.get('drafts') or [] if isinstance(data, dict) else data or []:
                if isinstance(d, dict) and (d.get('skip') or d.get('keep') or d.get('kept') or d.get('decorative')):
                    s['decided'] |= keys(d)
        for cf in r.glob('change-*.json'):
            try:
                c = json.loads(cf.read_text(encoding='utf-8'))
            except ValueError:
                continue
            res = c.get('results') or {}
            for it in c.get('items') or []:
                ks = keys(it, it.get('checks'))
                if it.get('kept'):
                    s['decided'] |= ks
                elif (res.get(it['item_id']) or {}).get('verified') == 'live':
                    s['fixed'] |= ks
    return out


def _open_part(page, settled, day):
    """The page with the problems fixed (verified live) or decided (skip / keep) since its check taken out, and how
    many were decided."""
    fixed, decided = set(), set()
    for run, s in settled.items():
        if run >= day:
            fixed |= s['fixed']
            decided |= s['decided']
    gone = fixed | decided
    if not gone:
        return page, 0
    lg, url = page.get('lang'), page.get('url')

    def out(x):
        return bool({x.get('id'), x.get('finding'), ('img', lg, x.get('image')), ('field', url, x.get('field'))}
                    & gone)
    n_dec = 0
    finds = []
    for f in page.get('findings') or []:
        if out(f):
            n_dec += f.get('id') in decided
            continue
        finds.append(f)
    left_codes = Counter(f['code'] for f in finds)
    probs = []
    for x in page.get('problems') or []:
        if page.get('findings') is not None and 'image' not in x and 'field' not in x:
            if left_codes[x['code']] > 0:      # one problem line per remaining finding of that code
                left_codes[x['code']] -= 1
                probs.append(x)
            continue
        if out(x):
            n_dec += bool({('img', lg, x.get('image')), ('field', url, x.get('field'))} & decided)
            continue
        probs.append(x)
    return {**page, 'findings': finds, 'problems': probs}, n_dec


def status(domain, render=True):
    """Per hotel x language: last check per activity, open problems, changes proposed / applied / verified, keyword
    coverage (share of high-priority keywords whose target page has the keyword in its title)."""
    reg = group.load(domain)
    if not reg:
        raise FileNotFoundError('no site.json: run /hotel-seo-lite initiate-seo first')
    base = paths.resolve(domain) / 'onpage'
    rows = {}
    for h in reg['hotels']:
        for lg in h['paths']:
            rows[(h['slug'], lg)] = {'hotel': h['slug'], 'hotel_name': h['name'], 'lang': lg, 'last_check': {},
                                     'open_problems': 0, 'open': {}, 'decided': 0, 'proposed': 0, 'applied': 0, 'verified': 0,
                                     'coverage': None, 'high_keywords': 0}
    titles_now = {}
    for act_dir in sorted(base.glob('*')) if base.exists() else []:
        if not act_dir.is_dir():
            continue
        runs = sorted(p for p in act_dir.glob('*') if (p / 'check.json').exists())
        settled = _settled(act_dir)
        latest = {}
        for r in runs:
            chk = _json(r / 'check.json')
            for p in chk['pages']:
                latest[(p['hotel'], p['lang'], p['url'])] = (r.name, p)
        try:
            act = activities.get(act_dir.name)
        except ValueError:
            continue
        per_row = defaultdict(list)
        for (slug, lg, url), (day, p) in latest.items():
            row = rows.get((slug, lg))
            if not row:
                continue
            row['last_check'][act_dir.name] = max(row['last_check'].get(act_dir.name, ''), day)
            p, n_decided = _open_part(p, settled, day)
            row['decided'] += n_decided
            row['open_problems'] += bool(p['problems']) and not p['kept']
            per_row[(slug, lg)].append(p)
            if act_dir.name == 'titles':
                titles_now[url] = p['current']['title']
        for k, ps in per_row.items():
            rows[k]['open'][act.status_label] = act.status_count(ps)
        for r in sorted(act_dir.glob('*')):
            for cf in r.glob('change-*.json'):
                c = _json(cf)
                res = c.get('results') or {}
                for it in c['items']:
                    row = rows.get((it['hotel'], it['lang']))
                    if not row or it.get('kept'):
                        continue
                    st = res.get(it['item_id']) or {}
                    if st.get('status') == 'written':
                        row['applied'] += 1             # verified items were applied too
                    if st.get('verified') == 'live':
                        row['verified'] += 1
                    elif st.get('status') == 'written':
                        pass
                    elif c['status'] in ('proposed', 'approved'):
                        row['proposed'] += 1
                    if st.get('status') == 'written' and it['field'] == 'title':
                        titles_now[it['url']] = it['new']
    from .activities.titles import has_keyword      # coverage is about titles, whatever activity ran
    for h in reg['hotels']:
        hdir = group.hotel_dir(domain, h['slug'], reg)
        for m in context._map_rows(hdir):
            row = rows.get((h['slug'], m['lang']))
            if not row or m['priority'] != 'high' or not m['target_page']:
                continue
            row['high_keywords'] += 1
            row.setdefault('_hits', 0)
            row['_hits'] += bool(has_keyword(titles_now.get(m['target_page'], ''), m['keyword']))
    table = []
    for row in rows.values():
        hits = row.pop('_hits', 0)
        row['coverage'] = round(100 * hits / row['high_keywords']) if row['high_keywords'] else None
        table.append(row)
    out = {'domain': str(domain), 'generated_on': date.today().isoformat(), 'rows': table}
    files = []
    if render:
        from . import document
        files = document.render_status(domain, out)
    out['files'] = files
    return out
