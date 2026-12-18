"""Where hotel-seo keeps things on each machine.

Everything that must survive plugin updates lives in ~/.metahotels-seo
(override with METAHOTELS_SEO_HOME): the LibreCrawl install, Google tokens
and the copy of this server the desktop app runs.
"""
import os
from pathlib import Path

HOME = Path(os.environ.get('METAHOTELS_SEO_HOME') or Path.home() / '.metahotels-seo')
LIBRECRAWL_DIR = HOME / 'librecrawl'
GOOGLE_DIR = HOME / 'google'
GA_CREDENTIALS = GOOGLE_DIR / 'adc.json'
GSC_CONFIG_DIR = GOOGLE_DIR / 'gsc'
GSC_TOKEN = GSC_CONFIG_DIR / 'token.json'
LOG_DIR = HOME / 'logs'

PACKAGE_DIR = Path(__file__).resolve().parent
SERVER_DIR = PACKAGE_DIR.parent              # plugins/hotel-seo/server (or ~/.metahotels-seo/server)
PLUGIN_DIR = SERVER_DIR.parent               # plugins/hotel-seo


def _client_secret():
    # The plugin ships it; init also copies it to ~/.metahotels-seo/google for the desktop app copy.
    for cand in (os.environ.get('HOTEL_SEO_CLIENT_SECRET'),
                 PLUGIN_DIR / 'setup' / 'google' / 'client_secret.json',
                 GOOGLE_DIR / 'client_secret.json'):
        if cand and Path(cand).exists():
            return Path(cand)
    return GOOGLE_DIR / 'client_secret.json'


CLIENT_SECRET = _client_secret()
CLIENT_FILE_ACCOUNT = 'metahotels.m@gmail.com'     # its Google Drive holds the file, shared with nobody
CLIENT_FILE_FOLDER = 'https://drive.google.com/drive/folders/1KgUScqtLb2-8ht4CLtHoTBrYLN0HJPUt'

GCP_PROJECT = 'metahotels-analytics'
GA_SCOPE = 'https://www.googleapis.com/auth/analytics.readonly'
# Search Console is read-only for this plugin, so new sign-ins ask for webmasters.readonly.
# Google refuses to refresh a token with a scope it wasn't granted (invalid_scope), so code uses
# whatever the saved token has: older tokens carry the read-write scope until hotel-seo-auth is rerun.
GSC_SCOPE = 'https://www.googleapis.com/auth/webmasters.readonly'
GSC_SCOPE_LEGACY = 'https://www.googleapis.com/auth/webmasters'


def gsc_scopes():
    """The Search Console scope the saved token was granted (read-only for sign-ins since 0.9.0)."""
    import json
    try:
        granted = json.loads(GSC_TOKEN.read_text()).get('scopes') or []
    except (OSError, ValueError):
        granted = []
    return [GSC_SCOPE_LEGACY] if GSC_SCOPE_LEGACY in granted and GSC_SCOPE not in granted else [GSC_SCOPE]

LIBRECRAWL_PORT = int(os.environ.get('LIBRECRAWL_PORT', '5057'))  # not 5000: macOS AirPlay uses it
LIBRECRAWL_URL = f'http://127.0.0.1:{LIBRECRAWL_PORT}'


def librecrawl_python():
    sub = 'Scripts/python.exe' if os.name == 'nt' else 'bin/python'
    return LIBRECRAWL_DIR / '.venv' / sub


def work_dir():
    """Base for relative output paths.

    Claude Code starts MCP servers in the project folder, so relative paths land
    where Claude was started. The desktop app has no project folder; init sets
    HOTEL_SEO_HOME there.
    """
    base = os.environ.get('HOTEL_SEO_HOME')
    return Path(base).expanduser() if base else Path.cwd()


def resolve(path):
    p = Path(path).expanduser()
    return p if p.is_absolute() else work_dir() / p


DAY = __import__('re').compile(r'\d{4}-\d{2}-\d{2}')


def reports_dir(base, day=None):
    """<hotel dir>/Reports/<YYYY-MM-DD>: one folder per run, so a second run the same week doesn't pile its files on
    top of the first. base is the hotel (or site) folder, its Reports folder, or an already dated folder (kept)."""
    from datetime import date
    p = resolve(base)
    if DAY.fullmatch(p.name) and p.parent.name == 'Reports':
        return p
    if p.name != 'Reports':
        p = p / 'Reports'
    return p / (day or date.today().isoformat())


def owner_dir(out_dir):
    """The hotel / site folder a report folder belongs to: <x>/Reports/<date> and <x>/Reports -> <x>."""
    p = resolve(out_dir)
    for c in (p, *p.parents):
        if c.name == 'Reports':
            return c.parent
    return p.parent


def write_private(path, text):
    """Write a credential file readable by this user only (0600; its folder 0700). On Windows the file
    inherits the user-profile ACL, which already keeps other users out."""
    import stat
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != 'nt':
        os.chmod(path.parent, stat.S_IRWXU)
    tmp = path.with_name(path.name + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)
    if os.name != 'nt':
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
