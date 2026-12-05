"""Start the Google MCP servers with this machine's token paths.

  hotel-seo-launch gsc   -> mcp-search-console (Search Console)
  hotel-seo-launch ga4   -> analytics-mcp (Google Analytics 4)
  hotel-seo-launch warm  -> install both ahead of time (init runs it)

Used from the plugin's .mcp.json and the desktop app config, so token
locations are worked out per machine instead of hard-coded.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import paths

GSC_PACKAGE = 'mcp-search-console==0.4.1'   # pinned: _GSC_BOOT relies on its module-level SCOPES
# Pinned too: unpinned, uvx asks PyPI on every start and installs each new release from scratch
# (about 65 packages, close to a minute), which is past Claude Code's 30 s server start limit.
GA4_PACKAGE = 'analytics-mcp==1.1.0'
PACKAGES = {'gsc': GSC_PACKAGE, 'ga4': GA4_PACKAGE}
SERVERS = {
    'gsc': ['--from', GSC_PACKAGE, 'python', '-c'],
    'ga4': ['--from', GA4_PACKAGE, 'analytics-mcp'],
}
# mcp-search-console hardcodes the read-write scope. Refreshing a read-only token with it fails
# (invalid_scope), after which it deletes token.json, and every refresh rewrites token.json with only
# that scope (which drops the Docs permission). So it gets exactly the scopes the token was granted.
_GSC_BOOT = ('import json, os, gsc_server as g\n'
             'g.SCOPES = json.loads(os.environ["HOTEL_SEO_GSC_SCOPES"])\n'
             'g.main()\n')


def find_uvx():
    found = shutil.which('uvx')
    if found:
        return found
    uv = shutil.which('uv')
    if uv:
        cand = Path(uv).with_name('uvx.exe' if os.name == 'nt' else 'uvx')
        if cand.exists():
            return str(cand)
    for cand in (Path.home() / '.local' / 'bin' / ('uvx.exe' if os.name == 'nt' else 'uvx'),
                 Path.home() / '.cargo' / 'bin' / 'uvx'):
        if cand.exists():
            return str(cand)
    sys.exit('uvx not found. Run /hotel-seo-lite init.')


def _uvx_env(which, offline=False, timeout=None):
    """Run uvx's environment for a server without starting it: True when it is installed."""
    cmd = [find_uvx(), *(['--offline'] if offline else []), '--python', '3.11', '--from', PACKAGES[which],
           'python', '-c', 'pass']
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def ready():
    """{'gsc': bool, 'ga4': bool}: installed, so the server starts in seconds (no download)."""
    return {w: _uvx_env(w, offline=True, timeout=30) for w in PACKAGES}


def warm():
    """Install both servers' packages now so their first start inside Claude Code is not a download."""
    return {w: _uvx_env(w, timeout=600) for w in PACKAGES}


def main():
    if len(sys.argv) == 2 and sys.argv[1] == 'warm':
        res = warm()
        for w, ok in res.items():
            print(f'{w}: {"ready" if ok else "install failed"}')
        sys.exit(0 if all(res.values()) else 1)
    if len(sys.argv) != 2 or sys.argv[1] not in SERVERS:
        sys.exit('usage: hotel-seo-launch gsc|ga4|warm')
    which = sys.argv[1]
    env = dict(os.environ)
    if which == 'gsc':
        env['GSC_OAUTH_CLIENT_SECRETS_FILE'] = str(paths.CLIENT_SECRET)
        env['GSC_CONFIG_DIR'] = str(paths.GSC_CONFIG_DIR)
        env['GSC_ALLOW_DESTRUCTIVE'] = 'false'
        try:
            granted = json.loads(paths.GSC_TOKEN.read_text()).get('scopes') or []
        except (OSError, ValueError):
            granted = []
        if not any('webmasters' in s for s in granted):
            granted = granted + paths.gsc_scopes()
        env['HOTEL_SEO_GSC_SCOPES'] = json.dumps(granted)
    else:
        env['GOOGLE_APPLICATION_CREDENTIALS'] = str(paths.GA_CREDENTIALS)
        env['GOOGLE_PROJECT_ID'] = paths.GCP_PROJECT
        env['GOOGLE_CLOUD_PROJECT'] = paths.GCP_PROJECT
    cmd = [find_uvx(), '--python', '3.11', *SERVERS[which]] + ([_GSC_BOOT] if which == 'gsc' else [])
    # Inherit stdin/stdout so the MCP stdio stream passes straight through.
    sys.exit(subprocess.call(cmd, env=env))


if __name__ == '__main__':
    main()
