"""Python Practice Lab server.

Serves the practice page and the practice library, and gives the page three
Claude-powered or stored features. Your Anthropic API key stays on this server.

    GET  /                  the practice page
    GET  /library.json      the practice library
    GET  /api/health        what this server can do
    POST /api/generate      a brand-new exercise or project from Claude
    POST /api/explain       "Explain my error": a hint from Claude, never the answer
    POST /api/sync          save progress under a sync code (creates one if needed)
    GET  /api/sync/<code>   load progress saved under a sync code
    POST /api/auth/start    email a 6-digit sign-in code and link
    POST /api/auth/verify   sign in with the code (or the link's token)
    POST /api/auth/logout   sign out this device
    GET  /api/me            who is signed in, with their saved progress
    POST /api/me/progress   save progress to the signed-in account

Settings (environment variables):
    ANTHROPIC_API_KEY   required for the Claude features
    MODEL               Claude model ID (default: claude-sonnet-5-5)
    PER_IP_HOURLY       Claude requests one visitor can make per hour (default: 30)
    DAILY_LIMIT         Claude requests for the whole site per day (default: 500)
    DATABASE_URL        PostgreSQL URL for accounts, sync codes and limits that survive restarts
    BREVO_API_KEY       turns on email sign-in through Brevo (free: 300 emails a day)
    RESEND_API_KEY      or through Resend instead
    EMAIL_FROM          the address sign-in emails come from (verified with your email service)
    EMAIL_FROM_NAME     the sender name (default: Python Practice Lab)
    SITE_URL            your site's address, used in sign-in links (default: worked out from the request)
    SQLITE_PATH         SQLite file used when DATABASE_URL is not set (default: practice_lab.db)
"""

import hashlib
import json
import os
import re
import secrets
import time
import urllib.request

from flask import Flask, jsonify, request, send_from_directory

import storage
from prompts import CHAPTERS, LEVELS, SYSTEM, build_explain_prompt, build_prompt

MODEL = os.environ.get('MODEL', 'claude-sonnet-5-5')
PER_IP_HOURLY = int(os.environ.get('PER_IP_HOURLY', '30'))
DAILY_LIMIT = int(os.environ.get('DAILY_LIMIT', '500'))
SYNC_PER_IP_HOURLY = 240
API_KEY = os.environ.get('ANTHROPIC_API_KEY', '').strip()
BREVO_API_KEY = os.environ.get('BREVO_API_KEY', '').strip()
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '').strip()
EMAIL_FROM = os.environ.get('EMAIL_FROM', '').strip()
EMAIL_FROM_NAME = os.environ.get('EMAIL_FROM_NAME', 'Python Practice Lab').strip()
SITE_URL = os.environ.get('SITE_URL', '').strip().rstrip('/')
EMAIL_DAILY_LIMIT = int(os.environ.get('EMAIL_DAILY_LIMIT', '250'))
EMAIL_ON = bool(EMAIL_FROM and (BREVO_API_KEY or RESEND_API_KEY))
CODE_MINUTES = 15

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=None)

try:  # gzip/brotli responses: the 740 KB library travels as about 150 KB
    from flask_compress import Compress
    app.config['COMPRESS_MIMETYPES'] = ['text/html', 'application/json', 'text/css', 'application/javascript']
    Compress(app)
except ImportError:
    pass

client = None
if API_KEY:
    import anthropic
    client = anthropic.Anthropic(api_key=API_KEY, timeout=90)


# ---------- helpers ----------
def _client_ip():
    forwarded = request.headers.get('X-Forwarded-For', '')
    return forwarded.split(',')[0].strip() or request.remote_addr or 'unknown'


def _claude_limit():
    """Shared limit for every Claude call (new exercises and explanations)."""
    return storage.allow('claude:' + _client_ip(), PER_IP_HOURLY, DAILY_LIMIT)


def _ask_claude(prompt, max_tokens, system=SYSTEM):
    message = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{'role': 'user', 'content': prompt}],
    )
    return ''.join(block.text for block in message.content if block.type == 'text')


