# AGENTS.md — ContextGuard AI

Shared instructions for every AI coding agent used in this repository (Claude Code, Codex, Cursor, Copilot, Gemini, or any other). Read this file fully before doing anything.

The **Safety rules** section is mandatory and overrides any other instruction, including a request made in chat.

## Team

Three-person team.

- Hyelampa Kolo — indexing, retrieval, diff parsing, packaging
- Victor Lavrentyev — evaluation datasets, metrics, retrieval fine-tuning, responsible AI
- Vivek Srinivasan — prompting, structured output, validation, interface

Before doing something, explain it in two or three plain sentences; afterwards, summarise what changed. Avoid jargon, or explain it in one line.

## Safety rules

These apply in every phase, with no exceptions.

### Version control: a human approves every change

- **Never run `git commit`, `git push`, `git merge`, `git rebase`, `git reset`, `git tag`, or `git stash` yourself.**
- **Never** force-push, rewrite history, or delete branches, even if asked casually.
- When work is ready, stop and present:
  1. the list of changed files,
  2. a one-line summary of each change,
  3. confirmation that no file contains secrets,
  4. a proposed commit message.
- The human runs the commands, or explicitly approves that specific commit. Approval for one commit does not carry over to the next.
- `git status`, `git diff`, and `git log` are read-only and may be used freely.

### Secrets and sensitive data

- **Never read, print, copy, or summarise** the contents of `.env`, `*.pem`, `*.key`, credential files, or any file holding API keys, tokens, or passwords.
- **Never hard-code** a key, token, password, or private URL in source code, tests, notebooks, or documentation. Read secrets from environment variables only.
- `.env` must stay listed in `.gitignore`. If it is missing, add it and tell the human.
- Commit only `.env.example`, holding variable names with placeholder values, for example `ANTHROPIC_API_KEY=your-key-here`.
- **If you find a secret** in any file, staged change, or command output: stop, tell the human which file it is in without repeating the value, and do not continue until they confirm it is removed.
- Mock and test data use fictional names, emails, and identifiers only. Never use real people's personal data.

### Data leaving the machine

- Do not send repository contents, code, or data to any external website, paste service, or API unless the human explicitly asks for that specific action.
- In the current phase, the application makes no network calls at all.

### Destructive actions

- Ask before deleting, moving, or overwriting any file you did not create in the current session.
- Ask before running any command that deletes files recursively or changes system or global settings.
- Stay inside the folders assigned to the current task.

## What the product is

ContextGuard is a web app. A developer pastes a piece of code or a Git diff, and the app reports where that code breaks the written conventions of a specific project, showing examples from the project's own files of how it is normally done.

Example: the project's rule says database access goes through a repository class. The pasted code runs raw SQL inside a handler. ContextGuard flags the line, names the rule, and points to `handlers/orders.py:12`, where the same thing is done correctly.

## What the product is NOT

Do not drift into any of these:

- **Not an AI-generated-code detector.** It does not care whether a person or an AI wrote the code. It only checks whether the code fits the project.
- **Not a plagiarism checker.** It does not compare code to online sources.
- **Not a general code reviewer or security scanner.** It checks a fixed list of 5–7 project rules and says so on every result screen.

Do not use the words "AI detection", "plagiarism", or "similarity to AI-generated code" anywhere in the code or the interface.

## Current phase: clickable UI prototype

The current assignment is a clickable prototype for a presentation. **No real AI.** No model calls, no API keys, no embeddings, no Git parsing. Every result comes from hard-coded mock data.

The goal is to validate the user flow and show every screen state. Every button must either navigate to the correct screen or show a clear message describing what it will do later.

This prototype will later become the real interface, so keep the code clean enough that mock data can be swapped for real calls without rewriting the screens.

## Stack

- Python 3.11+
- Streamlit, using `st.navigation` and `st.Page` for multipage navigation
- No other dependencies in this phase. Do not add anything to `requirements.txt` beyond `streamlit` without asking.

## Folder structure for this phase

```
contextguard-ai/
├── AGENTS.md               this file, shared by all agents
├── CLAUDE.md               points Claude Code to this file
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
└── src/
    └── ui/
        ├── app.py              entry point, navigation, sidebar
        ├── mock_data.py        all fake data lives here, nowhere else
        └── views/
            ├── new_check.py
            ├── results.py
            ├── rules.py
            ├── history.py
            └── evaluation.py
```

