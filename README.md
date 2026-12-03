# Python Practice Lab

Unlimited Python exercises and projects for every chapter of *Python Crash Course*.
New exercises are written by Claude and limited to the chapters you've studied.
Your code runs right in the browser.

```
app.py            Flask server: serves the page and the /api/generate endpoint
prompts.py        The instructions sent to Claude (chapters, rules, themes)
index.html        The whole practice page
library.json      The practice library: 702 workbook projects, drills, project packs and Python docs exercises
render.yaml       One-click setup for Render
```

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

The limits are kept in memory, so keep the start command at **one worker**
(`--workers 1 --threads 8`). They reset when the server restarts.

## Run it on your computer

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your-key   # Windows: set ANTHROPIC_API_KEY=your-key
python app.py
```

Then open http://localhost:5000.