def _claude_error(err):
    app.logger.warning('Claude API error: %s', err)
    if getattr(err, 'status_code', None) == 429:
        return jsonify(error='Claude is busy right now.'), 429
    return jsonify(error='Could not reach Claude. Try again.'), 502


def _extract_json(text):
    """Pull the JSON object out of Claude's reply."""
    text = text.strip()
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find('{'), text.rfind('}')
        if start == -1 or end <= start:
            raise
        return json.loads(text[start:end + 1])


def _clean_recent(value):
    if not isinstance(value, list):
        return []
    titles = [str(t)[:90].replace('\n', ' ') for t in value if str(t).strip()]
    return titles[-25:]


def _clean_result(data, is_ex):
    if not isinstance(data, dict):
        raise ValueError('reply was not an object')
    result = {
        'title': str(data.get('title', ''))[:90],
        'level': str(data.get('level', 'Core'))[:20],
        'prompt': str(data.get('prompt', ''))[:3000],
        'starter': str(data.get('starter', '') or '')[:8000],
        'solution': str(data.get('solution', ''))[:12000],
        'stdin': str(data.get('stdin', '') or '')[:2000],
        'hint': str(data.get('hint', '') or '')[:500],
        # Workbook-style fields: scenario, requirements, sample output, practice.
        'scenario': str(data.get('scenario', '') or '')[:1000],
        'sample_output': str(data.get('sample_output', '') or '')[:4000],
    }
    practice = data.get('practice', '')
    if isinstance(practice, list):
        practice = ', '.join(str(p) for p in practice)
    result['practice'] = str(practice or '')[:300]
    if isinstance(data.get('requirements'), list):
        result['requirements'] = [str(r)[:400] for r in data['requirements'][:10] if str(r).strip()]
    if not is_ex and isinstance(data.get('steps'), list):
        result['steps'] = [str(s)[:400] for s in data['steps'][:8]]
    has_task = result['prompt'] or result['scenario']
    if not result['title'] or not has_task or len(result['solution'].strip()) < 10:
        raise ValueError('reply was missing fields')
    return result


def _int_in(value, low, high, default):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if low <= number <= high else default


# ---------- sync helpers ----------
CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'   # no 0/O or 1/I mix-ups
CODE_RE = re.compile(r'^[A-Z2-9]{4}-[A-Z2-9]{4}$')
KEY_RE = re.compile(r'^[\w.:\-/]{1,60}$')


def _new_code():
    raw = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return f'{raw[:4]}-{raw[4:]}'


def _clean_state(state):
    """Keep only well-formed progress fields, so stored data stays small and safe."""
    if not isinstance(state, dict):
        return {'solved': {}, 'bkdone': {}, 'review': {}}
    solved = {k: _int_in(v, 0, 100000, 0) for k, v in (state.get('solved') or {}).items()
              if isinstance(k, str) and KEY_RE.match(k)}
    bkdone = {k: 1 for k, v in (state.get('bkdone') or {}).items() if isinstance(k, str) and KEY_RE.match(k) and v}
    review = {}
    for k, v in (state.get('review') or {}).items():
        if isinstance(k, str) and KEY_RE.match(k) and isinstance(v, dict) and isinstance(v.get('set'), str):
            review[k] = {'set': v['set'][:40], 'idx': _int_in(v.get('idx'), 0, 100000, 0),
                         't': str(v.get('t', ''))[:120], 'at': float(v.get('at') or 0)}
    return {'solved': dict(list(solved.items())[:500]), 'bkdone': dict(list(bkdone.items())[:5000]),
            'review': dict(list(review.items())[:1000]), 'hist': _clean_hist(state.get('hist'))}


HIST_KEEP = 30


