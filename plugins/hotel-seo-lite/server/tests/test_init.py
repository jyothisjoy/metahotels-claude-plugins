"""init's Google sign-in decision and the version numbers. No Google call is made and nothing is installed."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

from hotel_seo_tools import __version__, gbp, keywords

PLUGIN = Path(__file__).resolve().parents[2]
CLIENT = json.dumps({'installed': {'client_id': 'id', 'client_secret': 'hush', 'project_id': 'metahotels-analytics'}})


@pytest.fixture
def init(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('lite_init', PLUGIN / 'setup' / 'init.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    secret = tmp_path / 'client_secret.json'
    secret.write_text(CLIENT, encoding='utf-8')
    monkeypatch.setattr(mod.paths, 'CLIENT_SECRET', secret)
    monkeypatch.setattr(mod.paths, 'GOOGLE_DIR', tmp_path / 'google')
    monkeypatch.setattr(mod.paths, 'HOME', tmp_path / 'home')
    monkeypatch.setattr(mod, 'DESKTOP_WORK', tmp_path / 'work')
    monkeypatch.setattr(mod, 'desktop_config_paths', lambda: [])
    monkeypatch.setattr(keywords, 'ADS_CONFIG', tmp_path / 'ads.json')
    monkeypatch.setattr(keywords, 'configured', lambda: (True, ''))
    monkeypatch.setattr(gbp, 'configured', lambda: (True, ''))
    monkeypatch.setattr(mod.health, 'check_google', lambda: [{'check': 'GA4 sign-in', 'ok': True, 'detail': ''}])
    mod.ran = []
    monkeypatch.setattr(mod, 'run', lambda cmd, **k: mod.ran.append([str(c) for c in cmd]))
    return mod


def test_signed_in_says_why_nothing_opens(init, capsys):
    assert init.google_state()[0] == 'ready'
    init.google_signin()
    assert not init.ran and 'no browser window opens' in capsys.readouterr().out


def test_new_computer_opens_the_sign_in(init, monkeypatch):
    monkeypatch.setattr(init.health, 'check_google',
                        lambda: [{'check': 'GA4 sign-in', 'ok': False, 'detail': 'missing adc.json'}])
    state, text = init.google_state()
    assert state == 'needed' and 'missing adc.json' in text
    init.google_signin()
    assert 'hotel_seo_tools.google_auth' in init.ran[0]


def test_missing_ads_permission_needs_sign_in_but_a_switched_off_api_does_not(init, monkeypatch):
    monkeypatch.setattr(init.health, 'check_google',
                        lambda: [{'check': 'Google Business Profile', 'ok': False, 'detail': 'reviews: disabled'}])
    assert init.google_state()[0] == 'ready'
    monkeypatch.setattr(keywords, 'configured', lambda: (False, 'no Ads permission'))
    assert init.google_state()[0] == 'needed'


@pytest.fixture
def steps(init, monkeypatch):
    """The install steps that ran, in a computer without a client file."""
    done = []
    for name in ('install_librecrawl', 'install_pdf_chromium', 'setup_desktop', 'google_signin'):
        monkeypatch.setattr(init, name, lambda *a, _n=name, **k: done.append(_n))
    monkeypatch.setattr(init, 'find_uv', lambda: 'uv')
    monkeypatch.setattr(init, 'final_check', lambda *a, **k: True)
    monkeypatch.setattr(init.paths, '_client_secret', lambda: init.paths.GOOGLE_DIR / 'client_secret.json')
    init.paths.CLIENT_SECRET.unlink()
    return done


def _main(init, monkeypatch, *args):
    monkeypatch.setattr('sys.argv', ['init.py', *map(str, args)])
    with pytest.raises(SystemExit) as e:
        init.main()
    return e.value.code


def test_nothing_is_installed_without_the_client_file(init, steps, monkeypatch):
    code = _main(init, monkeypatch)
    assert 'SETUP STOPPED' in code and 'missing' in code
    assert 'metahotels.m@gmail.com' in code and 'drive.google.com' in code and '--client-file' in code
    assert not steps and not init.paths.HOME.exists() and not init.paths.GOOGLE_DIR.exists()


@pytest.mark.parametrize('text, why', [
    ('not json', 'not a JSON'), ('[]', 'desktop app'), ('{"web": {}}', 'desktop app'),
    (CLIENT.replace('metahotels-analytics', 'other'), 'another Google project')])
def test_wrong_client_file_is_refused(init, steps, monkeypatch, tmp_path, text, why):
    f = tmp_path / 'download.json'
    f.write_text(text, encoding='utf-8')
    code = _main(init, monkeypatch, '--client-file', f)
    assert why in code and 'hush' not in code and not steps and not init.paths.GOOGLE_DIR.exists()


def test_client_file_is_saved_then_setup_runs(init, steps, monkeypatch, tmp_path, capsys):
    f = tmp_path / 'client_secret (1).json'
    f.write_text(CLIENT, encoding='utf-8')
    assert _main(init, monkeypatch, '--client-file', f) == 0
    assert json.loads((init.paths.GOOGLE_DIR / 'client_secret.json').read_text(encoding='utf-8')) == json.loads(CLIENT)
    assert len(steps) == 4 and 'hush' not in capsys.readouterr().out
    steps.clear()
    assert _main(init, monkeypatch) == 0 and len(steps) == 4         # next time it is already there


def test_install_run_ends_with_the_google_line(init, monkeypatch, capsys):
    for name in ('install_librecrawl', 'install_pdf_chromium', 'setup_desktop'):
        monkeypatch.setattr(init, name, lambda *a, **k: None)
    monkeypatch.setattr(init, 'find_uv', lambda: 'uv')
    monkeypatch.setattr(init, 'final_check', lambda *a, **k: True)
    monkeypatch.setattr('sys.argv', ['init.py', '--skip-google'])
    with pytest.raises(SystemExit) as e:
        init.main()
    assert e.value.code == 0 and '\nGOOGLE SIGN-IN: already signed in' in capsys.readouterr().out


def test_the_folder_link_is_everywhere_a_new_user_looks(init, monkeypatch):
    url = init.paths.CLIENT_FILE_FOLDER
    init.paths.CLIENT_SECRET.unlink()
    row = next(r for r in init.health.run(google=False)['checks'] if r['check'] == 'OAuth client file')
    assert not row['ok'] and url in row['fix']                       # init --check and health_check
    for f in (PLUGIN / 'skills' / 'hotel-seo-lite' / 'references' / 'init.md', PLUGIN / 'README.md'):
        assert url in f.read_text(encoding='utf-8')


def test_versions_match():
    market = json.loads((PLUGIN.parents[1] / '.claude-plugin' / 'marketplace.json').read_text(encoding='utf-8'))
    found = {
        'marketplace.json': next(p['version'] for p in market['plugins'] if p['name'] == 'hotel-seo-lite'),
        'plugin.json': json.loads((PLUGIN / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))['version'],
        'pyproject.toml': re.search(r'^version = "(.+)"', (PLUGIN / 'server' / 'pyproject.toml').read_text(
            encoding='utf-8'), re.M).group(1)}
    assert set(found.values()) == {__version__}, found
