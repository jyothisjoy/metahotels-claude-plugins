"""Health checks for /hotel-seo-lite init --check and the health_check tool."""
import json
import shutil

import requests

from . import __version__, launch, librecrawl_proc, paths

DESKTOP_COPY = paths.HOME / 'server-lite'


def _row(name, ok, detail, fix=''):
    return {'check': name, 'ok': bool(ok), 'detail': detail, 'fix': '' if ok else fix}
    # a row may also carry warn=True: ok, but worth a look (shown as WARN, keeps its fix text)


def _refresh(token_file, scopes):
    """Refresh a Google token file; returns an access token or raises."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    # Both the ADC file and mcp-gsc's token.json carry client_id, client_secret
    # and refresh_token, which is all from_authorized_user_info needs.
    creds = Credentials.from_authorized_user_info(json.loads(token_file.read_text()), scopes)
    creds.refresh(Request())
    return creds.token


def check_google():
    rows = []
    signin = 'Run /hotel-seo-lite init (Google sign-in as metahotels.m@gmail.com).'
    if not paths.GA_CREDENTIALS.exists():
        rows.append(_row('GA4 sign-in', False, f'missing {paths.GA_CREDENTIALS}', signin))
    else:
        try:
            tok = _refresh(paths.GA_CREDENTIALS, [paths.GA_SCOPE])
            r = requests.get('https://analyticsadmin.googleapis.com/v1beta/accountSummaries',
                             params={'pageSize': 200}, headers={'Authorization': f'Bearer {tok}'}, timeout=20)
            r.raise_for_status()
            props = sum(len(a.get('propertySummaries', [])) for a in r.json().get('accountSummaries', []))
            rows.append(_row('GA4 sign-in', props > 0, f'{props} GA4 properties visible',
                             'Signed in with an account that has no GA4 access. ' + signin))
        except Exception as e:  # noqa: BLE001 - report any failure as a red row
            rows.append(_row('GA4 sign-in', False, f'token refresh or API call failed: {e}', signin))

    if not paths.GSC_TOKEN.exists():
        rows.append(_row('Search Console sign-in', False, f'missing {paths.GSC_TOKEN}', signin))
    else:
        try:
            tok = _refresh(paths.GSC_TOKEN, paths.gsc_scopes())
            r = requests.get('https://www.googleapis.com/webmasters/v3/sites',
                             headers={'Authorization': f'Bearer {tok}'}, timeout=20)
            r.raise_for_status()
            sites = len(r.json().get('siteEntry', []))
            rows.append(_row('Search Console sign-in', sites > 0, f'{sites} Search Console properties visible',
                             'Signed in with an account that has no Search Console access. ' + signin))
        except Exception as e:  # noqa: BLE001
            rows.append(_row('Search Console sign-in', False, f'token refresh or API call failed: {e}', signin))
        read_only = paths.gsc_scopes() == [paths.GSC_SCOPE]
        rows.append(_row('Search Console read-only', read_only,
                         'read-only' if read_only else 'the saved sign-in can also change Search Console '
                         '(submit or delete sitemaps, add or remove properties)',
                         'Run hotel-seo-auth again (one consent screen); new sign-ins are read-only.'))
    from . import keywords
    ok, why = keywords.configured()
    # optional: Keyword Planner only; never fails the check
    rows.append(_row('Google Ads (Keyword Planner)', True, 'set up' if ok else f'optional, not set up: {why}'))
    from . import gbp
    ok, why = gbp.configured()
    if ok:
        res = gbp.api_check()
        bad = {k: v for k, v in (res.get('apis') or {}).items() if v != 'ok'}
        rows.append(_row('Google Business Profile', res.get('checked') and not bad,
                         ('all APIs work' if not bad else '; '.join(f'{k}: {v}' for k, v in bad.items()))
                         if res.get('checked') else res.get('reason', ''),
                         'Enable each API named above (its link is in the message), or sign in as an owner / '
                         'manager of the hotel profiles (hotel-seo-auth).'))
    else:
        rows.append(_row('Google Business Profile', True, f'optional, not set up: {why}'))
    from . import bing
    ok, why = bing.configured()
    rows.append(_row('Bing Webmaster API', True, 'set up' if ok else f'optional, not set up: {why}'))
    return rows


def check_chromium():
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            exe = p.chromium.executable_path
        from pathlib import Path
        return _row('Chromium for PDFs', Path(exe).exists(), exe, 'Run /hotel-seo-lite init (installs Chromium).')
    except Exception as e:  # noqa: BLE001
        return _row('Chromium for PDFs', False, str(e), 'Run /hotel-seo-lite init (installs Chromium).')


def check_keys_and_sites():
    """API keys in the work folder .env and sites.csv (site MCP logins)."""
    from . import apikeys, sites
    rows = []
    fixes = {'moz': 'Add MOZ_API=... to the work folder .env (moz.com API, free plan). Needed for Moz backlink data.',
             'geoapify': 'Add GEOAPIFY_KEY=... to the work folder .env (myprojects.geoapify.com, free). Without it '
                         'nearby_places uses OpenStreetMap only.',
             'serper': 'Add SERPER_API=... to the work folder .env (serper.dev). Needed for serp_check.'}
    for name, ok, why in apikeys.status():
        if name == 'moz':
            # no lite command uses Moz: never fails the check
            rows.append(_row('API key: moz', True, ('set up: ' if ok else 'optional, not used by hotel-seo-lite: ')
                             + why))
            continue
        row = _row(f'API key: {name}', ok, why, fixes.get(name, ''))
        if name == 'serper' and not ok and 'no credits' in why:
            row.update(ok=True, warn=True, fix='Top up at serper.dev before serp_check.')
        rows.append(row)
    s = sites.summary()
    if not s.get('found'):
        rows.append(_row('sites.csv (site MCP logins)', True, f"optional, not found: {s.get('file')} (needed for "
                                                              'site MCP access only)'))
    else:
        bad = s.get('incomplete') or []
        rows.append(_row('sites.csv (site MCP logins)', not bad,
                         f"{s['rows']} rows, {s['complete']} complete" +
                         (f"; duplicate hosts: {', '.join(s['duplicate_hosts'])}" if s.get('duplicate_hosts') else ''),
                         'Incomplete rows: ' + '; '.join(f"{x['name']} ({', '.join(x['problems'])})" for x in bad)))
    return rows


def run(google=True):
    rows = [
        _row('uv', shutil.which('uv') or shutil.which('uvx'), shutil.which('uv') or 'not on PATH',
             'Run /hotel-seo-lite init (installs uv).'),
        _row('LibreCrawl installed', librecrawl_proc.is_installed(), str(paths.LIBRECRAWL_DIR),
             'Run /hotel-seo-lite init.'),
        _row('LibreCrawl running', librecrawl_proc.is_running(), paths.LIBRECRAWL_URL,
             'Not an error: it starts automatically on the first crawl.'),
        check_chromium(),
        _row('OAuth client file', paths.CLIENT_SECRET.exists(), str(paths.CLIENT_SECRET),
             f'Download client_secret.json from {paths.CLIENT_FILE_FOLDER} (signed in as {paths.CLIENT_FILE_ACCOUNT}), '
             'then run /hotel-seo-lite init.'),
    ]
    servers = launch.ready()
    rows.append(_row('Search Console / GA4 servers installed', all(servers.values()),
                     ', '.join(f'{w}: {"ready" if ok else "not installed"}' for w, ok in servers.items()),
                     'Run /hotel-seo-lite init (a first install takes about a minute, past the 30 s start limit; '
                     'until then the server times out in /mcp).'))
    version_file = DESKTOP_COPY / 'hotel_seo_tools' / '__init__.py'
    if version_file.exists():
        desk = version_file.read_text().split('"')[1] if '"' in version_file.read_text() else '?'
        rows.append(_row('Desktop app copy', desk == __version__, f'desktop {desk}, plugin {__version__}',
                         'Run /hotel-seo-lite init to refresh the desktop app copy.'))
    if google:
        rows.extend(check_google())
    rows.extend(check_keys_and_sites())
    # "LibreCrawl running" is informational only.
    all_ok = all(r['ok'] for r in rows if r['check'] != 'LibreCrawl running')
    return {'version': __version__, 'all_ok': all_ok, 'checks': rows}


def as_table(result):
    lines = [f"hotel-seo-lite {result['version']}: {'all good' if result['all_ok'] else 'needs attention'}", '']
    for r in result['checks']:
        mark = ('WARN' if r.get('warn') else 'OK  ') if r['ok'] else \
            ('INFO' if r['check'] == 'LibreCrawl running' else 'FAIL')
        lines.append(f"[{mark}] {r['check']}: {r['detail']}")
        if r['fix']:
            lines.append(f"       fix: {r['fix']}")
    return '\n'.join(lines)


if __name__ == '__main__':
    print(as_table(run()))
