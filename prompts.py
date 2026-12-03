"""Builds the instructions sent to Claude for each new exercise or project.

The prompt is built here on the server, from a few safe settings sent by the
page (chapter, how far the learner has studied, recent titles). The page can
never send its own prompt, so the API key can't be used for anything else.
"""

import random

CHAPTERS = {
    2: 'Variables & simple data types',
    3: 'Introducing lists',
    4: 'Working with lists',
    5: 'if statements',
    6: 'Dictionaries',
    7: 'User input & while loops',
    8: 'Functions',
    9: 'Classes',
    10: 'Files & exceptions',
    11: 'Testing your code',
}

CONCEPTS = {
    2: 'variables, string methods (title, upper, lower, strip, lstrip, rstrip, removeprefix, removesuffix), f-strings, integers, floats, arithmetic, underscores in numbers, multiple assignment, constants, comments',
    3: 'lists, indexing (including negative indexes), changing items, append, insert, del, pop, remove, sort, sorted, reverse, len',
    4: 'for loops, range(), min, max, sum, list comprehensions, slices, copying lists with [:], tuples',
    5: 'comparisons (==, !=, <, >, <=, >=), and, or, in, not in, booleans, if, if-else, if-elif-else, checking whether a list is empty',
    6: 'dictionaries, adding/changing/removing key-value pairs, get(), looping through items(), keys(), values(), sorted() keys, set() for unique values, nesting (lists of dictionaries, lists in dictionaries, dictionaries in dictionaries)',
    7: 'input(), int(), the modulo operator, while loops, flags, break, continue, while loops with lists and dictionaries',
    8: 'functions with def, docstrings, positional, keyword and default arguments, return values, passing lists and copies of lists, *args, **kwargs',
    9: 'classes, __init__, attributes, methods, default attribute values, inheritance, super(), instances as attributes, the random module (randint, choice)',
    10: 'pathlib Path, read_text(), write_text(), splitlines(), try-except-else, ZeroDivisionError, FileNotFoundError, ValueError, pass, json.dumps(), json.loads()',
    11: 'testing functions and classes with plain assert-based test functions (pytest style) that are called at the end of the script',
}

THEMES = [
    'a school library', 'a football team', 'a small farm', 'a coffee shop',
    'space exploration', 'a music playlist', 'a weather station', 'a bus route',
    'a video game', 'a bakery', 'a phone shop', 'a wedding guest list', 'a gym',
    'a market stall in Accra', 'a zoo', 'a recipe book', 'a movie night',
    'a science lab', 'a car rental office', 'a bookshop', 'a hiking club',
    'a data center cooling log', 'a family budget', 'a mobile money wallet',
    'a pet clinic', 'a clothing store', 'a chess tournament',
    'an airline check-in desk', 'a vegetable garden', 'a basketball league',
    'a school timetable', 'a train station', 'a cinema snack bar',
    'a charity fundraiser', 'a robot competition',
]

LEVELS = ('Warm-up', 'Core', 'Stretch')

# What each level means, the exercise solution length, and the project length.
LEVEL_INFO = {
    'Warm-up': ('a short, direct task that practices one idea', '3 to 12 lines', '30 to 60 lines'),
    'Core': ('a typical book-style exercise that combines two or three ideas', '8 to 25 lines', '40 to 120 lines'),
    'Stretch': ('a harder, multi-step task that combines several ideas and needs some planning',
                '20 to 40 lines', '100 to 180 lines'),
}

SYSTEM = (
    "You write Python practice material for beginners. "
    "You always reply with a single JSON object and nothing else."
)


def _rules(limit):
    """Return the things the learner hasn't studied yet, as strict rules."""
    bans = []
    if limit < 3:
        bans.append('no lists')
    if limit < 4:
        bans.append('no for loops and no range()')
    if limit < 5:
        bans.append('no if statements')
    if limit < 6:
        bans.append('no dictionaries and no sets')
    if limit < 7:
        bans.append('no input() and no while loops (put all data in variables)')
    if limit < 8:
        bans.append('no def, no lambda, no functions of your own')
    if limit < 9:
        bans.append('no classes and no import statements')
    elif limit < 10:
        bans.append('no try/except, no files, no json; the only import allowed is random')
    return bans


