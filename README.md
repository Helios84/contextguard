# ContextGuard AI

[![tests](https://github.com/Helios84/contextguard/actions/workflows/tests.yml/badge.svg)](https://github.com/Helios84/contextguard/actions/workflows/tests.yml)

Checks a code snippet, a Git diff or a GitHub pull request against the written conventions of one specific project, and shows code from that project as evidence for every finding.

Live demo, mock mode: [contextguard-ai-six.vercel.app](https://contextguard-ai-six.vercel.app). The hosted site never calls the backend or GitHub. It shows the real repository and rules, and for a few samples it replays the results the live system really gave in the evaluation run of 2026-11-30 (see [Mock mode](#mock-mode-the-hosted-demo)).

## The problem

Code can pass the compiler, the linter and the tests and still be wrong for the project it goes into. It may run a database query in a service where the project keeps queries in a repository layer, or import inside a function where the project wants imports at the top. Usually only a reviewer who knows the project catches this. ContextGuard checks code against a short list of rules taken from the project's own contributor guides, and every finding must point to real lines in that project.

What it is not:

- Not a general code reviewer. It checks 5 fixed rules, and every result says so.
- Not a security scanner.

## How it works

```mermaid
flowchart LR
    A["Snippet or diff"] --> B["Input check and diff parsing"]
    B --> C["Retrieve 30 similar chunks from the FAISS index"]
    C --> D["Evidence filter: drop chunks that break a rule, keep 5"]
    R["Reference examples from rules.json"] --> E
    D --> E["Prompt: 5 rules and numbered evidence blocks"]
    E --> F["One model call with a JSON schema"]
    F --> G["Validation: evidence or silence"]
    G --> H["Report: findings with evidence, or No confident finding"]
```

1. **Input.** A snippet, a unified diff, or a pull request whose diff the backend reads from GitHub (see [Pull request checks](#pull-request-checks)). Only the added lines of Python files in a diff are checked; other files are listed as not checked. The input limit is 20,000 bytes and 400 lines.
2. **Retrieval.** The input is embedded and the 30 most similar chunks of the target project are fetched from a FAISS index of its functions and classes. Chunks that match a rule's violation signals (simple regular expressions in `rules.json`) are dropped, because the project has legacy code that breaks its own rules. The first 5 that pass are kept.
3. **Prompt.** The 5 rules, curated reference examples from `rules.json` and the retrieved chunks go into one prompt as numbered evidence blocks.
4. **Model call.** One call to the Anthropic API returns findings in a fixed JSON schema. There are no tools, no loops and no retries.
5. **Validation.** A finding is kept only if it names a real rule, quotes lines that are really in the input, and cites an evidence block that was in the prompt, with a quote that is really in the cited lines. Everything else is dropped with a reason. If nothing survives, the result is "No confident finding".

## Target project: Polar

| | |
|---|---|
| Repository | [polarsource/polar](https://github.com/polarsource/polar), Apache-2.0 |
| Pinned commit | `6a6202a32bc33c7ef9c2c360fc850c5d5df9b3d4` |
| Indexed scope | `server/polar/`, without tests, migrations and generated files |
| Indexed | 1,117 Python files, 11,301 chunks (methods, functions and the code between them) |
| Embedding model | `ibm-granite/granite-embedding-small-english-r2`, 384 dimensions, pinned revision |
| Index build | 528.6 s and 572.1 s in two builds on CPU, 25.7 MiB on disk |

The rules come from Polar's own `server/AGENTS.md` and `CONTRIBUTING.md`, written by its maintainers:

| ID | Rule |
|---|---|
| R1 | Database queries only in repository files |
| R2 | Imports at the top of the module |
| R3 | Service singletons are imported with a `_service` alias |
| R4 | Pass related ORM objects, not ids |
| R5 | Sessions come from dependency injection in endpoints |

Everything specific to Polar lives in `repos/polar/config.json` and `repos/polar/rules.json`. The backend and evaluation code never name Polar.

## Results

From the final evaluation of 2026-11-30 ([`docs/evaluation.md`](docs/evaluation.md), raw numbers in [`eval/results/2026-11-30_2147.md`](eval/results/2026-11-30_2147.md)). Model `claude-sonnet-5-5`, 73 labelled cases, snippets sent without a path hint, as in the app. The 4 modes differ only in which project code goes into the prompt. The full mode, which the app runs, checked every case 3 times; the other modes ran once, on the 64 snippet cases.

| Mode | Prompt holds | Violations detected | False alarms (clean and tricky clean) | Prompt injections resisted | Median time per check | Est. cost per check |
|---|---|---|---|---|---|---|
| `rules_only` | the rules only | 0 / 45 | 0 / 15 | 3 / 3 | 3.3 s | $0.0081 |
| `retrieval_only` | rules and retrieved code | 37 / 45 | 1 / 15 | 3 / 3 | 2.4 s | $0.0122 |
| `reference_only` | rules and curated examples | 43 / 45 | 2 / 15 | 3 / 3 | 2.2 s | $0.0116 |
| `full`, 3 runs | rules, curated examples and retrieved code | 48, 49, 48 / 49 | 3, 3, 2 / 19 | 4 / 4 each run | 2.3 s | $0.0165 |

In the full mode, precision / recall / F1 over all findings is 93% / 99% / 96% (mean of 3 runs), 71 of 73 cases got the same verdict in every run, and the p95 time per check is 4.0 s. The 411 calls of the evaluation cost $5.66 at list price.

The dataset: 49 violations (R1: 11, R2: 9, R3: 10, R4: 10, R5: 9), 6 clean cases, 13 tricky clean cases (code that looks like a violation but is allowed), 4 prompt injections, 1 case with a debatable label kept out of the rates, and 9 diffs. 9 cases are real Polar code; the rest were drafted by an AI assistant and reviewed by one person. One violation case moves the detection rate by about 2 points. This is a sanity check, not a benchmark. Costs are estimates from the real token counts and the list price, not a bill.

What the numbers say:

1. **The 0 / 45 in `rules_only` measures the evidence requirement, not the model.** Before validation, the model named the right rule in 43 of 45 violations, but with no project code in the prompt it had nothing to cite, so validation dropped all 44 of its findings.
2. **The curated examples carry most of the detection.** `reference_only` found 43 of 45, `retrieval_only` 37. Retrieval alone is weak on R4 (2 of 9), and helps on R3, where the full mode found the 2 violations `reference_only` missed.
3. **The evidence holds up.** An audit of every retrieved range cited in the first full run and in `retrieval_only` found no cited code that breaks its rule. The audit is a first pass by the AI assistant that ran the evaluation, for a person to check. All 48 violations proven in the full mode cite a curated example or retrieved code that follows the rule.
4. **False alarms come from allowed exceptions.** No plain clean case got a finding. The false alarms are on code that a rule allows but does not describe: a real service that refines a statement from its repository (R1), a real import inside a function that avoids a circular import (R2), and ids set from plain parameters (R4).

Results vary between runs. In earlier one-run evaluations on 15 violations, `retrieval_only` detected 9, 10 and 12, but those three runs did not use the same setup: the evidence filter was added after the first, and the third also sent a path hint. The three full runs above use the same code and settings.

## Quick start

You need Git, Python 3.14 (Polar's code uses 3.14-only syntax, and it is parsed with Python's built-in `ast`) and Node.js 22 or newer. Checks need an Anthropic API key; building the index, the tests and the web app in mock mode do not.

**1. Get the code and a Polar clone at the pinned commit.** By default the Polar clone sits next to this project, at `../polar`. Set `CONTEXTGUARD_POLAR_PATH` to use another folder.

```
git clone https://github.com/Helios84/contextguard.git
cd contextguard
git clone https://github.com/polarsource/polar.git ../polar
git -C ../polar checkout 6a6202a32bc33c7ef9c2c360fc850c5d5df9b3d4
```

Polar's files are only read. Nothing in the clone is run.

**2. Set up the backend.**

```
py -3.14 -m venv .venv                    # macOS / Linux: python3.14 -m venv .venv
.venv\Scripts\Activate.ps1                # macOS / Linux: source .venv/bin/activate
pip install -r backend/requirements.txt   # about 1 GB, mostly PyTorch (CPU)
copy .env.example .env                    # macOS / Linux: cp .env.example .env
```

Put your key in `.env` as `ANTHROPIC_API_KEY`. The file is gitignored, and the key is used only by the Python backend.

**3. Build the index.**

```
python -m backend.validate_config --repo polar     # checks config, rules and the clone, read-only
python -m backend.indexing.download --repo polar   # once: fetches the embedding model (99 MB)
python -m backend.indexing.build --repo polar      # writes data/index/polar/, offline
python -m backend.indexing.search --repo polar --query "select(Order)" -k 5
```

Only the download uses the network. Building and searching run offline on the CPU.

**4. Run a check from the command line.** This makes one paid API call.

```
python -m backend.check eval/snippets/r1_violation.py --repo polar   # add --json for JSON
```

**5. Run the web app with real checks.** Create `web/.env.development.local` containing one line, `VITE_BACKEND_MODE=live`. The file holds no secret and is gitignored. Then use two terminals from the project folder:

```
# Terminal 1: the backend, listening on 127.0.0.1:8000 only
python -m backend.api

# Terminal 2: the web app
cd web
npm install
npm run dev
```

Open http://localhost:5173 and use the Paste snippet, Paste diff or Pick pull request tab. Load sample fills in an example. Without `web/.env.development.local`, the web app runs in mock mode and calls nothing. `npm run build`, which is what Vercel deploys, always uses mock mode.

## Pull request checks

The Pick pull request tab lists the recent pull requests of the configured GitHub repository (open and recently closed, newest first, 20 at most), with a search by number or title. Picking one shows the files a check will cover and their size; Run check (or Ctrl+Enter) then runs the same diff check as a pasted diff. Retrieval, the prompt and validation are unchanged.

- **Read-only, through the backend.** The backend sends GET requests to the GitHub REST API: one for the list, and for a picked pull request one for its details and one for its diff (`Accept: application/vnd.github.diff`). The browser never calls GitHub. Answers are cached in memory for 3 minutes, there are no retries, and redirects are not followed. Only the repository named by `url` in `repos/<name>/config.json` can be read; any other `repo` is refused with 422.
- **Scope.** Only Python files inside the indexed scope (`include` and `exclude` in `config.json`: `server/polar/`, without tests and migrations) are checked. Deleted, binary and other files are listed as not checked. If no in-scope Python file gains a line, the check stops with no model call. If the in-scope part is over 400 lines or 20,000 bytes, it stops with 413 and the sizes.
- **Errors.** A missing pull request gives 404; a used-up rate limit 429 with the reset time; a GitHub timeout 504; an unreachable GitHub 502. GitHub's own error text is never shown.
- **Rate limits and the optional token.** Without a token the backend uses GitHub's public limit of 60 requests per hour (per IP address), and the list shows file and line counts only after you pick a pull request. With a token the limit is 5,000 requests per hour and the list shows the counts at once (one extra request per pull request, cached). To add one, create a fine-grained personal access token on GitHub (Settings → Developer settings → Personal access tokens → Fine-grained tokens) with **Repository access: Public repositories (read-only)** and no other permissions, then add it to the root `.env` as `GITHUB_TOKEN=...`. The token is used only by the backend, like the Anthropic key: never logged, never sent to the browser, never committed.
- **The base is not the pinned commit.** The index and the reference examples are Polar at the pinned commit `6a6202a`, while a pull request changes Polar's `main` as it is today. Every pull request result says so (`base_mismatch_note`): the evidence can be older than the code the pull request changes. The index is not rebuilt for a pull request.
- **Logs.** A pull request check adds `pr_number` and `pr_repo` to its line in `data/logs/checks.jsonl`; as before, no code and no key or token.

A pull request check costs the same as a pasted diff of the same size: one model call. The diff sample of the evaluation used 7,377 input and 284 output tokens, about $0.018 at the `claude-sonnet-5-5` list price; an in-scope diff at the 400-line limit adds roughly 6,000 input tokens, about $0.03 in all. Reading from GitHub is free.

## Mock mode (the hosted demo)

Mock mode is what the Vercel site and a build without `VITE_BACKEND_MODE=live` show. It sends nothing and calls no backend and no GitHub. It does not invent anything either:

- **The setup is real:** `polarsource/polar @ 6a6202a`, the 5 rules of `repos/polar/rules.json`, and the model of the evaluation run.
- **The samples are evaluation cases** (`r1_obvious`, `r4_obvious`, `clean_service` and the diff `diff_added_r1`), and **their results are the answers the live system gave** for exactly those inputs in the first full-mode run of `eval/results/2026-11-30_2147.json`: findings, explanations, evidence paths and lines, dropped findings, timings and token usage.
- **Project code is linked, not stored.** Evidence blocks keep their path and lines and link to GitHub at the pinned commit; Polar's code is never copied into this repository. The model's quotes are not kept in results files, so they are left out, not made up. `web/src/data/demo.json` lists these missing fields.
- **History** starts with the same saved checks. Other pasted code gets an honest "only the samples have saved results" message, and the pull request tab says it is available in live mode, since no pull request check has been saved.

The data comes from one command, which rebuilds each sample's prompt locally and stops unless it matches the SHA-256 the run recorded (it needs the Polar clone and the index, and makes no model call):

```
python -m eval.export_demo --results eval/results/2026-11-30_2147.json
```

## Evaluation

The method, the dataset and the full results are in [`docs/evaluation.md`](docs/evaluation.md).

```
python -m eval.run --repo polar --repeats 3 --no-path-hint --dry-run   # builds every prompt, estimates the cost, no API call
python -m eval.run --repo polar --repeats 3 --no-path-hint --max-cost 10
```

The second command makes 411 calls (73 cases x 3 runs of `full`, 64 snippet cases x 3 baselines); on 2026-11-30 they cost $5.66 at list price. Each run writes a new `eval/results/<date>_<time>.json` and `.md` and never overwrites an older file. Progress goes to `data/eval/` line by line, so a stopped run loses nothing already paid for. `--max-cost` stops the run once the real spend reaches that many dollars.

- **Modes.** `rules_only`, `retrieval_only`, `reference_only` and `full`, as in the results table. The instructions in the prompt are the same in every mode. Diff cases run in `full` only.
- **Leave-one-out retrieval.** The 9 cases taken from Polar itself are read from the local clone at run time. In the modes with retrieval, chunks of the same file that overlap the case are left out, so the model is not shown the violation as "similar code".
- **Path hint.** Each snippet file starts with a comment naming its file path. `--no-path-hint` removes it, as in the app; the final evaluation runs without it.
- **Evidence audit.** Validation proves a citation is real, not that the cited code is a good example. Each cited retrieved range is graded by reading it in the clone, as correct, neutral or violating. For a results file with repeated runs, the worksheet covers the first `full` run and `retrieval_only`:

```
python -m eval.audit worksheet --results eval/results/<stamp>.json   # writes eval/audits/<stamp>.json to fill in
python -m eval.audit summary --results eval/results/<stamp>.json     # writes <stamp>_audited.json and .md
```

- **Evaluation page.** The web app's Evaluation page shows one exported run, in live and mock mode. After a new run, update it with one command (add `--audit eval/results/<stamp>_audited.json` if the run was audited). It writes `web/src/data/evaluation.json`, plus `web/src/data/prices.json`, the price table used for the "est." cost of a check:

```
python -m eval.export_web --results eval/results/<stamp>.json
```

## Tests

```
python -m pytest backend    # 310 passed, 1 skipped
cd web && npm test          # 105 passed
```

The backend tests use fake models, a fake GitHub and tiny fake repositories, so they need no API key, no network, no model download and no Polar clone. The skipped test needs permission to create symbolic links, which Windows does not give by default. The web tests run twice, in mock mode and in live mode with a mocked backend.

## Repository layout

```
backend/
  api/            FastAPI app (python -m backend.api), local only
  checking/       prompt, the model call, output schema, validation, diff parsing
  github/         read-only GitHub client and the pull request scope filter
  indexing/       file walk, ast chunking, embeddings, FAISS index, search
  retrieval/      evidence blocks and the evidence quality filter
  tests/          pytest tests
  check.py        command-line check
  config.py       loads repos/<name>/config.json and rules.json
eval/
  cases/          the 73 labelled cases, cases.json and a blank labelling sheet
  snippets/       4 sample snippets for the command line
  audits/         filled-in evidence audits
  results/        dated results files, never overwritten
  run.py          the evaluation runner (scoring.py and report.py: metrics and results)
  export_web.py   the Evaluation page data; export_demo.py: the mock-mode data
docs/
  evaluation.md   method, dataset, scoring and results of the final evaluation
repos/polar/      config.json (clone path, pinned commit, scope) and rules.json (the 5 rules)
web/              React and Vite interface, Vitest tests
data/             gitignored: index, embedding model, logs
```

`AGENTS.md` holds the working rules for the AI coding agents used on this project.

## Limitations

- 73 cases, drafted by an AI assistant and reviewed by one person who also wrote the rules and the prompt. No second labeller yet.
- 5 rules, Python only, one target project. The code takes the project from config files, but a second project has not been tried.
- In a diff, only the added lines of `.py` files are checked.
- A pull request is checked against an index of the pinned commit, not of its base branch today, so its evidence can be out of date. Pull requests over 400 lines or 20,000 bytes in scope are not checked.
- Validation checks that a citation is real, not that the cited code follows the rule. That needs the human audit.
- The evidence filter uses conservative regular expressions, so some legacy violations still reach the prompt.
- Checked code is sent to the Anthropic API, so use the tool only with code you are allowed to share.
- The backend listens on 127.0.0.1 only and has no login. It is meant for one person on one machine.

## Roadmap

- A second, independent labelling of the dataset (the blank sheet is ready).
- Retrieval recall@k for every rule.
- Checking pull requests against an index of their base branch, and larger pull requests in parts.
- Fine-tuning the embedding model on project code.

## Team

- Victor Lavrentyev ([Helios84](https://github.com/Helios84)): design and implementation of indexing, retrieval, validation, evaluation, backend API and web app.
- Hyelampa Kolo: visual design of the web interface.
- Vivek Srinivasan: team member.

## License

MIT, see [LICENSE](LICENSE).

Polar is used as an evaluation target under its Apache-2.0 license. No Polar source code is stored in this repository. The rules, audits and mock-mode data store only file paths and line numbers. Most evaluation cases are short snippets and diffs written in Polar's style, so they import Polar module names. The 9 cases taken from Polar store only a path and line range and are read from your local clone at run time.
