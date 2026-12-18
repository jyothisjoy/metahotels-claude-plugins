"""API keys: Moz, Geoapify, Serper.

Read from the work folder's .env (MOZ_API, GEOAPIFY_KEY, SERPER_API), or else from
~/.metahotels-seo/api-keys.json, saved by `hotel-seo-key-login <name>` (typed by the user, hidden). The keys are
never returned by any MCP tool.

  moz       moz.com -> API -> Free plan -> token (or "access-id:secret").
  geoapify  myprojects.geoapify.com -> project -> API key (free tier).
"""
import argparse
import getpass
import json
import re

import requests

from . import paths

FILE = paths.HOME / 'api-keys.json'
KEYS = {
    'moz': {'field': 'moz_api_key', 'env': 'MOZ_API_KEY', 'dotenv': ('MOZ_API', 'MOZ_API_KEY', 'MOZ_KEY'),
            'used_by': 'Moz backlinks'},
    'geoapify': {'field': 'geoapify_api_key', 'env': 'GEOAPIFY_API_KEY',
                 'dotenv': ('GEOAPIFY_KEY', 'GEOAPIFY_API_KEY'), 'used_by': 'nearby_places'},
    'serper': {'field': 'serper_api_key', 'env': 'SERPER_API_KEY', 'dotenv': ('SERPER_API', 'SERPER_API_KEY', 'SERPER_KEY'),
               'used_by': 'serp_check'},
}


def _load():
    try:
        return json.loads(FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def read_dotenv(path):
    """KEY=value pairs from a .env file (comments, `export` and quotes handled)."""
    vals = {}
    try:
        lines = path.read_text(encoding='utf-8-sig').splitlines()
    except OSError:
        return vals
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        k = re.sub(r'^export\s+', '', k.strip())
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in '"\'':
            v = v[1:-1]
        else:
            v = re.sub(r'\s+#.*$', '', v)
        vals[k] = v
    return vals


def _dotenv():
    """Keys in the .env file of the work folder."""
    return read_dotenv(paths.work_dir() / '.env')


def from_dotenv(names):
    """The first of these variables set in the work folder's .env, or ''."""
    env = _dotenv()
    return next(((env.get(v) or '').strip() for v in names if (env.get(v) or '').strip()), '')


def where(name):
    """Where the key for `name` comes from: '.env (<VAR>)', 'hotel-seo-key-login', or ''."""
    env = _dotenv()
    for var in KEYS[name]['dotenv']:
        if (env.get(var) or '').strip():
            return f'.env ({var})'
    return 'hotel-seo-key-login' if (_load().get(KEYS[name]['field']) or '').strip() else ''


def get(name):
    """The key for `name` (google | moz | geoapify): the work folder's .env first (e.g. MOZ_API, GEOAPIFY_KEY,
    SERPER_API), then the one saved with hotel-seo-key-login; '' if neither."""
    env = _dotenv()
    for var in KEYS[name]['dotenv']:
        v = (env.get(var) or '').strip()
        if v:
            return v
    return (_load().get(KEYS[name]['field']) or '').strip()


def env():
    """Environment variables for the vendored scripts, from the stored keys (and the Bing key)."""
    out = {}
    for name, k in KEYS.items():
        v = get(name)
        if v:
            out[k['env']] = v
    from . import bing
    if bing.key():
        out['BING_WEBMASTER_API_KEY'] = bing.key()
    return out


def secrets():
    """Every secret value seo_check must never return."""
    return [v for v in env().values() if v and len(v) >= 6]


def test(name, key=None):
    """One cheap call that proves the key works. Returns (ok, detail)."""
    key = key if key is not None else get(name)
    if not key:
        return False, 'not set'
    try:
        if name == 'moz':
            hdr = {'Content-Type': 'application/json'}
            if ':' in key:
                import base64
                hdr['Authorization'] = 'Basic ' + base64.b64encode(key.encode()).decode()
            else:
                hdr['x-moz-token'] = key
            r = requests.post('https://api.moz.com/v2/url_metrics', headers=hdr,
                              json={'targets': ['moz.com']}, timeout=30)
            if r.status_code == 200:
                return True, 'Moz API answers'
            m = _msg(r)
            if 'quota' in m.lower():
                return False, f'Moz key works, but its quota is used up for this period ({m})'
            return False, f'Moz API {r.status_code}: {m}'
        if name == 'serper':
            # the account endpoint shows the balance without spending a credit
            r = requests.get('https://google.serper.dev/account', headers={'X-API-KEY': key}, timeout=30)
            if r.status_code == 200:
                bal = (r.json() or {}).get('balance')
                try:
                    empty = bal is not None and float(bal) <= 0
                except (TypeError, ValueError):
                    empty = False
                if empty:
                    return False, f'Serper key works, but no credits are left (balance {bal}): top up at serper.dev'
                return True, 'Serper answers' + (f' ({bal} credits left)' if bal is not None else '')
            if r.status_code in (401, 403):
                return False, f'Serper {r.status_code}: key refused'
            return True, f'Serper key set (balance check answered {r.status_code}; checked on first use)'
        if name == 'geoapify':
            r = requests.get('https://api.geoapify.com/v1/geocode/search',
                             params={'text': 'Dubai', 'limit': 1, 'apiKey': key}, timeout=30)
            if r.status_code == 200:
                return True, 'Geoapify answers'
            return False, f'Geoapify {r.status_code}: {_msg(r)}'
    except requests.RequestException as e:
        return False, f'{type(e).__name__}: {str(e)[:200]}'
    return False, f'unknown key name {name}'


def _msg(r):
    try:
        j = r.json()
        e = j.get('error') if isinstance(j, dict) else None
        if isinstance(e, dict):
            return str(e.get('message', ''))[:200]
        return str(e or j.get('message') or '')[:200]
    except ValueError:
        return r.text[:200]


def status():
    """[(name, ok, detail)] for health_check; never shows the key."""
    rows = []
    for name, k in KEYS.items():
        if not get(name):
            rows.append((name, False, f'not set (used by {k["used_by"]}): add {k["dotenv"][0]}=... to the .env file '
                                      f'in the work folder ({paths.work_dir()})'))
            continue
        ok, why = test(name)
        rows.append((name, ok, f'{why} (from {where(name)})'))
    return rows


def login():
    """hotel-seo-key-login google|moz|geoapify: store an API key (typed, hidden) and test it."""
    ap = argparse.ArgumentParser(description='Save an API key for the hotel-seo agents.')
    ap.add_argument('name', choices=sorted(KEYS))
    args = ap.parse_args()
    key = getpass.getpass(f'{args.name} API key (hidden): ').strip()
    if not key:
        raise SystemExit('Nothing saved.')
    ok, why = test(args.name, key)
    data = _load()
    data[KEYS[args.name]['field']] = key
    paths.HOME.mkdir(parents=True, exist_ok=True)
    paths.write_private(FILE, json.dumps(data, indent=2))
    try:
        FILE.chmod(0o600)
    except OSError:
        pass
    print(f'Saved to {FILE}. Test: {"OK" if ok else "FAILED"} ({why})')


if __name__ == '__main__':
    login()
