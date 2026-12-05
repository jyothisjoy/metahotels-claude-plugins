"""Apply an approved change, and undo a batch. The only code that writes to a hotel website
(sites.call(..., _write_ok=True)).

apply: confirm must equal the change id; the change must carry the user's approval (onpage_approve). Per item the
live value is read first: if it no longer equals "old", the item is skipped (never overwrite someone else's edit).
Batches of 10 items; each batch file (before / after) is saved before anything is written; the first error stops
everything after it. Every batch is a line in <domain>/onpage/history.jsonl. The cache is purged at the end when the
site can, otherwise the user is told to purge it.

undo: confirm must equal the batch id; restores "before" only where the live value still equals "after".

What an item is (an SEO field of a post, the alt text of a media item...) and how it is read and written is the
activity's (Activity.read_live / write_calls / purge_ids); this module only runs the protocol.
"""
import hashlib
import hmac
import json
import re
from datetime import datetime

from .. import paths, sites
from . import activities, capabilities, changes

BATCH_SIZE = 10
BATCH_ID = re.compile(r'^[a-z0-9-]+-\d{8}-[0-9a-f]{4}-b\d{2}$')


def sign_batch(b):
    """HMAC over what undo would write (the parent change, and per item: post, field, before, after)."""
    body = {'id': b['id'], 'change_id': b['change_id'], 'domain': b['domain'], 'site': b['site'],
            'items': [{k: r.get(k) for k in ('item_id', 'post_id', 'target_id', 'url', 'field', 'before', 'after')}
                      for r in b['items']]}
    return hmac.new(changes._key(), json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode(),
                    hashlib.sha256).hexdigest()


def _save_batch(bf, batch):
    batch['mac'] = sign_batch(batch)
    bf.write_text(json.dumps(batch, indent=1, ensure_ascii=False), encoding='utf-8')


def _same(a, b):
    return re.sub(r'\s+', ' ', str(a or '')).strip() == re.sub(r'\s+', ' ', str(b or '')).strip()


def _history(domain, row):
    f = paths.resolve(domain) / 'onpage' / 'history.jsonl'
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps({'at': datetime.now().isoformat(timespec='seconds'), **row}, ensure_ascii=False) + '\n')


def _failed_ids(res):
    """Ids (post, attachment...) the site reported as failed in a write answer, and whether the whole call failed."""
    if res.get('is_error'):
        return None, res.get('text', '')[:300]
    s = res.get('structured')
    if isinstance(s, dict) and s.get('success') is False and not s.get('results'):
        return None, str(s.get('error') or s.get('message') or s)[:300]
    bad = {}
    rows = (s or {}).get('results') if isinstance(s, dict) else None
    for r in rows or []:
        if isinstance(r, dict) and (r.get('success') is False or r.get('error') or r.get('errors')):
            rid = next((r[k] for k in ('post_id', 'attachment_id', 'id') if r.get(k) is not None), None)
            bad[str(rid)] = str(r.get('error') or r.get('errors') or 'failed')[:200]
    return bad, ''


def _write(caps, act, items, value_key):
    """Write items through the site's MCP with the activity's calls. Returns {item_id: (ok, error)} and stops at the
    first failure."""
    out, stop = {}, ''
    for tool, args, ids in act.write_calls(caps, items, value_key):
        if stop:
            for iid in ids:
                out[iid] = (False, 'not sent: an earlier write failed')
            continue
        try:
            res = sites.call(caps['site'], tool, args, _write_ok=True)
            bad, whole = _failed_ids(res)
        except Exception as e:  # noqa: BLE001 - report and stop
            bad, whole = None, f'{type(e).__name__}: {str(e)[:250]}'
        for iid, target in ids.items():
            if whole:
                out[iid] = (False, whole)
            elif bad and str(target) in bad:
                out[iid] = (False, bad[str(target)])
            else:
                out[iid] = (True, '')
        if whole or bad:
            stop = whole or 'the site refused part of the write'
    return out, stop


