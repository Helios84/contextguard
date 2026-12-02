# ContextGuard AI

[![tests](https://github.com/Helios84/contextguard/actions/workflows/tests.yml/badge.svg)](https://github.com/Helios84/contextguard/actions/workflows/tests.yml)

ContextGuard checks a code snippet, a Git diff or a GitHub pull request against 5 written conventions of one open-source project, [Polar](https://github.com/polarsource/polar), and shows Polar's own code as evidence for every finding. Each check retrieves similar Polar code from a local index, makes one Claude call with the rules and that code, and keeps a finding only if it cites a real rule and real project lines; otherwise the result is "No confident finding". It is not a general code reviewer or a security scanner.

Method, dataset, results and limitations: **[docs/evaluation.md](docs/evaluation.md)**. Final run of 2026-11-30 on 73 labelled cases: 98.6% of violations detected, 14.0% false alarms, F1 95.7%, 2.31 s per check (median), $0.0165 per check. Hosted demo with saved results: [contextguard-ai-six.vercel.app](https://contextguard-ai-six.vercel.app).

**Contents:** [Requirements](#requirements) · [Install from scratch](#install-from-scratch) · [Secrets](#secrets) · [Run](#run) · [Use](#use) · [Reproduce the evaluation](#reproduce-the-evaluation) · [Tests](#tests) · [Hosted demo](#hosted-demo) · [Troubleshooting](#troubleshooting) · [Project structure and license](#project-structure-and-license)

## Requirements

| | |
|---|---|
| OS | Windows 11 (developed and tested there). The tests also run on Linux in CI. |
| Python | 3.14, 64-bit. Polar's code uses 3.14-only syntax, which Python's built-in `ast` must parse. On Windows, install it from python.org with the `py` launcher. |
| Node.js | 22 LTS, version 22.12 or newer (required by Vite 8). |
| Git | In `PATH`. The backend reads the Polar clone's commit with `git rev-parse HEAD` before every check. |
| Disk | About 3 GB: Python packages 1.2 GB (mostly PyTorch), Polar clone 0.7 GB, web packages 0.14 GB, embedding model 0.1 GB, index 26 MB. |
| Time | About 30 minutes the first time: package installs 5–10 min, Polar clone a few minutes, index build 9–10 min on the CPU. |
| API key | An Anthropic API key, for checks only. Installing, building the index, the tests and demo mode need no key. |

## Install from scratch

Commands are for Windows PowerShell. Where bash (macOS, Linux, Git Bash) differs, the bash version is in a comment. Run every command from the project folder unless a step says otherwise.

**1. Clone this repository.**

```powershell
git clone https://github.com/Helios84/contextguard.git
cd contextguard
```

**2. Create and activate a Python 3.14 virtual environment.**

```powershell
py -3.14 -m venv .venv          # bash: python3.14 -m venv .venv
.venv\Scripts\Activate.ps1      # bash: source .venv/bin/activate
```

If PowerShell says that running scripts is disabled, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` (this window only) and activate again. Every later `python` command assumes the environment is active.

**3. Install the Python packages.** Install the CPU-only build of PyTorch first, as CI does. Otherwise, on Linux, pip picks a build with several GB of GPU libraries.

```powershell
python -m pip install --upgrade pip
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r backend/requirements.txt
```

**4. Install the web packages** from the lock file.

```powershell
cd web
npm ci
cd ..
```

**5. Clone Polar at the pinned commit**, next to this project at `../polar` (a download of about 560 MB). Its files are only read; nothing in the clone is installed or run. To keep it elsewhere, set `CONTEXTGUARD_POLAR_PATH` in `.env` (see [Secrets](#secrets)).

```powershell
git clone https://github.com/polarsource/polar.git ../polar
git -C ../polar checkout 6a6202a32bc33c7ef9c2c360fc850c5d5df9b3d4
```

Git then reports a "detached HEAD". That is expected.

**6. Download the embedding model** `ibm-granite/granite-embedding-small-english-r2` at its pinned revision (99 MB, into `data/models/`). This is the only indexing step that uses the network.

```powershell
python -m backend.indexing.download --repo polar
```

**7. Build the index** (offline, on the CPU, about 9–10 minutes: 528.6 s and 572.1 s in two builds). It writes `data/index/polar/` and ends with a summary that should read `1117 indexed, 0 skipped` and `11301` chunks.

```powershell
python -m backend.indexing.build --repo polar
```

**8. Validate the setup** (read-only). The first command checks `config.json`, `rules.json`, that the clone is at the pinned commit and that every rule's example exists. It must end with `Result: PASS - 5 rules checked, 0 failed`. The second is an offline search that should list 5 Polar code locations.

```powershell
python -m backend.validate_config --repo polar
python -m backend.indexing.search --repo polar --query "select(Order)" -k 5
```

## Secrets

```powershell
Copy-Item .env.example .env     # bash: cp .env.example .env
```

Then edit `.env` in the project root:

| Variable | Needed for | Value |
|---|---|---|
| `ANTHROPIC_API_KEY` | every check and the paid evaluation | your Anthropic API key |
| `ANTHROPIC_MODEL` | the same | already `claude-sonnet-5-5`, the model of the evaluation |
| `GITHUB_TOKEN` | optional, the Pick pull request tab | Raises GitHub's limit from 60 to 5,000 requests per hour. Create a fine-grained token (GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens) with **Repository access: Public repositories (read-only)** and no other permissions. |
| `CONTEXTGUARD_POLAR_PATH` | optional | the Polar clone's path, if it is not `../polar` |

`.env` is in `.gitignore`: never commit it. Only the Python backend reads the key and the token. They are never logged, never sent to the browser, and must never go into a `VITE_*` variable, because Vite builds those into the public website.

## Run

**1. Switch the web app to live mode** (once). Create `web/.env.development.local` containing one line, `VITE_BACKEND_MODE=live`. The file holds no secret and is gitignored. In Windows PowerShell, write it as plain ASCII: `echo ... >` adds a byte-order mark or writes UTF-16, and Vite then ignores the file.

```powershell
Set-Content -Path web\.env.development.local -Value "VITE_BACKEND_MODE=live" -Encoding ascii
# bash: echo "VITE_BACKEND_MODE=live" > web/.env.development.local
```

**2. Start the backend** in a first terminal, from the project folder, with the virtual environment active. It loads the rules, the embedding model and the index, prints `polar: 5 rules, index ready, 11,301 chunks`, then `Serving on http://127.0.0.1:8000`. It listens on this computer only.

```powershell
python -m backend.api
```

**3. Start the web app** in a second terminal:

```powershell
cd web
npm run dev
```

**4. Open http://localhost:5173.** The status in the top bar tells the mode:

- **Backend connected**: live mode, real checks.
- **Demo · saved results**: demo mode, because `web/.env.development.local` is missing or unreadable. Restart `npm run dev` after creating or changing it.
- **Backend not reachable**: live mode, but the backend is not running.

## Use

The New check page has three tabs. **Load sample** fills in an example; **Run check** (or Ctrl+Enter) runs the check.

- **Paste snippet:** Python code, up to 400 lines and 20,000 bytes.
- **Paste diff:** a unified diff, such as `git diff` output. Only the added lines of Python files inside Polar's indexed scope (`server/polar/`, without tests and migrations) are checked; other files are listed as not checked.
- **Pick pull request:** the 20 most recent pull requests of `polarsource/polar`, open and recently closed, with a search. The backend reads them from the GitHub REST API with GET requests only; the browser never calls GitHub. Picking one shows which files a check covers, and the check then runs like a pasted diff. Pull requests over 400 lines or 20,000 bytes in scope are not checked. The index is Polar at the pinned commit, while a pull request changes today's `main`, so every pull request result notes that its evidence can be older than the code.

A result lists each finding with its rule, the lines, an explanation and Polar code as evidence, or says "No confident finding". It always states that 5 rules were checked. Findings that failed validation are listed with the reason under "What Claude saw". In live mode, History keeps your checks in this browser.

The 5 rules come from Polar's own `server/AGENTS.md` and `CONTRIBUTING.md` and live in [`repos/polar/rules.json`](repos/polar/rules.json):

| ID | Rule |
|---|---|
| R1 | Database queries only in repository files |
| R2 | Imports at the top of the module |
| R3 | Service singletons are imported with a `_service` alias |
| R4 | Pass related ORM objects, not ids |
| R5 | Sessions come from dependency injection in endpoints |

**What a check costs.** Each check is one paid model call. In the evaluation, a check cost $0.0165 on average: 7,228 input and 208 output tokens at the `claude-sonnet-5-5` list price of $2 / $10 per million input / output tokens. A diff or pull request at the 400-line limit costs about $0.03. Reading from GitHub is free. Checked code is sent to the Anthropic API, so check only code you are allowed to share.

The same check runs from the command line (one paid call; add `--json` for JSON output):

```powershell
python -m backend.check eval/snippets/r1_violation.py --repo polar
```

## Reproduce the evaluation

This needs the setup above: the Polar clone at the pinned commit, the built index and, for the paid run only, the key in `.env`. The method is described in [docs/evaluation.md](docs/evaluation.md#6-reproducing-it).

**Free: rebuild the published data from the saved run.** No API call. Both commands overwrite committed files under `web/src/data/`; from the saved run they produce the same content.

```powershell
python -m eval.export_web --results eval/results/2026-11-30_2147.json --audit eval/results/2026-11-30_2147_audited.json
python -m eval.export_demo --results eval/results/2026-11-30_2147.json
```

The first writes the Evaluation page data (`evaluation.json` and `prices.json`). The second rebuilds the prompts of the 4 demo samples with your local clone and index, stops unless each one matches the SHA-256 that the run recorded, and writes `demo.json`.

**Free: dry run.** It builds all 411 prompts, retrieval included, and estimates the cost without calling the model. It prints about $7.22, because it counts 2 characters per token on purpose to stay above the real cost.

```powershell
python -m eval.run --repo polar --repeats 3 --no-path-hint --dry-run
```

**Paid: the run of 2026-11-30_2147.** This exact command made 411 calls: the `full` mode 3 times on all 73 cases, and the `rules_only`, `retrieval_only` and `reference_only` baselines once on the 64 snippet cases. It took about 17 minutes and cost $5.66 at list price. `--max-cost 10` stops the run if the real spend reaches $10.

```powershell
python -m eval.run --repo polar --repeats 3 --no-path-hint --max-cost 10
```

It writes `eval/results/<stamp>.json` and `.md` under a new date-and-time stamp and never overwrites an older file. Every finished call is also appended to `data/eval/<stamp>.jsonl`, so nothing paid for is lost if the run stops. Model answers vary between runs, so a rerun gives close but not identical numbers.

**Audit and publish a new run** (free; replace `<stamp>`):

```powershell
python -m eval.audit worksheet --results eval/results/<stamp>.json   # writes eval/audits/<stamp>.json
# a person grades every cited range in that file: correct, neutral or violating
python -m eval.audit summary --results eval/results/<stamp>.json     # writes eval/results/<stamp>_audited.json and .md
python -m eval.export_web --results eval/results/<stamp>.json --audit eval/results/<stamp>_audited.json
```

**Where the results are:**

| File | Contents |
|---|---|
| [`docs/evaluation.md`](docs/evaluation.md) | the write-up: method, dataset, scoring, results, limitations |
| [`eval/results/2026-11-30_2147.md`](eval/results/2026-11-30_2147.md) and `.json` | every number of the final run |
| [`eval/results/2026-11-30_2147_audited.md`](eval/results/2026-11-30_2147_audited.md) and `.json` | the evidence audit summary |
| [`eval/audits/2026-11-30_2147.json`](eval/audits/2026-11-30_2147.json) | one audit verdict per cited range |
| [`eval/cases/cases.json`](eval/cases/cases.json) | the 73 labelled cases |
| `data/eval/<stamp>.jsonl` | the per-call log of a run (gitignored) |

## Tests

```powershell
python -m pytest backend     # 310 passed, 1 skipped (about 15 s)
cd web
npm test                     # 111 passed (6 files, run in mock and live mode)
npm run build                # production build, always in demo mode
```

The backend tests use fake models, a fake GitHub and tiny fake repositories, so they need no API key, no network, no model download and no Polar clone. The skipped test is explained in [Troubleshooting](#troubleshooting). GitHub Actions runs both suites on every push ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)).

## Hosted demo

[contextguard-ai-six.vercel.app](https://contextguard-ai-six.vercel.app) is `npm run build` of `web/`, which is always demo mode. It shows the real setup (Polar at `6a6202a`, the 5 rules, the model of the evaluation) and invents nothing:

- The 4 samples (`r1_obvious`, `r4_obvious`, `clean_service` and the diff `diff_added_r1`) replay the answers the live system gave for exactly those inputs in the first full run of `2026-11-30_2147`.
- The Evaluation page shows that run.
- Other pasted code gets a message that only the samples have saved results, and the Pick pull request tab says it works in live mode only.
- Evidence links to the file on GitHub at the pinned commit, since no Polar code is stored in this repository.

There is deliberately no live backend behind it:

- A check needs the Anthropic API key, which stays on the backend and never reaches a website.
- Every check costs money and sends code to the Anthropic API.
- The backend has no login and listens on 127.0.0.1, for one person on one machine.

To run real checks, follow [Run](#run) on your own machine.

## Troubleshooting

| Symptom | Fix |
|---|---|
| A check fails with `ANTHROPIC_API_KEY is not set. Add it to .env (see .env.example).`; at start the backend prints `model: not configured`. | Create `.env` in the project root, not in `web/`, as in [Secrets](#secrets). Restart the backend. |
| `py -3.14` is not found, or the index build lists files as `skipped` with a syntax error. | An older Python is in use. Install Python 3.14 (64-bit), delete `.venv`, repeat install steps 2–3, then build the index again. |
| At start the backend prints `index NOT ready`, or a message that the embedding model is not in `data/models`. | Run install steps 6 and 7 (download, then build). If the message says the index was built for a different commit or model, build again. |
| `validate_config` reports `clone is at <commit>, but the pinned commit is 6a6202a…` or a missing clone path; the build or a check stops for the same reason. | Run `git -C ../polar checkout 6a6202a32bc33c7ef9c2c360fc850c5d5df9b3d4`. If the clone is elsewhere, set `CONTEXTGUARD_POLAR_PATH` in `.env`. Run `python -m backend.validate_config --repo polar` again. |
| The backend stops with `error while attempting to bind on address ('127.0.0.1', 8000)`. | Another program, often an earlier backend, holds port 8000. Find it with `Get-NetTCPConnection -LocalPort 8000 -State Listen` (bash: `lsof -i :8000`) and stop it. Keep port 8000: the web dev server forwards `/api` there. If port 5173 is busy, Vite takes the next one and prints its URL. |
| The top bar shows **Demo · saved results** when you want live mode. | `web/.env.development.local` is missing, misnamed or not plain text. Recreate it with the `Set-Content … -Encoding ascii` command from [Run](#run), then restart `npm run dev`. |
| Pick pull request says `The GitHub rate limit is used up.` | Without a token GitHub allows 60 requests per hour. Wait for the reset time shown, or add `GITHUB_TOKEN` to `.env` and restart the backend. |
| `python -m pytest backend` reports `1 skipped` on Windows. | Expected: `test_symlinks_are_not_followed` needs permission to create symbolic links, which Windows does not give by default. To run it, turn on Developer Mode (Settings → System → For developers) and run the tests again. |

## Project structure and license

```
backend/
  api/                FastAPI app, python -m backend.api (127.0.0.1 only)
  checking/           prompt, model call, output schema, validation, diff parsing
  github/             read-only GitHub client, pull request scope filter
  indexing/           model download, file walk, ast chunking, embeddings, FAISS index, search
  retrieval/          evidence blocks and the evidence quality filter
  tests/              pytest tests
  check.py            command-line check
  config.py           loads repos/<name>/config.json and rules.json
  validate_config.py  read-only check of the config, the rules and the clone
eval/
  cases/              the 73 labelled cases (cases.json and their files)
  snippets/           4 sample snippets for the command line
  results/            dated results files, never overwritten
  audits/             filled-in evidence audits
  run.py, audit.py    the evaluation runner and the evidence audit
  export_web.py       Evaluation page data; export_demo.py: demo mode data
docs/evaluation.md    method, dataset and results of the final evaluation
repos/polar/          config.json (clone path, pinned commit, scope, model) and rules.json (the 5 rules)
web/                  React + Vite interface, Vitest tests
data/                 gitignored: embedding model, index, logs, evaluation progress
```

Everything specific to Polar lives in `repos/polar/`; the code never names it, so another project means another folder there. `AGENTS.md` holds the working rules for the AI coding agents used on this project.

**License.** This project is MIT licensed, see [LICENSE](LICENSE).

- **Polar** is the evaluation target, under its Apache-2.0 license. No Polar source code is stored here: the rules, audits and demo data keep only file paths and line numbers. The 9 evaluation cases taken from Polar are read from your local clone at run time; the other cases are short snippets written in Polar's style.
- **The embedding model** `ibm-granite/granite-embedding-small-english-r2` is Apache-2.0. It is downloaded to `data/models/` and not stored here.

**Team.**

- Victor Lavrentyev ([Helios84](https://github.com/Helios84)): design and implementation of indexing, retrieval, validation, evaluation, backend API and web app.
- Hyelampa Kolo: visual design of the web interface.
- Vivek Srinivasan: team member.
