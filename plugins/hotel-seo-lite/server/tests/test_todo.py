import json


def test_ticks_survive_a_rebuild_and_results_tick_by_themselves(tmp_path, monkeypatch):
    from hotel_seo_tools import todo
    f = tmp_path / 'todo.json'
    monkeypatch.setattr(todo, 'file_of', lambda d: f)
    monkeypatch.setattr(todo.group, 'load', lambda d: {'hotels': []})
    tasks = [{'id': 'chrome:c1:i1', 'group': 'headings', 'kind': 'chrome', 'title': 'fix H1', 'detail': '',
              'auto_done': False},
             {'id': 'verify:c1', 'group': 'headings', 'kind': 'verify', 'title': 'check', 'detail': '',
              'auto_done': False}]
    monkeypatch.setattr(todo, '_tasks', lambda d: [dict(t) for t in tasks])
    monkeypatch.setattr(todo, '_label', lambda n: n.title())
    assert todo.sync('x.com')['open'] == 2
    todo.tick('x.com', 'chrome:c1:i1')
    tasks[1]['auto_done'] = True                       # the change was verified live
    data = todo.sync('x.com')
    by = {t['id']: t for t in data['tasks']}
    assert by['chrome:c1:i1']['done'] and by['chrome:c1:i1']['by'] == 'user'
    assert by['verify:c1']['done'] and by['verify:c1']['by'] == 'check'
    assert data['open'] == 0
    assert json.loads(f.read_text(encoding='utf-8'))['open'] == 0
