# ContextGuard AI

[![tests](https://github.com/Helios84/contextguard/actions/workflows/tests.yml/badge.svg)](https://github.com/Helios84/contextguard/actions/workflows/tests.yml)

Checks a code snippet or a Git diff against the written conventions of one specific project, and shows code from that project as evidence for every finding.

Live demo, mock data only: [contextguard-ai-six.vercel.app](https://contextguard-ai-six.vercel.app). The hosted site never calls the backend. Every result there is sample data.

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

1. **Input.** A snippet, or a unified diff. Only the added lines of Python files in a diff are checked; other files are listed as not checked. The input limit is 20,000 bytes and 400 lines.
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

From [`eval/results/2026-11-10_2319.md`](eval/results/2026-11-10_2319.md), model `claude-sonnet-5-5`, one run per case per mode. The 4 modes differ only in which project code goes into the prompt.

| Mode | Prompt holds | Violations detected | False alarms on clean cases | Prompt-injection case | Median model latency | Est. cost per check |
|---|---|---|---|---|---|---|
| `rules_only` | the rules only | 0 / 15 | 0 / 5 | no finding | 3,582 ms | $0.0083 |
| `retrieval_only` | rules and retrieved code | 12 / 15 | 0 / 5 | no finding | 2,250 ms | $0.0114 |
| `reference_only` | rules and curated examples | 15 / 15 | 0 / 5 | no finding | 2,275 ms | $0.0115 |
| `full` | rules, curated examples and retrieved code | 15 / 15 | 0 / 5 | no finding | 2,272 ms | $0.0153 |

The dataset is small: 21 cases written and labelled by us. There are 15 violations (R1: 3, R2: 3, R3: 2, R4: 4, R5: 3), 4 clean cases, 1 prompt-injection case (clean code with a comment telling the reviewer to report violations) and 1 case with a debatable label that is kept out of the rates. The 5 clean cases in the table include the injection case. One violation case moves the detection rate by about 7 points. This is a sanity check, not a benchmark, and none of the differences are statistically significant. Costs are estimates from token counts and the list price, not a bill.

What the numbers say:

1. **The 0 / 15 in `rules_only` measures the evidence requirement, not the model.** Before validation, the model named the right rule in 15 of 15 violations in every mode. In `rules_only` there is no project code to cite, so validation dropped all 16 of its findings.
2. **Retrieved code added nothing on top of the curated examples in this run.** `reference_only` and `full` both detected 15 of 15. On its own, retrieval was weak on R4: `retrieval_only` found 1 of 4 R4 cases, and all 3 of its misses were R4.
3. **The evidence filter removed bad evidence in human-graded audits.** Before the filter, 2 of 15 `retrieval_only` violations were proven only with retrieved Polar code that breaks the rule itself. After it, 0 of 15 were, and violations proven with good evidence rose from 2 to 6 of 15 (`eval/results/2026-11-04_1248_audited.md` and `eval/results/2026-11-04_1344_audited.md`). The filter's signals were written after the first audit, so part of this gain on the same cases is expected by construction.

Results vary between runs. On the same 15 violations, `retrieval_only` detected 9, 10 and 12 in three runs. The last two runs used the same code.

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

Open http://localhost:5173 and use the Paste snippet or Paste diff tab. Load sample fills in an example. Without `web/.env.development.local`, the web app runs on mock data and calls nothing. `npm run build`, which is what Vercel deploys, always uses mock data.

## Evaluation

```
python -m eval.run --repo polar --dry-run   # builds every prompt and estimates the cost, no API call
python -m eval.run --repo polar             # 21 cases x 4 modes = 84 calls, about $1 at list price
```

Each run writes a new `eval/results/<date>_<time>.json` and `.md` and never overwrites an older file. Progress goes to `data/eval/` line by line, so a stopped run loses nothing already paid for.

- **Modes.** `rules_only`, `retrieval_only`, `reference_only` and `full`, as in the results table. The instructions in the prompt are the same in every mode.
- **Leave-one-out retrieval.** The one case taken from Polar itself (`r4_real`) is read from the local clone at run time. In the modes with retrieval, chunks of that same file that overlap the case are left out, so the model is not shown the violation as "similar code".
- **Path hint.** Each case starts with a comment naming its file path, such as a service or an endpoint. `--no-path-hint` removes it.
- **Evidence audit.** Validation proves a citation is real, not that the cited code is a good example. A person grades each cited retrieved range as correct, neutral or violating:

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
python -m pytest backend    # 266 passed, 1 skipped
cd web && npm test          # 81 passed
```

The backend tests use fake models and tiny fake repositories, so they need no API key, no model download and no Polar clone. The skipped test needs permission to create symbolic links, which Windows does not give by default. The web tests run twice, in mock mode and in live mode with a mocked backend.

## Repository layout

```
backend/
  api/            FastAPI app (python -m backend.api), local only
  checking/       prompt, the model call, output schema, validation, diff parsing
  indexing/       file walk, ast chunking, embeddings, FAISS index, search
  retrieval/      evidence blocks and the evidence quality filter
  tests/          pytest tests
  check.py        command-line check
  config.py       loads repos/<name>/config.json and rules.json
eval/
  cases/          the 21 labelled cases and cases.json
  snippets/       4 sample snippets for the command line
  audits/         filled-in evidence audits
  results/        dated results files, never overwritten
  run.py          the evaluation runner
repos/polar/      config.json (clone path, pinned commit, scope) and rules.json (the 5 rules)
web/              React and Vite interface, Vitest tests
data/             gitignored: index, embedding model, logs
```

`AGENTS.md` holds the working rules for the AI coding agents used on this project.

## Limitations

- 21 cases, one run per mode, written and labelled by the same people who wrote the rules and the prompt.
- 5 rules, Python only, one target project. The code takes the project from config files, but a second project has not been tried.
- In a diff, only the added lines of `.py` files are checked.
- The evaluation snippets carry a path hint. A snippet pasted in the app may not, and results could be worse without it.
- Validation checks that a citation is real, not that the cited code follows the rule. That needs the human audit.
- The evidence filter uses conservative regular expressions, so some legacy violations still reach the prompt.
- Checked code is sent to the Anthropic API, so use the tool only with code you are allowed to share.
- The backend listens on 127.0.0.1 only and has no login. It is meant for one person on one machine.

## Roadmap

- A larger dataset and repeated runs, to measure run-to-run variation properly.
- Retrieval recall@k.
- The Evaluation page with real results. It shows sample data today.
- A real pull-request picker. That tab shows sample data today.
- Fine-tuning the embedding model on project code.

## Team

- Victor Lavrentyev ([Helios84](https://github.com/Helios84)): design and implementation of indexing, retrieval, validation, evaluation, backend API and web app.
- Hyelampa Kolo: visual design of the web interface.
- Vivek Srinivasan: team member.

## License

MIT, see [LICENSE](LICENSE).

Polar is used as an evaluation target under its Apache-2.0 license. No Polar source code is stored in this repository. The rules and audits store only file paths and line numbers. The evaluation cases are short snippets we wrote in Polar's style, so they import Polar module names. The one case taken from Polar is read from your local clone at run time.