def _clean_hist(hist):
    """Recent Exercises/Projects history: each entry keeps the exercise, the code written and whether it was solved."""
    out = {'ex': [], 'pj': []}
    if not isinstance(hist, dict):
        return out
    for mode in out:
        for h in (hist.get(mode) or [])[-HIST_KEEP:] if isinstance(hist.get(mode), list) else []:
            if not (isinstance(h, dict) and isinstance(h.get('hid'), str) and KEY_RE.match(h['hid'])):
                continue
            e = h.get('e')
            if not (isinstance(e, dict) and isinstance(e.get('t'), str) and isinstance(e.get('s'), str)):
                continue
            try:
                if len(json.dumps(e)) > 20000:
                    continue
            except (TypeError, ValueError):
                continue
            code = h.get('code')
            out[mode].append({'hid': h['hid'], 'e': e, 'code': None if code is None else str(code)[:8000],
                              'solved': bool(h.get('solved')), 'at': _num(h.get('at')), 'c': _num(h.get('c'))})
    return out


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _merge(old, new):
    merged = {'solved': dict(old.get('solved', {})), 'bkdone': dict(old.get('bkdone', {})),
              'review': dict(old.get('review', {}))}
    for k, v in new['solved'].items():
        merged['solved'][k] = max(v, merged['solved'].get(k, 0))
    merged['bkdone'].update(new['bkdone'])
    for k, v in new['review'].items():
        merged['review'].setdefault(k, v)
    for k in list(merged['review']):
        if k in merged['bkdone']:
            del merged['review'][k]
    hist = _clean_hist(old.get('hist'))
    for mode, entries in new.get('hist', {}).items():
        mine = {h['hid']: h for h in hist[mode]}
        for h in entries:
            have = mine.get(h['hid'])
            if have is None:
                hist[mode].append(h)
                mine[h['hid']] = h
                continue
            have['solved'] = have['solved'] or h['solved']
            if h['at'] > have['at'] and h['code'] is not None:
                have['code'], have['at'] = h['code'], h['at']
        hist[mode] = sorted(hist[mode], key=lambda x: x['c'] or x['at'])[-HIST_KEEP:]
    merged['hist'] = hist
    return merged


# ---------- routes ----------
@app.get('/')
def index():
    return send_from_directory(BASE_DIR, 'index.html')


@app.get('/library.json')
def library():
    """The practice library: workbook projects, drills, project packs and Python docs exercises."""
    return send_from_directory(BASE_DIR, 'library.json', max_age=3600)


@app.get('/api/health')
def health():
    return jsonify(ok=True, ai=client is not None, sync=True, email_login=EMAIL_ON, storage=storage.backend())


@app.post('/api/generate')
def generate():
    if client is None:
        return jsonify(error='Claude is not set up on this server.'), 503

    body = request.get_json(silent=True) or {}
    kind = body.get('kind')
    if kind not in ('ex', 'pj'):
        return jsonify(error='kind must be "ex" or "pj"'), 400
    try:
        limit = int(body.get('limit', 6))
        chapter = int(body.get('chapter', limit))
    except (TypeError, ValueError):
        return jsonify(error='chapter and limit must be numbers'), 400
    if limit not in CHAPTERS or chapter not in CHAPTERS:
        return jsonify(error='chapter and limit must be 2 to 11'), 400
    if kind == 'ex':
        limit = chapter

    level = body.get('level', 'any')
    if level not in ('any',) + LEVELS:
        level = 'any'

    reason = _claude_limit()
    if reason:
        return jsonify(error=reason), 429

    prompt = build_prompt(kind, chapter, limit, _clean_recent(body.get('recent')), level)
    try:
        text = _ask_claude(prompt, 6000 if kind == 'pj' else 3000)
        return jsonify(_clean_result(_extract_json(text), kind == 'ex'))
    except (ValueError, json.JSONDecodeError):
        return jsonify(error='Claude returned something unexpected. Try again.'), 502
    except Exception as err:  # network or API errors
        return _claude_error(err)


@app.post('/api/explain')
def explain():
    if client is None:
        return jsonify(error='Claude is not set up on this server.'), 503
    body = request.get_json(silent=True) or {}
    code = str(body.get('code', ''))[:6000]
    problem = str(body.get('problem', ''))[:2000]
    if not code.strip() or not problem.strip():
        return jsonify(error='Send your code and what went wrong.'), 400

    reason = _claude_limit()
    if reason:
        return jsonify(error=reason), 429

    prompt = build_explain_prompt(
        task=str(body.get('task', ''))[:2500],
        code=code,
        problem=problem,
        output=str(body.get('output', ''))[:2000],
        solution=str(body.get('solution', ''))[:6000],
        chapter=_int_in(body.get('chapter'), 2, 11, 6),
    )
    try:
        text = _ask_claude(prompt, 600, system='You are a patient, encouraging Python tutor for beginners.')
        return jsonify(text=text.strip()[:3000])
    except Exception as err:
        return _claude_error(err)