def _purge(caps, post_ids):
    call = capabilities.purge_call(caps, sorted(set(post_ids)))
    if not call:
        return {'purged': False, 'tell_user': 'This site\'s MCP cannot purge the cache: purge it in WordPress (or '
                                              'the hosting panel) so visitors and Google see the change.'}
    try:
        res = sites.call(caps['site'], call[0], call[1], _write_ok=True)
        return {'purged': not res.get('is_error'), 'answer': (res.get('text') or '')[:200]}
    except Exception as e:  # noqa: BLE001
        return {'purged': False, 'tell_user': f'Cache purge failed ({str(e)[:120]}): purge it in WordPress.'}


def _purge_ids(act, rows):
    return act.purge_ids([{**r, 'checks': {'page_ids': r.get('page_ids') or []}} for r in rows])


def apply(domain, change_id, confirm, progress=None):
    say = progress or (lambda m: None)
    c, f = changes.load(domain, change_id)
    if str(confirm).strip() != c['id']:
        return {'applied': False, 'reason': f'confirm must be the change id {c["id"]}; nothing written'}
    if c['status'] != 'approved' or not c.get('approval'):
        return {'applied': False, 'reason': f'change {change_id} has no recorded approval (status {c["status"]}). '
                'Show the proposal; after the user approves it in a later message, call onpage_approve first.'}
    act = activities.get(c['activity'])
    caps = capabilities.detect(domain)
    go, held = changes.approved_items(c, changes.review_required(domain))
    if not go:
        return {'applied': False, 'reason': 'nothing to apply under this approval',
                'not_applied': [{'item_id': it['item_id'], 'reason': why} for it, why in held][:40]}
    say('reading live values')
    live = act.read_live(caps, go)
    todo, skipped = [], []
    for it in go:
        now = live.get(it['item_id'])
        if now is None or not _same(now, it['old']):
            skipped.append({'item_id': it['item_id'], 'url': it['url'], 'field': it['field'],
                            'reason': 'changed on the site since the proposal' if now is not None else
                            'not found on the site', 'live': now})
        else:
            todo.append(it)
    out_dir = f.parent / 'batches'
    out_dir.mkdir(parents=True, exist_ok=True)
    results = c.setdefault('results', {})
    batches, stopped, written_items = [], '', []
    for n, i in enumerate(range(0, len(todo), BATCH_SIZE), 1):
        chunk = todo[i:i + BATCH_SIZE]
        bid = f'{change_id}-b{n:02d}'
        bf = out_dir / f'{bid}.json'
        if stopped:
            for it in chunk:
                results[it['item_id']] = {'status': 'not sent', 'batch': bid, 'reason': stopped}
            continue
        batch = {'id': bid, 'change_id': change_id, 'domain': str(domain), 'site': caps['site'], 'status': 'writing',
                 'started': datetime.now().isoformat(timespec='seconds'),
                 'items': [{'item_id': it['item_id'], 'post_id': it['post_id'], 'target_id': it.get('target_id'),
                            'url': it['url'], 'lang': it['lang'], 'field': it['field'], 'before': it['old'],
                            'after': it['new'], 'page_ids': (it.get('checks') or {}).get('page_ids') or [],
                            'result': 'pending'} for it in chunk]}
        _save_batch(bf, batch)                                                               # before any write
        say(f'batch {n}: writing {len(chunk)} items')
        res, stop = _write(caps, act, chunk, 'new')
        for row in batch['items']:
            ok, err = res.get(row['item_id'], (False, 'not sent'))
            row['result'] = 'written' if ok else 'failed'
            if err:
                row['error'] = err
            results[row['item_id']] = {'status': row['result'], 'batch': bid, **({'error': err} if err else {})}
            if ok:
                written_items.append(row)
        batch['status'] = 'stopped' if stop else 'written'
        batch['finished'] = datetime.now().isoformat(timespec='seconds')
        _save_batch(bf, batch)
        _history(domain, {'action': 'apply', 'change_id': change_id, 'batch': bid, 'activity': c['activity'],
                          'written': sum(1 for r in batch['items'] if r['result'] == 'written'),
                          'failed': sum(1 for r in batch['items'] if r['result'] == 'failed'),
                          'note': (c.get('approval') or {}).get('note', '')[:200]})
        batches.append({'batch_id': bid, 'status': batch['status'], 'items': len(chunk), 'file': str(bf)})
        if stop:
            stopped = f'stopped after an error in {bid}: {stop}'
    for s in skipped:
        results[s['item_id']] = {'status': 'skipped', 'reason': s['reason']}
    written = sum(1 for r in results.values() if r['status'] == 'written')
    c['status'] = 'applied' if written and not stopped and not skipped else ('partly applied' if written else
                                                                             'apply failed')
    c['applied_at'] = datetime.now().isoformat(timespec='seconds')
    purge = _purge(caps, _purge_ids(act, written_items)) if written_items else {'purged': False}
    c['purge'] = purge
    changes.save(c, f)
    return {'applied': bool(written), 'change_id': change_id, 'written': written, 'skipped': skipped[:40],
            'stopped': stopped, 'batches': batches,
            'not_applied': [{'item_id': it['item_id'], 'lang': it['lang'], 'reason': why} for it, why in held
                            if why != 'kept as is'][:40],
            'cache': purge, 'next': f'onpage_verify("{domain}", "{c["activity"]}", "{change_id}")'}


