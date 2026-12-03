"""Check every exercise in library.json.

For each item it:
  * runs the solution (with its typed input and any data files), and with each extra test input
  * compares the output with the sample output, where the item has an exact one
  * makes sure the starter code is valid Python
  * makes sure the solution follows the item's own rules (required and banned code)

Run it before pushing:   python scripts/check_library.py
GitHub Actions runs it on every push (.github/workflows/tests.yml).
"""

import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP_RUN = re.compile(r'urlopen|urllib\.request|input\(\s*\)\s*$')


def norm(text):
    return '\n'.join(line.rstrip() for line in text.strip().splitlines())


def run(code, stdin, files):
    with tempfile.TemporaryDirectory() as d:
        for name, content in (files or {}).items():
            path = pathlib.Path(d, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        feed = stdin if stdin.endswith('\n') else stdin + '\n'   # an empty input = pressing Enter
        return subprocess.run([sys.executable, '-c', code], input=feed, capture_output=True,
                              text=True, cwd=d, timeout=30, env={**os.environ, 'PYTHONHASHSEED': '0'})


def check(where, item):
    problems = []
    try:
        if not item.get('broken_starter'):   # some starters are broken on purpose (fix-the-error tasks)
            compile(item.get('st') or '', 'starter', 'exec')
    except SyntaxError as err:
        problems.append(f'starter is not valid Python: {err}')
    sol = item.get('s', '')
    for pattern, label in item.get('needs') or []:
        if not re.search(pattern, sol, re.M):
            problems.append(f'solution does not use required {label}')
    for pattern, label in item.get('banned') or []:
        if re.search(pattern, sol, re.M):
            problems.append(f'solution uses banned {label}')
    if item.get('local') or 'urlopen' in sol:
        return where, problems, 'skipped run'
    inputs = [item.get('si', '')] + [t.get('si', '') for t in item.get('tests') or []]
    for stdin in inputs:
        try:
            r = run(sol, stdin, item.get('files'))
        except subprocess.TimeoutExpired:
            problems.append(f'solution timed out (input {stdin!r})')
            continue
        if r.returncode:
            last = (r.stderr.strip().splitlines() or ['?'])[-1]
            problems.append(f'solution crashed (input {stdin!r}): {last}')
        elif stdin == inputs[0] and item.get('exact') and item.get('so') and norm(r.stdout) != norm(item['so']):
            problems.append('output does not match the sample output')
    return where, problems, 'ran'


def main():
    lib = json.loads((ROOT / 'library.json').read_text())
    jobs = []
    for s in lib['sets']:
        for i, item in enumerate(s['items']):
            jobs.append((f"{s['id']} #{i + 1} {item.get('t', '')}", item))
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        results = list(pool.map(lambda j: check(*j), jobs))
    failed = [(w, p) for w, p, _ in results if p]
    skipped = sum(1 for _, _, how in results if how == 'skipped run')
    for where, problems in failed:
        for p in problems:
            print(f'FAIL  {where}: {p}')
    print(f'{len(jobs)} items checked, {skipped} not run (need your own computer or the internet), '
          f'{len(failed)} with problems')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