def build_prompt(kind, chapter, limit, recent, level='any'):
    """Build the user message for one exercise ('ex') or project ('pj').

    level is 'any' or one of LEVELS.
    """
    is_ex = kind == 'ex'
    allowed = '\n'.join(
        f"- Ch {n} ({CHAPTERS[n]}): {CONCEPTS[n]}" for n in CHAPTERS if n <= limit
    )
    later = ', '.join(CHAPTERS[n] for n in CHAPTERS if n > limit)
    bans = _rules(limit)

    if level not in LEVELS:
        level = random.choice(['Warm-up', 'Core', 'Core', 'Stretch']) if is_ex else 'Core'
    meaning, ex_length, project_length = LEVEL_INFO[level]
    theme = random.choice(THEMES)
    bug = is_ex and random.random() < 0.15

    if is_ex:
        focus = random.choice(CONCEPTS[chapter].split(', '))
        task = (f"Chapter: {chapter} ({CHAPTERS[chapter]}). "
                f"Main skill to practice: {focus}. Level: {level}, meaning {meaning}.")
    else:
        task = (f"Build a mini-project ({project_length} of solution code) that "
                "combines several skills from the chapters below in one small, "
                "realistic program.")
        level = 'Project'

    lines = [
        f"You write one Python practice {'exercise' if is_ex else 'mini-project'} "
        'for a learner working through "Python Crash Course" (3rd edition) by Eric Matthes.',
        '',
        task,
        f"Theme for the story and the data: {theme}.",
        '',
        'The learner has ONLY studied these chapters, so use nothing else:',
        allowed,
    ]
    if later:
        lines.append(f"They have NOT studied: {later}. Strict rules: {'; '.join(bans)}.")
    lines += [
        'Built-ins such as print, len, str, int, float, round, range, sorted, sum, '
        'min and max are fine within those limits.',
        '',
        'Requirements:',
        '- Plain, friendly English. Put the exact data values in the task so the learner can type them.',
        '- The code runs in Python 3.12 in a browser (Pyodide): standard library only, '
        'no network, no time.sleep, no infinite loops. It must finish in under a second and print its results.',
        '- If you use input(), "stdin" must hold one line per input() call, in order, '
        'and the program must stop after the last line.',
    ]
    if bug:
        lines.append('- Make this a "fix the bug" task: "starter" is code with one or two '
                     'realistic beginner bugs and "solution" is the fixed code. Describe the '
                     'symptom in the prompt, not the fix.')
    else:
        lines.append('- "starter" must be an empty string.')
    lines.append("- The solution follows the book's style: snake_case names, f-strings, "
                 'title() for names, 4-space indents, short comments only where they help.')
    lines.append(f'- The solution should be {ex_length} long.' if is_ex
                 else '- List 5 to 9 requirements.')
    if recent:
        lines.append(f"- Make it clearly different from these earlier ones: {'; '.join(recent)}.")

    count = '3 to 6' if is_ex else '5 to 9'
    lines += [
        '',
        'Write it like a workbook project: a short real-world scenario, then numbered '
        'requirements the learner can tick off one by one, then the output the finished '
        'program prints.',
        '',
        'Reply with only a JSON object with these keys:',
        f'{{"title": "short title", "level": "{level}", '
        '"scenario": "one or two sentences describing the real-world situation", '
        f'"requirements": ["{count} short, concrete steps, each starting with a verb, with the '
        'exact data values; code names in backticks"], '
        '"sample_output": "exactly what the solution prints", '
        '"practice": "comma-separated list of the Python concepts practiced", '
        '"starter": "", "solution": "complete runnable code", "stdin": "", '
        '"hint": "one short sentence"}',
    ]
    return '\n'.join(lines)


def build_explain_prompt(task, code, problem, output, solution, chapter):
    """Prompt for "Explain my error": a hint, never the answer."""
    numbered = '\n'.join(f'{i:>3} | {line}' for i, line in enumerate(code.split('\n'), start=1))
    parts = [
        'You are a patient Python tutor helping a beginner who is working through '
        f'"Python Crash Course" and has studied up to chapter {chapter}.',
        '',
        'Explain what went wrong in plain, friendly English, in at most 120 words. '
        'Point to the line number when you can. Then give ONE hint that helps them fix it themselves.',
        'Do NOT write out the corrected program and do NOT reveal the reference solution. '
        'You may show at most one short line of code to illustrate syntax.',
        'Plain text only, no markdown headings.',
        '',
        'TASK:', task,
        '',
        'THEIR CODE (with line numbers):', numbered,
        '',
        'WHAT HAPPENED:', problem,
    ]
    if output:
        parts += ['', 'THEIR OUTPUT:', output]
    parts += ['', 'REFERENCE SOLUTION (for your understanding only, never quote it):', solution]
    return '\n'.join(parts)
