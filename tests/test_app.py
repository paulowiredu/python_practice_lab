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
    assert r.get_json()['state'] == {'solved': {'ok': 0}, 'bkdone': {}, 'review': {}, 'hist': {'ex': [], 'pj': []}}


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


def load_mail_app(tmp_path, monkeypatch):
    monkeypatch.setenv('BREVO_API_KEY', 'test')
    monkeypatch.setenv('EMAIL_FROM', 'lab@example.com')
    module = load_app(tmp_path, monkeypatch)
    sent = []
    module.send_email = lambda to, subject, text, html: sent.append((to, subject, text))
    return module, module.app.test_client(), sent


def test_email_off_without_settings(client):
    assert client.get('/api/health').get_json()['email_login'] is False
    assert client.post('/api/auth/start', json={'email': 'a@b.com'}).status_code == 503


def test_email_sign_in_with_code(tmp_path, monkeypatch):
    module, c, sent = load_mail_app(tmp_path, monkeypatch)
    assert c.get('/api/health').get_json()['email_login'] is True
    assert c.post('/api/auth/start', json={'email': 'not-an-email'}).status_code == 400
    assert c.post('/api/auth/start', json={'email': 'Ama@Example.com'}).status_code == 200
    to, subject, text = sent[-1]
    code = subject.split()[-1]
    assert to == 'ama@example.com' and len(code) == 6 and '/?login=' in text
    bad = '000000' if code != '000000' else '111111'
    assert c.post('/api/auth/verify', json={'email': 'ama@example.com', 'code': bad}).status_code == 400
    r = c.post('/api/auth/verify', json={'email': 'ama@example.com', 'code': code})
    assert r.status_code == 200
    session = r.get_json()['session']
    # the code can't be used twice
    assert c.post('/api/auth/verify', json={'email': 'ama@example.com', 'code': code}).status_code == 400
    h = {'Authorization': 'Bearer ' + session}
    assert c.get('/api/me').status_code == 401
    assert c.get('/api/me', headers=h).get_json()['email'] == 'ama@example.com'
    c.post('/api/me/progress', headers=h, json={'state': {'solved': {'4': 2}, 'bkdone': {'t-ch2-1': 1}}})
    c.post('/api/me/progress', headers=h, json={'state': {'solved': {'5': 1}, 'bkdone': {'t-ch2-2': 1}}})
    state = c.get('/api/me', headers=h).get_json()['state']
    assert state['solved'] == {'4': 2, '5': 1} and set(state['bkdone']) == {'t-ch2-1', 't-ch2-2'}
    c.post('/api/auth/logout', headers=h)
    assert c.get('/api/me', headers=h).status_code == 401


def test_email_sign_in_with_link_and_lockout(tmp_path, monkeypatch):
    module, c, sent = load_mail_app(tmp_path, monkeypatch)
    c.post('/api/auth/start', json={'email': 'kofi@example.com'})
    token = sent[-1][2].split('/?login=')[1].split()[0]
    r = c.post('/api/auth/verify', json={'token': token})
    assert r.status_code == 200 and r.get_json()['email'] == 'kofi@example.com'
    assert c.post('/api/auth/verify', json={'token': token}).status_code == 400
    c.post('/api/auth/start', json={'email': 'kofi@example.com'})
    code = sent[-1][1].split()[-1]
    wrong = '%06d' % ((int(code) + 1) % 1_000_000)
    for _ in range(5):
        c.post('/api/auth/verify', json={'email': 'kofi@example.com', 'code': wrong})
    assert c.post('/api/auth/verify', json={'email': 'kofi@example.com', 'code': code}).status_code == 400


def test_history_sync(client):
    e = {'t': 'Order total', 's': 'print(1)', 'tag': 'Ch 2'}
    r = client.post('/api/sync', json={'state': {'hist': {'ex': [{'hid': 'a1', 'e': e, 'code': 'x = 1', 'solved': False, 'at': 1, 'c': 1}]}}})
    code = r.get_json()['code']
    r = client.post('/api/sync', json={'code': code, 'state': {'hist': {'ex': [
        {'hid': 'a1', 'e': e, 'code': 'x = 2', 'solved': True, 'at': 5, 'c': 1},
        {'hid': 'b2', 'e': dict(e, t='Fuel cost'), 'code': None, 'solved': False, 'at': 3, 'c': 3},
        {'hid': '<bad>', 'e': e}, {'hid': 'c3', 'e': {'t': 'no solution'}}]}}})
    ex = r.get_json()['state']['hist']['ex']
    assert [h['hid'] for h in ex] == ['a1', 'b2']
    assert ex[0]['solved'] is True and ex[0]['code'] == 'x = 2'
    assert client.get(f'/api/sync/{code}').get_json()['state']['hist']['pj'] == []