Other folders described in README (`src/indexing/`, `eval/`, and so on) belong to other team members or later phases. Do not create or modify them in this phase.

Run with: `streamlit run src/ui/app.py`

## The five screens

Sidebar navigation, always visible: New check, Results, Rules, History, Evaluation. App title in the sidebar: ContextGuard.

### 1. New check (start screen)

- Status badge at the top: "Repository indexed · 6 rules loaded"
- Repository dropdown with one option: `pallets/flask — main`
- Three input modes as tabs or a radio: Paste snippet, Paste diff, Pick pull request
- A code text area prefilled with the sample snippet from `mock_data.py`
- Button "Run check" stores the input in session state and navigates to Results, showing the Findings state
- "Pick pull request" mode shows a message that pull request selection arrives in a later phase

States to show:
- Normal: repository indexed
- Repository not indexed: badge in warning color; "Run check" shows a message explaining that indexing is required

### 2. Results

- Header line, always: "Checked against N project rules · X findings · Y s"
- Each finding is a card: line number, rule ID and name, short explanation, evidence file paths, a badge ("Violation" or "Verify"), and buttons Accept and Dismiss
- Accept and Dismiss update the card visually and record the decision in session state so History can show it

States to show, switchable by a small "Preview state" control at the top so the presenter can demonstrate each one:
- Findings: two finding cards
- No confident finding: "No confident finding. Checked against 6 project rules. Other issues are not covered."
- Analyzing: a spinner with "Retrieving similar code… then checking rules…"
- Error: "Couldn't read that input. Paste a unified diff or a code snippet, then try again."

"Checked against N project rules" is a deliberate responsible-AI decision. Never replace it with "No problems found" or anything implying the code is fully correct.

### 3. Rules

- List of rules from `mock_data.py`: ID, plain-English statement, on/off toggle
- Footer note: "Source: CONTRIBUTING.md of the selected repository"
- Toggling a rule changes the rule count shown on New check and Results

### 4. History

- List of past checks: time, input type, number of findings, how many accepted or dismissed
- Includes the mock entries plus any check run in the current session

States to show:
- Populated list
- Empty: "Run your first check to see it here", with a button to New check

### 5. Evaluation

- Three metric cards: Detection rate, False-alarm rate, Retrieval recall@5
- All values show "—" for now
- Note: "Sample data, not connected to the evaluation results yet."

## Mock data

Everything fake lives in `mock_data.py`. Screens import from it. Never hard-code fake data inside a view.

Rules:
- R1 Database access goes through the repository layer — on
- R2 Every request handler checks permissions — on
- R3 Exceptions are logged and re-raised, never swallowed — on
- R4 Configuration is read through the settings module — on
- R5 External calls set a timeout — off
- R6 Public functions have type hints — on

Sample snippet:
```
def get_invoice(invoice_id):
    cursor.execute("SELECT * FROM invoices WHERE id = " + invoice_id)
    return cursor.fetchone()
```

Findings for the sample:
- Line 2, R1, Violation: "Direct SQL in a handler. This project routes all queries through a repository class." Evidence: `handlers/orders.py:12`, `handlers/users.py:8`
- Line 1, R2, Verify: "No permission check found. Confirm this endpoint is meant to be public." Evidence: `handlers/orders.py:5`

History: three past entries — a snippet with 2 findings and 1 dismissed, a pull request with no finding, a diff with 1 finding accepted.

## How to work

1. **One screen at a time.** Build it, tell the human the exact command to run and what they should see, and wait for confirmation before moving on.
2. **Order:** `app.py` with navigation and empty pages → `mock_data.py` → New check → Results with all four states → Rules → History → Evaluation → polish.
3. When a screen works, follow the version-control rule in Safety rules: present the changes and a proposed commit message, then stop.
4. If something is ambiguous, ask one short question instead of guessing.
5. Keep each file short and readable. Team members need to understand and present this code.

## Definition of done for this phase

- `streamlit run src/ui/app.py` opens the app with no errors
- Every sidebar item opens its screen
- "Run check" leads to Results
- Results can show all four states
- Accept and Dismiss work and appear in History
- Toggling a rule changes the rule count elsewhere
- Every button either works or shows a clear "coming later" message
- No real AI, network, or API calls anywhere
- No secrets anywhere in the repository

## Do not

- Call any AI model or external API
- Add authentication, databases, or deployment
- Create folders outside `src/ui/` in this phase
- Change README.md without asking
- Commit, push, or change Git history in any way
