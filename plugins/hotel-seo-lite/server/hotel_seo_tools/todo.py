"""The site's checklist: <domain>/todo.json, what is still to be done, grouped by activity.

Built from the saved results (on-page checks, drafts, change files, verify results) after every on-page step, and
read by the hotel-seo-lite side panel and by Claude (todo_list). Each task has a stable id, so a tick survives the
next rebuild:

- run      an activity never checked, or open problems with no drafts yet ("draft fixes for 6 open problems");
- approve  a proposal waiting for the user's approval;
- apply    an approved change not written yet;
- verify   a change written but not yet seen on the public site;
- chrome   a task the site's MCP cannot do: Claude does it in wp-admin with Claude in Chrome, then ticks it;
- hotel    a fact only the hotel can give ([CONFIRM] in a proposal).

A task the results show done (problems gone, change verified) is ticked by the code ("by": "check"); the user or
Claude ticks the others ("by": "user"), todo_tick. Ticks of tasks that vanish are kept as history (last 100).
"""
import json
from collections import Counter
from datetime import date, datetime

from . import group, paths

ORDER = ('titles', 'headings', 'alt-text', 'schema', 'hreflang', 'indexing', 'internal-links', 'redirections',
         'rooms', 'faq', 'location', 'freshness', 'nap', 'booking')
KIND_ORDER = {'approve': 0, 'apply': 1, 'chrome': 2, 'verify': 3, 'hotel': 4, 'run': 5}
HISTORY = 100


def _json(p):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def file_of(domain):
    return paths.resolve(domain) / 'todo.json'


def _label(name):
    try:
        from .onpage import activities
        return activities.get(name).label
    except Exception:  # noqa: BLE001 - an unknown folder: its name
        return name


def _path(url):
    from . import languages
    return languages.path_of(url or '') or url or ''


def _tasks(domain):
    """The tasks the saved results call for: [{id, group, kind, title, detail, auto_done}]."""
    from .onpage import engine
    base = paths.resolve(domain) / 'onpage'
    out = []
    seen_acts = set()
    for act_dir in sorted(base.glob('*')) if base.exists() else []:
        if not act_dir.is_dir() or act_dir.name.startswith('_') or act_dir.name == 'status':
            continue
        name = act_dir.name
        label = _label(name)
        runs = sorted(p for p in act_dir.glob('*') if (p / 'check.json').exists())
        if runs:
            seen_acts.add(name)
            settled = engine._settled(act_dir)
            latest = {}
            for r in runs:
                chk = _json(r / 'check.json') or {}
                for p in chk.get('pages') or []:
                    latest[(p.get('hotel'), p.get('lang'), p.get('url'))] = (r.name, p)
            open_n, by_lang = 0, Counter()
            for (_, lg, _), (day, p) in latest.items():
                p, _ = engine._open_part(p, settled, day)
                n = len(p.get('findings') or []) if p.get('findings') is not None else len(p.get('problems') or [])
                if n and not p.get('kept'):
                    open_n += n
                    by_lang[lg] += n
            last = runs[-1]
            drafts = (_json(last / 'drafts.json') or {})
            drafted = bool(drafts.get('drafts') if isinstance(drafts, dict) else drafts)
            out.append({'id': f'{name}:open', 'group': name, 'kind': 'run',
                        'title': f'{open_n} open problem(s): draft the fixes' if not drafted else
                        f'{open_n} open problem(s) left after the drafts',
                        'detail': ', '.join(f'{lg} {n}' for lg, n in sorted(by_lang.items())),
                        'auto_done': open_n == 0, 'when': last.name})
        for cf in sorted(act_dir.glob('*/change-*.json')):
            c = _json(cf) or {}
            cid = c.get('id') or cf.stem.replace('change-', '')
            res = c.get('results') or {}
            items = [it for it in c.get('items') or [] if not it.get('kept')]
            st = c.get('status')
            n_change = sum(1 for it in items if not it.get('manual'))
            if st == 'proposed':
                out.append({'id': f'approve:{cid}', 'group': name, 'kind': 'approve',
                            'title': f'Approve proposal {cid} ({n_change} change(s), '
                                     f'{len(items) - n_change} Chrome task(s))',
                            'detail': 'show the document; approval comes from the user in a later message',
                            'auto_done': False})
            written = [it for it in items if not it.get('manual') and
                       (res.get(it['item_id']) or {}).get('status') == 'written']
            if st == 'approved' and n_change and len(written) < n_change:
                out.append({'id': f'apply:{cid}', 'group': name, 'kind': 'apply',
                            'title': f'Write approved change {cid} to the site ({n_change - len(written)} left)',
                            'detail': f'onpage_apply confirm={cid}', 'auto_done': False})
            if written:
                live = [it for it in written if (res.get(it['item_id']) or {}).get('verified') == 'live']
                out.append({'id': f'verify:{cid}', 'group': name, 'kind': 'verify',
                            'title': f'Check change {cid} on the public site ({len(live)} of {len(written)} live)',
                            'detail': f'onpage_verify ref={cid}', 'auto_done': len(live) == len(written)})
            if st in ('approved', 'applied', 'done', 'partially-applied') or written:
                for it in items:
                    if not it.get('manual'):
                        continue
                    r = res.get(it['item_id']) or {}
                    todo = (it.get('checks') or {}).get('todo') or it.get('new') or ''
                    out.append({'id': f'chrome:{cid}:{it["item_id"]}', 'group': name, 'kind': 'chrome',
                                'title': f'{_path(it.get("url"))} ({it.get("lang", "")}): {str(todo)[:160]}',
                                'detail': it.get('manual_reason') or '',
                                'auto_done': r.get('verified') == 'live' or r.get('status') == 'done'})
            for it in items:
                if it.get('confirm') and st == 'proposed':
                    out.append({'id': f'hotel:{cid}:{it["item_id"]}', 'group': name, 'kind': 'hotel',
                                'title': f'Ask the hotel to confirm the facts marked [CONFIRM] on '
                                         f'{_path(it.get("url"))} ({it.get("lang", "")})',
                                'detail': '', 'auto_done': False})
    for name in ORDER:
        if name not in seen_acts:
            out.append({'id': f'{name}:open', 'group': name, 'kind': 'run',
                        'title': f'Run the check: /hotel-seo-lite on-page {name} {domain}',
                        'detail': 'never checked', 'auto_done': False})
    for t in out:
        t['group_label'] = _label(t['group'])
    return out


