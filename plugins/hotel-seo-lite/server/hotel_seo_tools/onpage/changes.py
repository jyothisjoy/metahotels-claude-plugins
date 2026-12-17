"""The change file: one schema for every on-page activity, and the approval that apply needs.

<domain>/onpage/<activity>/<date>/change-<id>.json is the only thing apply reads. It is signed with a key kept on
this machine (~/.metahotels-seo/onpage.key), so a change file edited by hand, or written elsewhere, is refused.

Rules:
- an item with [CONFIRM] in "new", or confirm: true, is never applied;
- manual: true items are for Claude in Chrome only (the site's MCP cannot make them);
- kept: true items record a page left as it is, with the reason.
"""
import hashlib
import hmac
import json
import re
import secrets
from datetime import date, datetime

from .. import facts, group, paths

KEY_FILE = paths.HOME / 'onpage.key'
CONFIRM = facts.MARK
SIGNED = ('id', 'activity', 'domain', 'created', 'scope', 'items')
ITEM_FIELDS = ('item_id', 'hotel', 'lang', 'cluster', 'url', 'post_id', 'target_id', 'operation', 'field', 'old', 'new', 'keyword',
               'volume', 'position', 'why', 'confirm', 'manual', 'manual_reason', 'kept', 'checks')


def _key():
    if not KEY_FILE.exists():
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        KEY_FILE.write_text(secrets.token_hex(32))
        try:
            KEY_FILE.chmod(0o600)
        except OSError:
            pass
    return bytes.fromhex(KEY_FILE.read_text().strip())


def sign(c):
    body = json.dumps({k: c.get(k) for k in SIGNED}, sort_keys=True, ensure_ascii=False, default=str)
    return hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()


def new_id(activity):
    return f"{activity}-{date.today().strftime('%Y%m%d')}-{secrets.token_hex(2)}"


def run_dir(domain, activity, day=None):
    return paths.resolve(domain) / 'onpage' / activity / (day or date.today().isoformat())


def blocked(item):
    """Why an item can't be applied, or ''."""
    if item.get('kept'):
        return 'kept as is'
    if item.get('manual'):
        return 'manual task: ' + (item.get('manual_reason') or 'the site cannot make this change')
    if item.get('confirm') or CONFIRM.search(str(item.get('new') or '')):
        return 'needs [CONFIRM] from the hotel first'
    return ''


def make(domain, activity, scope, items, keyword_source, out_dir, extra=None):
    """Write change-<id>.json (status proposed) and return it."""
    cid = new_id(activity)
    clean = []
    for i, it in enumerate(items, 1):
        row = {k: it.get(k) for k in ITEM_FIELDS}
        row['item_id'] = row['item_id'] or f'{i:04d}'
        row['confirm'] = bool(row['confirm'] or CONFIRM.search(str(row['new'] or '')))
        row['manual'] = bool(row['manual'])
        row['kept'] = bool(row['kept'])
        row['checks'] = row['checks'] or {}
        clean.append(row)
    c = {'id': cid, 'activity': activity, 'domain': str(domain), 'created': datetime.now().isoformat(timespec='seconds'),
         'status': 'proposed', 'scope': scope, 'keyword_source': keyword_source, 'items': clean, 'approval': None,
         **(extra or {})}
    c['mac'] = sign(c)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f'change-{cid}.json').write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding='utf-8')
    return c


def find(domain, change_id):
    if not re.fullmatch(r'[a-z0-9-]+-\d{8}-[0-9a-f]{4}', str(change_id)):
        raise ValueError(f'{change_id!r} is not a change id (like titles-20261205-ab12)')
    hits = sorted((paths.resolve(domain) / 'onpage').glob(f'*/*/change-{change_id}.json'))
    if not hits:
        raise FileNotFoundError(f'no change {change_id} for {domain}')
    return hits[-1]


def load(domain, change_id, verify_mac=True):
    f = find(domain, change_id)
    c = json.loads(f.read_text(encoding='utf-8'))
    if verify_mac and not hmac.compare_digest(str(c.get('mac', '')), sign(c)):
        raise PermissionError(f'change {change_id} was edited after it was proposed, or made on another machine. '
                              'Propose it again.')
    return c, f


def save(c, f):
    f.write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding='utf-8')


def review_required(domain):
    reg = group.load(domain) or {}
    return set((reg.get('group') or {}).get('review_required') or [])


def approved_items(c, review=frozenset()):
    """(items to apply, [(item, reason not applied)]) under the recorded approval."""
    ap = c.get('approval') or {}
    scope, exclude = ap.get('scope'), set(ap.get('exclude') or [])
    named_langs = set((scope or {}).get('langs') or []) if isinstance(scope, dict) else set()
    go, held = [], []
    for it in c['items']:
        why = blocked(it)
        if not why and it['item_id'] in exclude:
            why = 'left out of the approval'
        if not why:
            if scope == 'all':
                ok = True
            elif isinstance(scope, dict) and scope.get('langs'):
                ok = it['lang'] in scope['langs']
            elif isinstance(scope, dict) and scope.get('hotels'):
                ok = it['hotel'] in scope['hotels']
            elif isinstance(scope, dict) and scope.get('items'):
                ok = it['item_id'] in scope['items']
            else:
                ok = False
            if not ok:
                why = 'outside the approval'
            elif it['lang'] in review and it['lang'] not in named_langs:
                why = f'{it["lang"]} needs the language named in the approval ("approve {it["lang"]}")'
        (held if why else go).append((it, why) if why else it)
    return go, held


def approve(domain, change_id, scope, note, exclude=None):
    """Record the user's approval. Call only in a turn after the user's own approval message, quoting it in note."""
    c, f = load(domain, change_id)
    if c['status'] not in ('proposed', 'approved'):
        raise ValueError(f'change {change_id} is {c["status"]}; propose a new one')
    if not str(note or '').strip():
        raise ValueError('note must quote the user\'s approval message')
    if scope != 'all':
        if not isinstance(scope, dict) or not ({'langs', 'hotels', 'items'} & set(scope)):
            raise ValueError('scope is "all", {"langs": [...]}, {"hotels": [...]} or {"items": [...]}')
    if isinstance(scope, dict) and 'exclude' in scope:
        exclude = list(exclude or []) + list(scope.pop('exclude') or [])
    ids = {it['item_id'] for it in c['items']}
    bad = [x for x in (exclude or []) + list((scope or {}).get('items') or [] if isinstance(scope, dict) else [])
           if x not in ids]
    if bad:
        raise ValueError(f'not items of {change_id}: {", ".join(bad[:10])}')
    c['approval'] = {'scope': scope, 'exclude': list(exclude or []), 'note': str(note).strip(),
                     'at': datetime.now().isoformat(timespec='seconds')}
    c['status'] = 'approved'
    save(c, f)
    go, held = approved_items(c, review_required(domain))
    return {'change_id': change_id, 'approved_items': len(go),
            'not_applied': [{'item_id': it['item_id'], 'lang': it['lang'], 'url': it['url'], 'reason': why}
                            for it, why in held if why not in ('kept as is',)][:40],
            'next': f'onpage_apply("{domain}", "{change_id}", confirm="{change_id}")'}
