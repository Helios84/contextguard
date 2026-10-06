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

The current assignment is a clickable UI prototype, demonstrated live during a presentation. Its purpose is to validate the user workflow and expose missing states before implementation.

**No AI and no backend in this phase.** No model calls, no API keys, no embeddings, no Git parsing, no server. Every result comes from hard-coded mock data inside the frontend.

The prototype must show **every function the team plans to build**, including Should Have and Could Have items, so the presentation demonstrates the full intended product. Every button and control must either navigate to the correct screen or state, or show a clear message describing the intended action.

This prototype will later become the real interface. Keep all mock data in one module so it can later be replaced by calls to a Python backend without rewriting the screens.

## Planned functionality shown in the prototype

| Function | Priority | Where it appears |
|---|---|---|
| Analyze a pasted snippet or Git diff against the project rules | Must Have | New check |
| Retrieve and show the project files that demonstrate the accepted pattern | Must Have | Evidence inside each finding |
| Report findings per line, or "No confident finding" instead of guessing | Must Have | Results |
| Explain each finding in plain language, citing the rule and evidence | Should Have | Finding card |
| Recommend a verification step before accepting the code | Could Have | "Suggested check" inside each finding |
| Accept or dismiss each finding, logged for evaluation | Supporting | Finding card, History |
| Show which rules are checked, taken from the repository's contributing guide | Supporting | Rules |
| Show quality metrics once evaluation runs | Supporting | Evaluation |

## Stack

- React with JavaScript (not TypeScript), created with Vite
- React Router for navigation between screens
- Plain CSS in a few files; no UI component library, no Tailwind, unless the human approves it
- Vitest with React Testing Library for tests
- Node.js 22 LTS recommended (Vite needs at least 20.19)
- No backend, no database, no network requests in this phase

Ask before adding any other npm package.

## Folder structure for this phase

```
contextguard-ai/
├── AGENTS.md               this file, shared by all agents
├── CLAUDE.md               points Claude Code to this file
├── README.md
├── .gitignore
├── .env.example
└── web/                    the frontend, the only folder changed in this phase
    ├── package.json
    ├── index.html
    ├── vite.config.js
    └── src/
        ├── main.jsx
        ├── App.jsx             layout, sidebar, routes
        ├── styles.css
        ├── data/
        │   └── mockData.js     all fake data lives here, nowhere else
        ├── state/
        │   └── AppState.jsx    shared state: rules, history, decisions, demo toggles
        ├── components/         small reusable pieces: FindingCard, Badge, EmptyState
        └── pages/
            ├── NewCheck.jsx
            ├── Results.jsx
            ├── Rules.jsx
            ├── History.jsx
            └── Evaluation.jsx
```

Python folders described in README (`src/`, `eval/`, `rules/`) belong to other team members and later phases. Do not create or modify them in this phase.

Run with:
```
cd web
npm install
npm run dev
```

## The five screens

A sidebar is always visible with: New check, Results, Rules, History, Evaluation. Product name at the top of the sidebar: ContextGuard. The selected item is highlighted.

### 1. New check (start screen)

- Status badge: "Repository indexed · N rules loaded", where N is the number of enabled rules
- Repository dropdown with one option: `demo-org/invoice-service — main`
- Three input modes as tabs: Paste snippet, Paste diff, Pick pull request
- A code text area prefilled with the sample snippet from `mockData.js`; the diff tab is prefilled with a sample diff
- Button "Run check": saves the input to shared state, adds an entry to History, and navigates to Results in the Findings state
- "Pick pull request" tab: a short list of fictional pull requests; choosing one shows a message that pull request selection arrives in a later phase
- A small demo control "Simulate: repository not indexed"

States to show:
- Normal: repository indexed
- Repository not indexed: badge in warning style; "Run check" shows an explanation that indexing is required, instead of navigating
- Empty input: "Run check" with an empty text area shows an inline message asking for code

### 2. Results

