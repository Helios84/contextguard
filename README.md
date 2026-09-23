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
src/ui/                   Streamlit interface
eval/datasets/clean/      100 untouched pull requests
eval/datasets/mutated/    100 with known injected violations
eval/harness.py           one command, all metrics
eval/results/             one dated file per run, never overwritten
docs/                     architecture, limitations, report drafts
tests/
Setup
bash
git clone <repo-url> && cd contextguard-ai
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then add your API key

.env is gitignored. Never commit a key.

Usage
bash
python -m src.indexing.build --repo /path/to/target-repo   # once per repository
streamlit run src/ui/app.py                                # the interface
python eval/harness.py --dataset all                       # metrics

The harness writes a dated file to eval/results/. Results are append-only so week-to-week comparison stays honest.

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

Scope definition. Target repository and rule list in progress.

Limitations

Source code is sent to a hosted model provider, so only public, permissively licensed repositories are used. Findings are limited to the rules in rules/rules.yaml; everything outside that list is unchecked and the interface says so.