@app.post('/api/sync')
def sync_save():
    reason = storage.allow('sync:' + _client_ip(), SYNC_PER_IP_HOURLY)
    if reason:
        return jsonify(error=reason), 429
    body = request.get_json(silent=True) or {}
    if len(request.get_data() or b'') > 1_500_000:
        return jsonify(error='Progress is too large to sync.'), 413
    state = _clean_state(body.get('state'))
    code = body.get('code')
    if code:
        code = str(code).upper()
        if not CODE_RE.match(code):
            return jsonify(error='That sync code is not valid.'), 400
        old = storage.get_state(code)
        if old is None:
            return jsonify(error='That sync code was not found.'), 404
        merged = state if body.get('replace') else _merge(old, state)
    else:
        code = _new_code()
        while storage.get_state(code) is not None:
            code = _new_code()
        merged = state
    storage.put_state(code, merged)
    return jsonify(code=code, state=merged)


@app.get('/api/sync/<code>')
def sync_load(code):
    reason = storage.allow('sync:' + _client_ip(), SYNC_PER_IP_HOURLY)
    if reason:
        return jsonify(error=reason), 429
    code = code.upper()
    if not CODE_RE.match(code):
        return jsonify(error='That sync code is not valid.'), 400
    state = storage.get_state(code)
    if state is None:
        return jsonify(error='That sync code was not found.'), 404
    return jsonify(code=code, state=state)


# ---------- email sign-in ----------
EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$')


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _site_base():
    if SITE_URL:
        return SITE_URL
    proto = request.headers.get('X-Forwarded-Proto', request.scheme)
    return f"{proto}://{request.host}"