- Header line, always: "Checked against N project rules · X findings · Y s"
- Each finding is a card with: line number; rule ID and name; badge "Violation" or "Verify"; plain-language explanation; evidence as file paths with line numbers; a "Suggested check" line; buttons Accept and Dismiss
- Clicking an evidence path shows a message that opening the repository file arrives in a later phase
- Accept and Dismiss change the card's appearance immediately and record the decision in shared state, so History shows it
- A small "Preview state" control lets the presenter switch between the four states

States to show:
- Findings: two finding cards
- No confident finding: "No confident finding. Checked against N project rules. Other issues are not covered."
- Analyzing: a loading indicator with "Retrieving similar code… then checking rules…"
- Error: "Couldn't read that input. Paste a unified diff or a code snippet, then try again."
- Opened directly with no check run yet: an invitation to run a check, with a button to New check

"Checked against N project rules" is a deliberate responsible-AI decision. Never replace it with "No problems found" or anything implying the code is fully correct.

### 3. Rules

- List of rules from `mockData.js`: ID, plain-English statement, on/off toggle
- Footer note: "Source: CONTRIBUTING.md of the selected repository"
- Toggling a rule changes the rule count on New check and in the Results header

### 4. History

- List of past checks, newest first: time, input type, number of findings, accepted and dismissed counts
- Includes mock entries plus every check run in the current session
- A small demo button "Clear history"

States to show:
- Populated list
- Empty: "Run your first check to see it here", with a button to New check

### 5. Evaluation

- Three metric cards: Detection rate, False-alarm rate, Retrieval recall@5, all showing "—"
- Note: "Sample data, not connected to the evaluation results yet."
- A small summary of the session so far: how many findings were accepted and dismissed. This is real, computed from shared state, and previews the dismissal-rate signal used for responsible-AI monitoring.

## Mock data

Everything fake lives in `web/src/data/mockData.js`. Pages and components import from it. Never hard-code fake data inside a page.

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
- Line 2, R1, Violation: "Direct SQL in a handler. This project routes all queries through a repository class." Evidence: `handlers/orders.py:12`, `handlers/users.py:8`. Suggested check: "Move the query into an InvoiceRepository method and call it from the handler."
- Line 1, R2, Verify: "No permission check found. Confirm this endpoint is meant to be public." Evidence: `handlers/orders.py:5`. Suggested check: "Confirm with the endpoint owner, or add the permission decorator used in other handlers."

History: three past entries — a snippet with 2 findings and 1 dismissed, a pull request with no finding, a diff with 1 finding accepted.

Fictional pull requests for the picker: three entries with made-up numbers and titles.

## Design

Calm, professional, readable on a projector.
- Light theme, neutral greys, one accent color
- Generous spacing, a readable sans-serif font, monospace for code
- Status colors used only for meaning: red for Violation, amber for Verify and warnings, green for success
- The layout works in a normal laptop browser window; mobile is not required

## How to work

1. Work one screen at a time unless the human explicitly authorises a full build in one session.
2. Verify your own work: run the tests and the build before reporting.
3. When work is ready, follow the version-control rule in Safety rules: present the changes and a proposed commit message, then stop.
4. If something is ambiguous, ask one short question instead of guessing.
5. Keep each file short and readable. Team members need to understand and present this code.

## Definition of done for this phase

- `npm run dev` inside `web/` opens the app with no errors in the browser console
- `npm run build` and `npm test` both succeed
- Every sidebar item opens its screen
- "Run check" leads to Results and adds a History entry
- Results can show all four states, plus the "no check yet" state
- Accept and Dismiss work and appear in History and on Evaluation
- Toggling a rule changes the rule count everywhere it appears
- Every button either works or shows a clear "coming later" message
- No AI, network, or API calls anywhere
- No secrets anywhere in the repository

## Do not

- Call any AI model or external API, or add a backend
- Add authentication, databases, or deployment
- Create or modify files outside `web/` in this phase, except `.gitignore`, `.env.example`, and the README sections the human approves
- Modify anything in `documents/`
- Commit, push, or change Git history in any way
