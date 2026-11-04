ContextGuard AI

Checks whether a proposed code change follows the explicit conventions of a specific project, and shows the evidence for every finding.

Project — Hyelampa Kolo, Victor Lavrentyev, Vivek Srinivasan.

What this is

AI coding assistants produce code that is technically correct but wrong for the project it is entering: it queries the database directly where the project uses a repository layer, or skips an authorization check every other handler performs. Compilers, linters and tests all pass. Only a reviewer who knows the project catches it.

ContextGuard checks a change against an explicit list of rules taken from the target repository's own CONTRIBUTING.md, retrieves the places where the project already solves a similar problem, and reports findings that each cite a rule and a location in the repository.

What this is not

Not a general code reviewer and not a security scanner. It checks a fixed, small set of rules and says so: the result reads "checked against N project rules", never "no problems found". It annotates; a human decides.

Scope
Rules: 5–7, frozen, defined in rules/rules.yaml
Target repository: one
A finding without citable evidence is suppressed, not displayed
Reported metrics: detection rate per rule, false-alarm rate on untouched pull requests, retrieval recall@k, latency, cost per change
Repository layout
rules/rules.yaml          the frozen rule list
src/indexing/             chunking, embeddings, FAISS index
src/parsing/              snippet and diff parsing
src/orchestration/        prompt assembly, model call
src/validation/           schema, evidence checks, abstention
web/                      React interface (Vite), currently the clickable prototype
eval/datasets/clean/      100 untouched pull requests
eval/datasets/mutated/    100 with known injected violations
eval/harness.py           one command, all metrics
eval/results/             one dated file per run, never overwritten
docs/                     architecture, limitations, report drafts
tests/
Setup

These steps start the clickable UI prototype on your own machine. The commands are the same in Windows PowerShell and in a macOS or Linux terminal unless shown otherwise.

**1. Prerequisites**

You need two programs:

- Git, version 2 or later. Git downloads the project and keeps it up to date.
- Node.js 22 LTS (at least 20.19). Node.js runs the prototype. LTS means "long-term support", the stable version most people should install. Download it from https://nodejs.org.

Check what you have:

```
git --version
node --version
```

If `node --version` prints a number lower than `v20.19`, install the current LTS from https://nodejs.org.

Python is not needed for the prototype.

**2. Get access**

The repository is private. Accept the GitHub invitation first: open the invitation email, or the notifications page on github.com, and click Accept. Until you do, cloning fails with "repository not found".

**3. Clone the repository**

"Cloning" means downloading your own copy of the project. Open a terminal in the folder where you keep projects and run:

```
git clone https://github.com/Helios84/contextguard-ai.git
cd contextguard-ai
```

The first time, Git asks you to sign in to GitHub.

In VS Code you can do the same without a terminal: press Ctrl+Shift+P (Cmd+Shift+P on macOS), choose "Git: Clone", paste the address above, and pick a folder.

**4. Run the prototype**

From the `contextguard-ai` folder:

```
cd web
npm install
npm run dev
```

- `npm install` downloads the libraries the prototype uses into `web/node_modules/`. Run it the first time, and again after pulling changes that touch `package.json`.
- `npm run dev` starts a local server, a small program that serves the app only to your own computer.

Open http://localhost:5173 in your browser. To stop the server, click in the terminal and press Ctrl+C.

**5. Run the tests**

Inside `web/`:

```
npm test
```

All tests should pass. Expect it to take up to a minute.

**6. Get the latest version later**

From the `contextguard-ai` folder:

```
git pull
cd web
npm install
```

`git pull` downloads the changes your teammates have pushed. `npm install` picks up any new libraries.

**Troubleshooting**

- *`node` or `npm` is not recognised.* Node.js is not installed, or the terminal was opened before you installed it. Close and reopen the terminal, or restart VS Code.
- *`npm` fails in PowerShell with "running scripts is disabled on this system".* Windows is blocking npm's start-up script. Run `npm.cmd` instead of `npm` (for example `npm.cmd install`), or allow scripts for your user once with `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- *Node version too old.* Install the current LTS from https://nodejs.org, then reopen the terminal.
- *Port 5173 is already in use.* A port is the number in the address. If something else is using 5173, Vite (the tool behind `npm run dev`) picks the next free port and prints the address. Open the address it prints.
- *Refreshing the page resets the demo.* This is expected. The prototype keeps its state in memory only.

Usage

**Live demo**

Live demo: contextguard-ai-six.vercel.app

**Works now: the clickable prototype**

Run these inside `web/`:

```
npm run dev      # starts the app at http://localhost:5173
npm test         # runs the interface tests
npm run build    # production build into web/dist/
```

