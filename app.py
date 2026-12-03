"""Python Practice Lab server.

Serves the practice page and one API endpoint that asks Claude for a brand-new
exercise or project. Your Anthropic API key stays on this server.

Settings (environment variables):
    ANTHROPIC_API_KEY   required for Claude-written exercises
    MODEL               Claude model ID (default: claude-sonnet-5-5)
    PER_IP_HOURLY       new exercises one visitor can request per hour (default: 30)
    DAILY_LIMIT         new exercises for the whole site per day (default: 500)
"""

import json
import os
import re
import threading
import time
from collections import defaultdict, deque

from flask import Flask, jsonify, request, send_from_directory

from prompts import CHAPTERS, LEVELS, SYSTEM, build_prompt

MODEL = os.environ.get('MODEL', 'claude-sonnet-5-5')
PER_IP_HOURLY = int(os.environ.get('PER_IP_HOURLY', '30'))
DAILY_LIMIT = int(os.environ.get('DAILY_LIMIT', '500'))
API_KEY = os.environ.get('ANTHROPIC_API_KEY', '').strip()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=None)

client = None
if API_KEY:
    import anthropic
    client = anthropic.Anthropic(api_key=API_KEY, timeout=90)


# ---------- simple rate limits (kept in memory; run a single worker) ----------
_lock = threading.Lock()
_ip_hits = defaultdict(deque)
_day = {'date': None, 'count': 0}


def _client_ip():
    forwarded = request.headers.get('X-Forwarded-For', '')
    return forwarded.split(',')[0].strip() or request.remote_addr or 'unknown'


def _allow(ip):
    """Return None if the request is allowed, or a message saying why not."""
    now = time.time()
    today = time.strftime('%Y-%m-%d', time.gmtime(now))
    with _lock:
        if _day['date'] != today:
            _day['date'], _day['count'] = today, 0
        if _day['count'] >= DAILY_LIMIT:
            return 'The site has reached its daily limit of new exercises.'
        hits = _ip_hits[ip]
        while hits and now - hits[0] > 3600:
            hits.popleft()
        if len(hits) >= PER_IP_HOURLY:
            return 'You have reached the hourly limit of new exercises.'
        hits.append(now)
        _day['count'] += 1
    return None


# ---------- helpers ----------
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


# ---------- routes ----------
@app.get('/')
def index():
    return send_from_directory(BASE_DIR, 'index.html')


@app.get('/library.json')
def library():
    """The practice library: workbook projects, drills and project packs."""
    return send_from_directory(BASE_DIR, 'library.json', max_age=3600)


@app.get('/api/health')
def health():
    return jsonify(ok=True, ai=client is not None)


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

    reason = _allow(_client_ip())
    if reason:
        return jsonify(error=reason), 429

    level = body.get('level', 'any')
    if level not in ('any',) + LEVELS:
        level = 'any'

    prompt = build_prompt(kind, chapter, limit, _clean_recent(body.get('recent')), level)
    try:
        message = client.messages.create(
            model=MODEL,
            max_tokens=6000 if kind == 'pj' else 3000,
            system=SYSTEM,
            messages=[{'role': 'user', 'content': prompt}],
        )
        text = ''.join(block.text for block in message.content if block.type == 'text')
        return jsonify(_clean_result(_extract_json(text), kind == 'ex'))
    except (ValueError, json.JSONDecodeError):
        return jsonify(error='Claude returned something unexpected. Try again.'), 502
    except Exception as err:  # network or API errors
        app.logger.warning('Claude API error: %s', err)
        status = getattr(err, 'status_code', None)
        if status == 429:
            return jsonify(error='Claude is busy right now.'), 429
        return jsonify(error='Could not reach Claude. Try again.'), 502


if __name__ == '__main__':
    app.run(debug=True, port=int(os.environ.get('PORT', '5000')))
