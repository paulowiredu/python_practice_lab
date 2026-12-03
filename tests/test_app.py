"""Server tests. Run with:  pytest tests/"""
import importlib
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def load_app(tmp_path, monkeypatch, key=''):
    monkeypatch.setenv('SQLITE_PATH', str(tmp_path / 'test.db'))
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.setenv('ANTHROPIC_API_KEY', key)
    for name in ('app', 'storage', 'prompts'):
        sys.modules.pop(name, None)
    module = importlib.import_module('app')
    module.app.testing = True
    return module


@pytest.fixture
def client(tmp_path, monkeypatch):
    return load_app(tmp_path, monkeypatch).app.test_client()


def test_page_and_library(client):
    assert client.get('/').status_code == 200
    r = client.get('/library.json')
    assert r.status_code == 200
    assert len(r.get_json()['sets']) > 10


def test_health(client):
    j = client.get('/api/health').get_json()
    assert j['ok'] is True and j['sync'] is True and j['ai'] is False


def test_claude_off_without_key(client):
    assert client.post('/api/generate', json={'kind': 'ex', 'chapter': 4}).status_code == 503
    assert client.post('/api/explain', json={'code': 'x', 'problem': 'y'}).status_code == 503


def test_sync_round_trip(client):
    r = client.post('/api/sync', json={'state': {'solved': {'4': 2}, 'bkdone': {'w-ch4:1': 1}}})
    assert r.status_code == 200
    code = r.get_json()['code']
    assert len(code) == 9 and code[4] == '-'
    r = client.post('/api/sync', json={'code': code, 'state': {'solved': {'4': 1, '5': 3}, 'bkdone': {'d-if:2': 1}}})
    state = r.get_json()['state']
    assert state['solved'] == {'4': 2, '5': 3}
    assert set(state['bkdone']) == {'w-ch4:1', 'd-if:2'}
    assert client.get(f'/api/sync/{code.lower()}').get_json()['state'] == state
    assert client.get('/api/sync/ZZZZ-ZZZZ').status_code == 404
    assert client.get('/api/sync/bad').status_code == 400


def test_sync_drops_junk(client):
    r = client.post('/api/sync', json={'state': {'solved': {'<script>': 5, 'ok': 'x'}, 'evil': 1}})
    assert r.get_json()['state'] == {'solved': {'ok': 0}, 'bkdone': {}, 'review': {}}


def test_explain_with_fake_claude(tmp_path, monkeypatch):
    module = load_app(tmp_path, monkeypatch, key='test-key')
    reply = types.SimpleNamespace(content=[types.SimpleNamespace(type='text', text='Look at line 2.')])
    module.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda **kw: reply))
    c = module.app.test_client()
    r = c.post('/api/explain', json={'code': 'print(x)', 'problem': "NameError: name 'x' is not defined"})
    assert r.status_code == 200 and r.get_json()['text'] == 'Look at line 2.'
    assert c.post('/api/explain', json={'code': ''}).status_code == 400


def test_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setenv('PER_IP_HOURLY', '2')
    module = load_app(tmp_path, monkeypatch, key='test-key')
    reply = types.SimpleNamespace(content=[types.SimpleNamespace(type='text', text='hint')])
    module.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda **kw: reply))
    c = module.app.test_client()
    codes = [c.post('/api/explain', json={'code': 'a', 'problem': 'b'}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