def send_email(to, subject, text, html):
    """Send one email through Brevo or Resend over HTTPS (SMTP ports are blocked on Render's free plan)."""
    if BREVO_API_KEY:
        url = 'https://api.brevo.com/v3/smtp/email'
        body = {'sender': {'name': EMAIL_FROM_NAME, 'email': EMAIL_FROM}, 'to': [{'email': to}],
                'subject': subject, 'textContent': text, 'htmlContent': html}
        headers = {'api-key': BREVO_API_KEY}
    else:
        url = 'https://api.resend.com/emails'
        body = {'from': f'{EMAIL_FROM_NAME} <{EMAIL_FROM}>', 'to': [to], 'subject': subject, 'text': text, 'html': html}
        headers = {'Authorization': f'Bearer {RESEND_API_KEY}'}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method='POST',
                                 headers={**headers, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status >= 300:
            raise RuntimeError(f'email service answered {resp.status}')


def _signin_email(code, link):
    text = (f"Your Python Practice Lab sign-in code is {code}\n\n"
            f"Or open this link to sign in: {link}\n\n"
            f"The code works for {CODE_MINUTES} minutes. If you didn't ask for it, you can ignore this email.")
    html = f"""<div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;padding:24px;color:#0a0a0a">
<p style="font-size:18px;font-weight:bold;margin:0 0 12px">Python Practice Lab</p>
<p>Your sign-in code is:</p>
<p style="font-size:34px;font-weight:bold;letter-spacing:6px;margin:8px 0 18px;font-family:monospace">{code}</p>
<p><a href="{link}" style="display:inline-block;background:#00a86b;color:#04140d;padding:12px 20px;border-radius:10px;text-decoration:none;font-weight:bold">Sign in to Python Practice Lab</a></p>
<p style="color:#555;font-size:13px">The code works for {CODE_MINUTES} minutes. If you didn't ask for it, you can ignore this email.</p></div>"""
    return text, html


def _start_session(email):
    token = secrets.token_urlsafe(32)
    storage.create_session(_hash(token), email)
    storage.delete_login(email)
    state = storage.get_state('u:' + email) or {'solved': {}, 'bkdone': {}, 'review': {}}
    return jsonify(session=token, email=email, state=state)


def _current_email():
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return None
    token = auth[7:].strip()
    return storage.session_email(_hash(token)) if 20 <= len(token) <= 100 else None


@app.post('/api/auth/start')
def auth_start():
    if not EMAIL_ON:
        return jsonify(error='Email sign-in is not set up on this server.'), 503
    body = request.get_json(silent=True) or {}
    email = str(body.get('email', '')).strip().lower()[:254]
    if not EMAIL_RE.match(email):
        return jsonify(error='Please enter a valid email address.'), 400
    reason = (storage.allow('mailip:' + _client_ip(), 10) or storage.allow('mail:' + email, 5)
              or storage.allow('mail:all', 10_000, EMAIL_DAILY_LIMIT))
    if reason:
        return jsonify(error='Too many codes were requested. Please wait a while and try again.'), 429
    code = f'{secrets.randbelow(1_000_000):06d}'
    token = secrets.token_urlsafe(24)
    storage.save_login(email, _hash(email + ':' + code), _hash(token), time.time() + CODE_MINUTES * 60)
    text, html = _signin_email(code, f'{_site_base()}/?login={token}')
    try:
        send_email(email, f'Your sign-in code: {code}', text, html)
    except Exception as err:
        app.logger.warning('Email send failed: %s', err)
        return jsonify(error='We could not send the email. Please try again in a minute.'), 502
    return jsonify(ok=True)


@app.post('/api/auth/verify')
def auth_verify():
    reason = storage.allow('verify:' + _client_ip(), 30)
    if reason:
        return jsonify(error='Too many tries. Please wait a while and try again.'), 429
    body = request.get_json(silent=True) or {}
    token = str(body.get('token', '')).strip()
    if token:
        found = storage.login_by_token(_hash(token)[:64])
        if not found or found[1] < time.time():
            return jsonify(error='That sign-in link has expired or was already used. Ask for a new code.'), 400
        return _start_session(found[0])
    email = str(body.get('email', '')).strip().lower()[:254]
    code = re.sub(r'\D', '', str(body.get('code', '')))[:6]
    row = storage.get_login(email) if EMAIL_RE.match(email) else None
    if not row or row[1] < time.time():
        return jsonify(error='That code has expired. Ask for a new one.'), 400
    if row[2] >= 5:
        return jsonify(error='Too many wrong codes. Ask for a new one.'), 400
    if not secrets.compare_digest(row[0], _hash(email + ':' + code)):
        storage.bump_attempts(email)
        return jsonify(error='That code is not right. Check the email and try again.'), 400
    return _start_session(email)


@app.post('/api/auth/logout')
def auth_logout():
    auth = request.headers.get('Authorization', '')
    if auth.startswith('Bearer '):
        storage.delete_session(_hash(auth[7:].strip()))
    return jsonify(ok=True)


@app.get('/api/me')
def me():
    email = _current_email()
    if not email:
        return jsonify(error='Please sign in again.'), 401
    return jsonify(email=email, state=storage.get_state('u:' + email) or {'solved': {}, 'bkdone': {}, 'review': {}})


@app.post('/api/me/progress')
def me_progress():
    email = _current_email()
    if not email:
        return jsonify(error='Please sign in again.'), 401
    reason = storage.allow('sync:' + _client_ip(), SYNC_PER_IP_HOURLY)
    if reason:
        return jsonify(error=reason), 429
    if len(request.get_data() or b'') > 1_500_000:
        return jsonify(error='Progress is too large to save.'), 413
    body = request.get_json(silent=True) or {}
    state = _clean_state(body.get('state'))
    old = storage.get_state('u:' + email)
    merged = state if (body.get('replace') or old is None) else _merge(old, state)
    storage.put_state('u:' + email, merged)
    return jsonify(email=email, state=merged)


if __name__ == '__main__':
    app.run(debug=True, port=int(os.environ.get('PORT', '5000')))
