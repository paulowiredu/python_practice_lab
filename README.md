# Python Practice Lab

Unlimited Python exercises and projects for every chapter of *Python Crash Course*.
New exercises are written by Claude and limited to the chapters you've studied.
Your code runs right in the browser.

```
app.py                 Flask server: the page, the library, and the /api endpoints
prompts.py             The instructions sent to Claude (new exercises, "Explain my error")
storage.py             Sync codes and rate limits (PostgreSQL if DATABASE_URL is set, else SQLite)
index.html             The whole practice page
library.json           909 items: topic exercises, workbook projects, drills, project packs and Python docs exercises
render.yaml            One-click setup for Render
scripts/check_library.py   Runs every solution in the library and checks it
tests/                 Server tests (pytest)
.github/workflows/     tests.yml runs the checks on every push; keepalive.yml keeps the site awake
```

## Features

- **Topic exercises**: 207 short exercises covering every section of chapters 2–11, in book order.
- **Live input**: when your program calls `input()`, type the answer right in the output box, like a terminal.
- **Debugger**: step forward and back through your code, see every variable change, the call stack and return values, set breakpoints, and watch expressions.
- **Playground**: free coding with several files (main.py, helper modules, data files), open from your device and download.
- **Editor tools**: autocomplete, find and replace, go to line, comment lines, text size, light or dark theme, and a live syntax check.
- **Code editor** with line numbers, Python colors, auto-indent and bracket matching. The line with an error is highlighted.
- **Symbol bar** on phones: Tab, `:`, `( )`, `[ ]`, `{ }`, quotes and `=` one tap away.
- **Explain my error**: after an error or a wrong answer, Claude gives a hint about what went wrong, without giving away the answer.
- **Email sign-in**: enter your email, get a 6-digit code (or a link), and your progress is saved to your account on every device.
- **Light and dark mode**: the moon/sun button switches between automatic, light and dark.
- **Sync across devices**: turn on sync to get a code such as `K7QM-2XPA`, then enter it on your other devices.
- **History**: the Exercises and Projects tabs keep your last 40 of each, with your code and a ✓ for solved ones. Go back with ← → or the list; it syncs with your account.
- **Review mistakes**: exercises you got wrong are collected in their own list until you solve them.
- **Search and filters**: search the whole library, show only unsolved exercises, and jump to the next unsolved one.
- **Stronger checking**: several test inputs for some exercises, required code (for example "use a for loop"), banned shortcuts, and a warning when the answer is typed in instead of worked out.
- **Faster loading**: Python starts loading in the background, and the server compresses its responses.

## How it works

- The **Practice library** tab loads `library.json`: workbook projects for chapters 2–6, practice drills (lists, for loops, if statements, dictionaries, plus chapters 7–11) and project packs (list projects plus chapters 6–11). Every item has a tested solution, and **Check my answer** compares your output with the solution's.

- The page calls `/api/generate` with only a few settings: exercise or project, the chapter, how far you've studied, and recent titles. The server builds the prompt itself, so nobody can use your API key for anything else.
- Before showing an exercise, the page test-runs the solution. If it crashes, the page asks for another one.
- Without an API key, or once a limit is reached, the page switches to its 102 built-in templates on its own.

## Deploy on Render

1. Put this folder in a GitHub repository.
2. Get an API key at https://console.anthropic.com (Settings → API Keys). Set a monthly spend limit there too.
3. In Render, choose **New → Blueprint**, pick the repository, and Render will read `render.yaml`.
4. When it asks for `ANTHROPIC_API_KEY`, paste your key. Never commit the key to GitHub.
5. Deploy. Open the URL, tap **New exercise**, and check that it says "New from Claude".

## Settings (environment variables)

| Variable | Default | What it does |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Needed for Claude-written exercises |
| `MODEL` | `claude-sonnet-5-5` | Use `claude-haiku-5-5` to spend less |
| `PER_IP_HOURLY` | `30` | New exercises one visitor can get per hour |
| `DAILY_LIMIT` | `500` | New exercises for the whole site per day |

| `DATABASE_URL` | none | PostgreSQL URL. Keeps sync codes and limits through restarts |
| `SQLITE_PATH` | `practice_lab.db` | SQLite file used when there is no `DATABASE_URL` |

## Email sign-in

Sign-in codes are sent through an email service's web API, because Render's free plan blocks the normal email (SMTP) ports.

1. Make a free account at [brevo.com](https://www.brevo.com) (300 emails a day).
2. In Brevo, add and verify the address the emails will come from (**Senders, domains & dedicated IPs → Senders**).
3. Create an API key (**SMTP & API → API keys**).
4. In Render, add these environment variables, then save and deploy:
   - `BREVO_API_KEY`: the key
   - `EMAIL_FROM`: the verified sender address
   - `SITE_URL`: your site address, e.g. `https://python-practice-lab.onrender.com`
5. Open `/api/health`. It should show `"email_login": true`.

Prefer Resend? Set `RESEND_API_KEY` instead of `BREVO_API_KEY` (Resend needs a verified domain).
Accounts are stored in your database, so set `DATABASE_URL` too.

## Hosting tips

- **Sync needs a database on Render.** The free web service wipes its disk on every restart and deploy,
  so without `DATABASE_URL` sync codes are lost. In Render choose **New → PostgreSQL** (a free one
  works to start), copy its **Internal Database URL**, and paste it as `DATABASE_URL` on the web service.
  Free Render databases expire after a while; a paid one ($6+/month) does not.
- **Slow first visit:** free sites sleep after 15 minutes without visitors. Either upgrade the web service
  to the Starter plan, or use the keep-alive workflow: in GitHub go to **Settings → Secrets and variables →
  Actions → Variables**, add `SITE_URL` (for example `https://python-practice-lab.onrender.com`), and the
  workflow pings the site every 14 minutes. Free plans have a monthly hour limit, so check your usage.
- **Your own domain:** in Render open the service → **Settings → Custom Domains**, add the domain, then
  add the DNS record Render shows you at your domain registrar. HTTPS is set up for you.

## Checks

GitHub runs these on every push (see the **Actions** tab). Run them yourself before pushing:

```bash
pip install pytest
python scripts/check_library.py
pytest tests/
```

## Run it on your computer

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your-key   # Windows: set ANTHROPIC_API_KEY=your-key
python app.py
```

Then open http://localhost:5000.