By default (and always on the Vercel site) the prototype has no backend, makes no network calls, and needs no API key. All results come from mock data in `web/src/data/mockData.js`. Small controls labelled "Demo controls" exist only for presenting states and are not part of the product. To run real checks on your own computer, see "Works now: a real check from the snippet and diff tabs" below.

**Works now: the code index (Python backend)**

The backend needs Python 3.14, because Polar's own code uses Python 3.14 syntax and is parsed with Python's built-in `ast`. Setup, once, from the project folder:

```
py -3.14 -m venv .venv               # or the full path to a Python 3.14 python.exe
.venv\Scripts\Activate.ps1           # Windows PowerShell
source .venv/bin/activate            # macOS / Linux
pip install -r backend/requirements.txt
cp .env.example .env                 # then add your API key to .env
```

`.env` is gitignored. Never commit a key. The install is about 1 GB, mostly PyTorch (CPU build).

Build and search the index of the target repository (the clone must be at the pinned commit in `repos/polar/config.json`):

```
python -m backend.validate_config --repo polar      # read-only check of config and rules
python -m backend.indexing.download --repo polar    # once: fetch the embedding model (~99 MB) into data/models/
python -m backend.indexing.build --repo polar       # build data/index/polar/
python -m backend.indexing.search --repo polar --query "select(Order)" -k 5
python -m pytest backend                            # backend tests (no model or clone needed)
```

Only the download step uses the network. Building and searching run offline on the CPU. Everything in `data/` is gitignored.

**Works now: a real check from the snippet and diff tabs (local only)**

The Paste snippet tab can run a real check: your snippet goes to the local backend, which finds similar Polar code in the index, checks the snippet against the 5 rules with one call to the Anthropic API, and keeps only findings that cite a real rule and real Polar lines.

The Paste diff tab does the same for a unified diff (the output of `git diff`). Only the added lines of Python files are checked; deleted lines are ignored, and other files are listed as "Not checked" with the reason. All files of the diff go to the model in one call, and every finding points to a line number of the new version of its file. A finding on an unchanged context line is dropped. A binary or empty diff is refused, and a diff has the same size limits as a snippet (20,000 bytes, 400 lines). Click Load sample diff for a fictional example. The Pick pull request tab still shows mock data, labelled "Demo data".

You need the setup and the built index from the section above, and your key in `.env`. Then, once, create the file `web/.env.development.local` with this one line (it holds no secret, only the mode, and is gitignored):

```
VITE_BACKEND_MODE=live
```

Start two terminals, both from the project folder:

```
# Terminal 1: the backend (listens on 127.0.0.1:8000 only)
.venv\Scripts\Activate.ps1           # macOS / Linux: source .venv/bin/activate
python -m backend.api

# Terminal 2: the web app
cd web
npm run dev
```

Wait until terminal 1 prints `Serving on http://127.0.0.1:8000`, then open http://localhost:5173. The sidebar says "Backend connected". Paste a snippet (or click Load sample), or a diff on the Paste diff tab (or click Load sample diff), and click Run check. Each check costs about 2 cents of API credit. Accept and Dismiss are saved to `data/logs/decisions.jsonl`; every check adds one line of hashes and ids (never your code) to `data/logs/checks.jsonl`. History (the last 30 real checks, with their snippets, findings and decisions) is also kept in your browser's local storage, so a page reload does not lose it. "Clear history" removes that browser copy only; the backend's decision log is never changed. If the browser blocks storage, History works for the open page only.

Without `web/.env.development.local`, `npm run dev` stays in mock mode. `npm run build` (and the Vercel site) is always mock mode: the built site never calls the backend. The API key stays in the backend; it is never sent to the browser.

The same check from the command line, without the web app:

```
python -m backend.check eval/snippets/r1_violation.py --repo polar          # add --json for JSON
```

**Planned, not available yet**

```
python eval/harness.py --dataset all                       # compute all metrics
```

The harness will write a dated file to eval/results/. Results are append-only so week-to-week comparison stays honest.

Working conventions
Branches are named task/T3-indexing; merges to main need a review from one other member
Push work weekly; nothing important stays on a laptop
Every logged response records the model name and pinned version
Evaluation results are never overwritten or edited after the fact
Ownership
Area	Owner
Indexing, retrieval, diff parsing, packaging	Hyelampa Kolo
Evaluation datasets, metrics harness, retrieval fine-tuning, responsible AI	Victor Lavrentyev
Prompting, structured output, validation, interface	Vivek Srinivasan
Status

The clickable UI prototype is in web/. It uses mock data only and has no AI or backend yet. Target repository and rule list are in progress.

Limitations

Source code is sent to a hosted model provider, so only public, permissively licensed repositories are used. Findings are limited to the rules in rules/rules.yaml; everything outside that list is unchecked and the interface says so.