def undo(domain, batch_id, confirm, progress=None):
    if not BATCH_ID.match(str(batch_id)):
        return {'undone': False, 'reason': f'{batch_id!r} is not a batch id (like titles-20261205-ab12-b01)'}
    if str(confirm).strip() != str(batch_id):
        return {'undone': False, 'reason': f'confirm must be the batch id {batch_id}; nothing written'}
    hits = sorted((paths.resolve(domain) / 'onpage').glob(f'*/*/batches/{batch_id}.json'))
    if not hits:
        return {'undone': False, 'reason': f'no batch {batch_id} for {domain}'}
    bf = hits[-1]
    batch = json.loads(bf.read_text(encoding='utf-8'))
    if batch.get('id') != batch_id or not hmac.compare_digest(str(batch.get('mac', '')), sign_batch(batch)):
        return {'undone': False, 'reason': f'batch {batch_id} was edited after it was written, or made on another '
                'machine; nothing written'}
    try:
        parent, _ = changes.load(domain, batch['change_id'])         # checks the change file's own signature
    except (PermissionError, FileNotFoundError, ValueError) as e:
        return {'undone': False, 'reason': f'parent change: {e}; nothing written'}
    own = {it['item_id']: it for it in parent['items']}
    for r in batch['items']:
        it = own.get(r['item_id'])
        if not it or it['post_id'] != r['post_id'] or it.get('target_id') != r.get('target_id') \
                or it['field'] != r['field'] or it['old'] != r['before'] or it['new'] != r['after']:
            return {'undone': False, 'reason': f'batch {batch_id} does not match change {batch["change_id"]} '
                    f'(item {r["item_id"]}); nothing written'}
    if batch.get('status') == 'undone':
        return {'undone': False, 'reason': f'batch {batch_id} was already undone'}
    act = activities.get(parent['activity'])
    caps = capabilities.detect(domain)
    rows = [r for r in batch['items'] if r['result'] == 'written']
    live = act.read_live(caps, rows)
    todo, left = [], []
    for r in rows:
        now = live.get(r['item_id'])
        if now is not None and _same(now, r['after']):
            todo.append({'item_id': r['item_id'], 'post_id': r['post_id'], 'target_id': r.get('target_id'),
                         'field': r['field'], 'old': r['after'], 'new': r['before'],
                         'checks': {'page_ids': r.get('page_ids') or []}})
        else:
            left.append({'item_id': r['item_id'], 'url': r['url'], 'field': r['field'],
                         'reason': 'changed on the site after we wrote it: left as it is', 'live': now})
    res, stop = _write(caps, act, todo, 'new') if todo else ({}, '')
    restored = [i for i, (ok, _) in res.items() if ok]
    for r in batch['items']:
        if r['item_id'] in restored:
            r['undone'] = True
    batch['status'] = 'undone' if restored and not stop else batch['status']
    batch['undo'] = {'at': datetime.now().isoformat(timespec='seconds'), 'restored': restored, 'left': left,
                     'error': stop}
    _save_batch(bf, batch)
    _history(domain, {'action': 'undo', 'change_id': batch['change_id'], 'batch': batch_id, 'restored': len(restored),
                      'left': len(left), 'error': stop})
    purge = _purge(caps, act.purge_ids([t for t in todo if t['item_id'] in restored])) if restored else \
        {'purged': False}
    return {'undone': bool(restored), 'batch_id': batch_id, 'restored': len(restored), 'left_as_is': left,
            'error': stop, 'cache': purge}