def sync(domain):
    """Rebuild <domain>/todo.json from the saved results, keeping ticks made by hand. Returns the checklist."""
    if not group.load(domain):
        raise FileNotFoundError('no site.json: run /hotel-seo-lite initiate-seo first')
    f = file_of(domain)
    old = _json(f) or {}
    ticks = {t['id']: t for t in old.get('tasks') or [] if t.get('done')}
    now = datetime.now().isoformat(timespec='seconds')
    tasks = []
    for t in _tasks(domain):
        prev = ticks.pop(t['id'], None)
        done = bool(t.pop('auto_done'))
        if done:
            t.update(done=True, by='check', done_on=(prev or {}).get('done_on') or now)
        elif prev and prev.get('by') == 'user':
            t.update(done=True, by='user', done_on=prev.get('done_on'), note=prev.get('note', ''))
        else:
            t['done'] = False
        tasks.append(t)
    gone = [dict(t, gone=True) for t in ticks.values()][-HISTORY:]
    order = {n: i for i, n in enumerate(ORDER)}
    tasks.sort(key=lambda t: (order.get(t['group'], 99), t['done'], KIND_ORDER.get(t['kind'], 9), t['id']))
    data = {'domain': str(domain), 'updated': now, 'open': sum(not t['done'] for t in tasks),
            'tasks': tasks + gone}
    f.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    return data


def tick(domain, task_id, done=True, note=''):
    """Tick (or untick) one task by hand. The rebuild keeps it."""
    data = _json(file_of(domain)) or sync(domain)
    for t in data['tasks']:
        if t['id'] == task_id:
            t['done'] = bool(done)
            t['by'] = 'user' if done else ''
            t['done_on'] = datetime.now().isoformat(timespec='seconds') if done else ''
            if note:
                t['note'] = note
            break
    else:
        raise LookupError(f'no task {task_id} in the checklist of {domain}')
    data['open'] = sum(not t['done'] for t in data['tasks'] if not t.get('gone'))
    file_of(domain).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    return {'ticked': task_id, 'done': bool(done), 'open': data['open']}


def listing(domain, open_only=True):
    """The checklist, open tasks only by default, grouped by activity."""
    data = sync(domain)
    groups = {}
    for t in data['tasks']:
        if t.get('gone') or (open_only and t['done']):
            continue
        groups.setdefault(t['group_label'], []).append(
            {k: t[k] for k in ('id', 'kind', 'title', 'detail', 'done') if k in t})
    return {'domain': data['domain'], 'open': data['open'], 'updated': data['updated'], 'groups': groups,
            'today': date.today().isoformat()}
