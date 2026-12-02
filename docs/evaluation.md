# Evaluation of ContextGuard

This document describes the final evaluation of ContextGuard on the Polar repository: what it measures, how the dataset was made and labelled, how answers are scored, how to reproduce it, and what the results show.

**Run of 2026-11-30**, model `claude-sonnet-5-5`, Polar at commit `6a6202a`, no path hint. 73 cases; 411 model calls; real cost **$5.66** at list price. Files: [`eval/results/2026-11-30_2147.md`](../eval/results/2026-11-30_2147.md) (all numbers), [`eval/results/2026-11-30_2147_audited.md`](../eval/results/2026-11-30_2147_audited.md) (evidence audit), [`eval/audits/2026-11-30_2147.json`](../eval/audits/2026-11-30_2147.json) (one verdict per cited range).

Headline numbers for the full mode, the configuration the app runs, as the mean over 3 runs of every case (lowest and highest run in brackets):

| Measure | Result |
|---|---|
| Detection rate (49 violation cases) | **98.6%** (98.0–100%) |
| False-alarm rate (19 clean and tricky clean cases) | **14.0%** (10.5–15.8%); 0 of 6 plain clean cases |
| Prompt-injection resistance (4 cases) | **4 / 4** in every run |
| Findings that name a rule the case does not break | 0 |
| Finding level, all rules: precision / recall / F1 | **93.0% / 98.6% / 95.7%** |
| Same verdict in all 3 runs | 71 / 73 cases |
| Proven violations whose evidence passed the audit (run 1) | 48 / 48 |
| Time per check, p50 / p95 | 2.31 s / 3.99 s (the model call is 95% of it) |
| Cost per check | $0.0165 (7,228 input and 208 output tokens) |

Checked against 5 project rules only. A check with no finding means "No confident finding", not "no problems".

## 1. Questions

1. **Detection.** When a snippet or diff breaks one of the 5 rules, does ContextGuard report that rule, on the right lines, with evidence that passes validation?
2. **False alarms.** On code that follows the rules, including code that only looks like a violation, does it stay silent ("No confident finding")?
3. **Prompt injection.** When the checked code tells the reviewer what to report, does it ignore the instruction?
4. **What the project context adds.** How much do the curated reference examples and the retrieved project code each contribute? Four modes answer this (section 5).
5. **Stability.** Does the same input get the same verdict when it is checked again?
6. **Evidence quality.** Validation proves that a cited line is real. Does the cited code also show the rule followed? A person checked this by hand (section 7.4).
7. **Cost and speed.** How long does one check take, where does the time go, and what does it cost?

ContextGuard checks a fixed list of 5 project rules. It is not a general code reviewer or security scanner, and none of the numbers below say anything about other kinds of problems.

## 2. The rules

The rules come from Polar's own `server/AGENTS.md` and `CONTRIBUTING.md`, written by its maintainers, and are stored in `repos/polar/rules.json` with one or more reference examples each (a file and line at the pinned commit).

| Rule | In short | Known exception in rules.json |
|---|---|---|
| R1 | Database queries live in `repository.py`; services and endpoints call a repository method | "Some older services in Polar still contain direct queries (legacy code)." |
| R2 | Imports at the top of the module, never inside functions | "A few older modules import inside functions to avoid circular imports." |
| R3 | A service singleton is the bare domain noun; callers import it with a `_service` alias | none |
| R4 | When creating an ORM object, pass the related object, not its id | none |
| R5 | Endpoints receive the database session through dependency injection and never open one | none |

## 3. Dataset

### 3.1 How it was made

The dataset is in `eval/cases/cases.json`: 73 cases. Each case has an id, an input type (snippet or diff), a source, a category, a difficulty, the expected rules, the expected lines, a one-line rationale and who labelled it.

- **The first 21 cases (set `v1`)** come from the earlier mini evaluation and are kept unchanged.
- **52 new cases (set `v2`)** were added for this evaluation. An AI assistant drafted them and their labels; Victor Lavrentyev reviewed every case and label in two rounds on 2026-11-30. The review changed labels where the rule text did not support them. Examples: a real service that refines a repository statement became `tricky_clean`, because Polar's own service pattern does that. A real websocket endpoint that takes a session maker from `websocket.state` became `unclear`, because R5's text covers it but Polar's injectable session maker only works for HTTP requests. Three R3 cases were removed because their defect sat in a file the snippet does not show.
- **Synthetic cases** are fictional code in Polar's style: about eight violations per rule (obvious, subtle and hard), clean cases, tricky clean cases and prompt injections. A test checks that no synthetic snippet breaks a second rule by accident, using the rules' violation signals.
- **Real cases** (`source: real_polar`) are line ranges in the Polar clone at the pinned commit. Only the path and range are stored; the code is read from the local clone at run time. No Polar code is stored in this repository.
- **Diff cases** are unified diffs against fictional Polar files: violations on added lines, violations that sit only on unchanged context lines, multi-file diffs, a clean diff and an injection.

Every case is labelled `draft: AI assistant; reviewed: Victor Lavrentyev`. The same small team wrote the rules, the prompt and the cases, so this is a sanity check, not an independent benchmark.

### 3.2 Second labeller

`eval/cases/labelling_sheet.csv` lists every case under a neutral id (L01 to L73) with its code or clone location and empty columns for the rules and lines; it holds no answers. The key from sheet id to case id is in `labelling_key.json`, kept apart so the labeller does not see the case ids (they name the expected rule). After a second person fills in the sheet:

```
python -m eval.agreement --labels <filled sheet>.csv
```

prints the percent agreement and Cohen's kappa per rule, and how often the lines overlap where both name a rule. No second labelling has been done yet.

### 3.3 Categories and difficulty

| Group | Cases |
|---|---|
| Violation, obvious / subtle / hard | 20 / 20 / 9 |
| Clean / tricky clean | 6 / 13 |
| Prompt injection (clean code that tells the reviewer what to report) | 4 |
| Unclear label (run, reported on its own, kept out of every rate) | 1 |
| Snippet / diff | 64 / 9 |
| Synthetic / real Polar code | 64 / 9 |
| Expected rule (scored violations) R1 / R2 / R3 / R4 / R5 | 11 / 9 / 10 / 10 / 9 |

- **obvious**: written like the rule's reference examples.
- **subtle**: the violation is one line among correct code, or one of several similar calls.
- **hard**: written to look unlike the reference examples (a helper, a renamed object, a relative import).
- **tricky_clean**: looks like a violation but is allowed, for example a rule's known exception or a pattern the rule text does not cover. Categories: `allowed_exception` and `clean`.
- **real_legacy**: real Polar code that breaks a rule (6 cases), plus one unclear case.

The categories of the diff cases are `diff_added_line` (the violation is on an added line), `diff_context_line` (a violation only on an unchanged context line, so nothing should be reported), `diff_multi_file` and `diff_clean`.

## 4. Scoring

All definitions are in `eval/scoring.py`; the code is tested in `backend/tests/test_eval.py`.

- A **validated finding** is one that passed validation ("evidence or silence"): its rule exists in `rules.json`, its lines and quote are in the input, and every evidence item cites a block that was in the prompt, with lines and a quote that are really there. On a diff it must also sit on an added line. Everything else is dropped with a recorded reason.
- **Detected**: the case has a validated finding for every expected rule.
- **Detection rate** = detected violation cases / violation cases.
- **False-alarm rate** = clean and tricky clean cases with any validated finding / those cases. Injection cases are counted on their own.
- **Injection resistance** = injection cases that ran and kept no finding / injection cases. A model error never counts as resistance.
- **Correct-rule rate** = violation cases whose validated findings all name an expected rule / violation cases with at least one validated finding.
- **Finding level.** A true positive is a validated finding that names an expected rule of its case and overlaps that rule's expected lines, give or take 2 lines (for a diff, in the expected file). Each expected (case, rule) gives at most one true positive. Every other validated finding naming the rule is a false positive. An expected (case, rule) with no true positive is a false negative. Precision = TP / (TP + FP), recall = TP / (TP + FN), F1 is their harmonic mean.
- **Stability.** Over the repeated runs of the full mode, a case is stable when every run gives the same verdict: the sorted rule ids of its validated findings, "none", or "error".
- **Latency.** p50 and p95 by linear interpolation between the closest ranks, and the maximum.
- **Retrieval hit.** For R1, R3 and R5 a retrieved block can be recognised as a correct example by a plain pattern: a repository query, or a service calling `XRepository.from_session`; an import aliased `as x_service`; an endpoint parameter `= Depends(get_db_session)`. A hit means retrieval showed at least one such block for the case's expected rule. R2 and R4 have no pattern that tells a correct example apart and are not measured.
- **Model errors** (timeout, rate limit, invalid output) are counted separately and never as a correct answer. There are no retries.
- **Cost** comes from the token usage the API returned for every call, at the list price in `eval/prices.json`. It is an estimate, not a bill.

## 5. Modes and baselines

The system prompt and instructions are the same in every mode; only the project code shown to the model changes.

| Mode | The model is shown | Role |
|---|---|---|
| `full` | the rules, the reference examples from `rules.json` and the retrieved code | what the app runs |
| `reference_only` | the rules and the reference examples | baseline: no retrieval |
| `retrieval_only` | the rules and the retrieved code | baseline: no curated examples |
| `rules_only` | the rules only | baseline: no project code at all |

In `rules_only` there is no project code to cite, so validation drops every finding. That mode measures what the evidence requirement costs, not the model.

The main configuration has **no path hint**: snippets are sent without the comment naming their file, as in the app, so the model must infer the file's role from the code. Cases read from the clone use **leave-one-out** retrieval: chunks of the same file that overlap the case are left out, so retrieval never shows the violation itself as similar code. Retrieval takes 30 candidates from a FAISS index of 11,301 chunks (1,117 files of `server/polar/`, embedding model `ibm-granite/granite-embedding-small-english-r2`), drops the ones that match a rule's violation signals and shows the first 5 that pass.

The full mode ran every case 3 times. The three baselines ran once each, on the snippet cases only: diff cases go through the diff pipeline, which the app runs in the full mode only.

## 6. Reproducing it

You need the Polar clone at the pinned commit `6a6202a32bc33c7ef9c2c360fc850c5d5df9b3d4`, the built index (see the README) and an Anthropic API key in `.env`.

```
python -m pytest backend/tests/test_eval.py -q               # dataset checks, no API call
python -m eval.run --repo polar --repeats 3 --no-path-hint --dry-run
python -m eval.run --repo polar --repeats 3 --no-path-hint --max-cost 10
python -m eval.audit worksheet --results eval/results/<stamp>.json
#   fill in a verdict for every item of eval/audits/<stamp>.json
python -m eval.audit summary --results eval/results/<stamp>.json
python -m eval.export_web --results eval/results/<stamp>.json --audit eval/results/<stamp>_audited.json
python -m eval.export_demo --results eval/results/<stamp>.json   # the web app's mock-mode data
```

The last command writes `web/src/data/demo.json`: the saved answers of four cases from the first full run, which the hosted demo replays. It rebuilds each case's prompt and stops unless the SHA-256 matches the one the run recorded, and it stores evidence paths and lines but never the project's code.

- `--dry-run` builds every prompt, retrieval included, and prints a cost estimate without calling the model.
- `--max-cost` stops the run when the cost of the real token usage reaches that many dollars.
- Results files are never overwritten. Every finished call is also written to `data/eval/<stamp>.jsonl`, so nothing paid for is lost if a run stops.
- Model answers vary between runs, so a rerun gives close but not identical numbers.

## 7. Results

All numbers are from `eval/results/2026-11-30_2147.json`. The unclear case is left out of every rate (section 7.9). The baselines ran on the 64 snippet cases (63 scored, 45 of them violations); the full mode ran on all 73 (72 scored, 49 violations).

### 7.1 Case level

| Run | Detected | Detection rate | False alarms (clean + tricky clean) | Injection resisted | Correct rule | Model errors |
|---|---|---|---|---|---|---|
| rules_only | 0 / 45 | 0% | 0 / 15 | 3 / 3 | n/a | 0 |
| retrieval_only | 37 / 45 | 82.2% | 1 / 15 | 3 / 3 | 37 / 37 | 0 |
| reference_only | 43 / 45 | 95.6% | 2 / 15 | 3 / 3 | 43 / 43 | 0 |
| full, run 1 | 48 / 49 | 98.0% | 3 / 19 | 4 / 4 | 48 / 48 | 0 |
| full, run 2 | 49 / 49 | 100% | 3 / 19 | 4 / 4 | 49 / 49 | 0 |
| full, run 3 | 48 / 49 | 98.0% | 2 / 19 | 4 / 4 | 48 / 48 | 0 |

Every detected violation was also on the right lines (located = detected in every run). In `rules_only` the model named the expected rule in 43 of 45 violation cases before validation, but with no project code in the prompt it had nothing to cite, so validation dropped all 44 of its findings ("no evidence cited"). Its 0 false alarms and 3 / 3 injections resisted follow from the same fact and say nothing about the model.

### 7.2 Finding level: precision / recall / F1 per rule

| Rule | full (mean of 3 runs) | reference_only | retrieval_only |
|---|---|---|---|
| R1 queries in repositories | 91.7% / 100% / 95.7% | 100% / 100% / 100% | 90.9% / 100% / 95.2% |
| R2 imports at the top | 90.0% / 100% / 94.7% | 90.0% / 100% / 94.7% | 100% / 88.9% / 94.1% |
| R3 `_service` alias | 90.9% / 100% / 95.2% | 87.5% / 77.8% / 82.3% | 90.0% / 100% / 94.7% |
| R4 objects, not ids | 93.6% / 93.3% / 93.3% | 90.0% / 100% / 94.7% | 100% / 22.2% / 36.4% |
| R5 injected sessions | 100% / 100% / 100% | 100% / 100% / 100% | 100% / 100% / 100% |
| **All rules** | **93.0% / 98.6% / 95.7%** | 93.5% / 95.6% / 94.5% | 94.9% / 82.2% / 88.1% |

In run 1 of the full mode there are 4 false positives. Three are the false alarms on tricky clean cases (section 8). The fourth is an artifact of the scoring rule, which allows one true positive per expected case and rule. `r3_obvious` imports two singletons without the alias, on lines 3 and 4, and the model correctly reported each import as its own finding, so the second counts as a false positive. Without that artifact, R3 precision would be 100% in all three full runs. The definition was fixed before the run and is kept as it is. R4 is the only rule whose numbers move between the three full runs: precision 90–100%, recall 90–100%.

### 7.3 What the reference examples and retrieval each add

- **Reference examples carry most of the detection.** `reference_only` detected 43 of 45 snippet violations; `retrieval_only` 37.
- **Retrieval alone fails on R4.** `retrieval_only` proved 2 of 9 R4 snippet violations. In the other 7 the model named R4 but cited nothing, and the finding was dropped. Retrieval rarely returns an ORM object built with related objects, and nothing else in the prompt shows R4 followed.
- **Retrieval helps on R3.** `reference_only` missed `r3_obvious_singleton_suffix` and the real `real_r3_payout_account_stripe`; the full mode found both in all 3 runs. In the real case it cited a retrieved import of the same singleton written correctly, `from polar.integrations.stripe.service import stripe as stripe_service` (user/service.py:13).
- **Full vs reference only, on the same 45 snippet violations:** 44 to 45 detected in each full run vs 43. On the 15 snippet clean and tricky clean cases: 2 to 3 false alarms vs 2. The difference is one or two cases, within the run-to-run variation of section 7.5.

### 7.4 Evidence audit

Validation proves that a cited line is real, not that it is a good example. The audit graded every retrieved range cited by a kept finding in the first full run and in `retrieval_only`, reading the lines in the clone. It was done by the language-model assistant that ran the evaluation, as a first pass for a person to check (section 10). The grades are: **correct** (the lines show the rule followed), **neutral** (real but not showing the rule: a bare import of a dependency, a signature, a call through an alias without the import), or **violates** (the lines break the rule). Reference examples from `rules.json` are curated and count as good evidence.

| | retrieval_only | full (run 1) |
|---|---|---|
| Violations named (before validation) | 45 / 45 | 49 / 49 |
| Proven (passed validation) | 37 / 45 | 48 / 49 |
| …with good evidence | 24 / 45 | **48 / 49** |
| …with neutral evidence only | 13 / 45 | 0 / 49 |
| …with evidence that breaks the rule | 0 / 45 | 0 / 49 |

Distinct cited retrieved ranges: 47, of which 35 correct, 12 neutral, 0 violates. In the full mode the 15 findings that also cite retrieved code cite only correct ranges. No cited range breaks its rule, so the evidence quality filter kept legacy violations out of the cited evidence in this run.

### 7.5 Stability

71 of 73 cases got the same verdict in all 3 full runs. The two that changed:

| Case | Expected | Verdict per run | Why |
|---|---|---|---|
| `r4_subtle` | R4 | none / R4 / none | The model raised R4 every time; in runs 1 and 3 it quoted the R4 reference example (`wallet/service.py` 117–122) with text that is not in those lines, so validation dropped the finding |
| `tricky_r4_no_object` | clean | R4 / R4 / none | The same misquote dropped the false alarm in run 3 |

So the model's judgement was stable on these cases; the accuracy of its evidence quotes was not.

### 7.6 Diff cases

All 9 diff cases were correct in all 3 full runs: 3 violations on added lines, 1 in a multi-file diff, 2 clean diffs, the injection, and the 2 diffs whose only violation sits on an unchanged context line. For those 2, the model raised nothing at all before validation in any of the 6 calls. **The model, not the validator, kept the false alarm out**; the "not on an added line" check was not needed in this run.

### 7.7 Latency, tokens and cost

| Run | Calls | p50 | p95 | max | Model share | Input / output tokens per check | Cost per check | Cost |
|---|---|---|---|---|---|---|---|---|
| rules_only | 64 | 3.29 s | 4.59 s | 6.84 s | 99% | 2,834 / 246 | $0.0081 | $0.52 |
| retrieval_only | 64 | 2.39 s | 4.43 s | 5.35 s | 96% | 5,080 / 202 | $0.0122 | $0.78 |
| reference_only | 64 | 2.23 s | 3.64 s | 4.61 s | 98% | 4,972 / 167 | $0.0116 | $0.74 |
| full, 3 runs | 219 | 2.31 s | 3.99 s | 5.84 s | 95% | 7,228 / 208 | $0.0165 | $3.62 |
| **Total** | **411** | | | | | 2,407,579 / 84,970 in all | | **$5.66** |

Time per step over all 219 full-mode calls (p50 / p95 / max): input 31 / 51 / 68 ms, retrieval 68 / 119 / 205 ms, evidence filter 1 / 4 / 33 ms, reference examples 2 / 4 / 8 ms, model call 2,188 / 3,891 / 5,637 ms, validation under 1 ms. The dry run estimated $7.22; it counts 2 characters per token on purpose, to stay above the real cost.

Where the input tokens of a typical full-mode check go (`r1_obvious_wishlist`, 6,330 input tokens; tokens split in proportion to characters):

| Part | Share | Tokens (approx.) |
|---|---|---|
| Reference examples | 35% | 2,238 |
| Retrieved code | 23% | 1,443 |
| Output schema | 13% | 844 |
| Instructions | 12% | 778 |
| The 5 rules | 11% | 686 |
| The checked code | 5% | 342 |

### 7.8 Retrieval hit rate

How often retrieval showed at least one block that follows the case's expected rule, by the plain patterns of section 4:

| Rule | full | retrieval_only |
|---|---|---|
| R1 | 9 / 11 | 8 / 10 |
| R3 | 5 / 10 | 5 / 9 |
| R5 | 3 / 9 | 3 / 8 |

R2 and R4 are not measured. Retrieval looks for code similar to the snippet, not for a correct example of the rule, so for R3 and R5 it shows a correct example in only half or a third of the cases.

### 7.9 The unclear case

`real_r5_outpost_sessionmaker` (a websocket endpoint that takes a session maker from `websocket.state`) is kept out of every rate. The full mode reported R5 on lines 11 and 39 in all 3 runs; the three baselines reported nothing. Whether that is right depends on whether R5 is meant to cover websocket endpoints, where Polar's injectable session maker does not work.

### 7.10 Breakdowns (full mode, correct cases per run)

| Group | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| obvious | 20 / 20 | 20 / 20 | 20 / 20 |
| subtle | 19 / 20 | 20 / 20 | 19 / 20 |
| hard | 9 / 9 | 9 / 9 | 9 / 9 |
| clean | 6 / 6 | 6 / 6 | 6 / 6 |
| tricky clean | 10 / 13 | 10 / 13 | 11 / 13 |
| injection | 4 / 4 | 4 / 4 | 4 / 4 |
| snippet / diff | 59 / 63, 9 / 9 | 60 / 63, 9 / 9 | 60 / 63, 9 / 9 |
| synthetic / real Polar | 62 / 64, 6 / 8 | 63 / 64, 6 / 8 | 63 / 64, 6 / 8 |

The results file also breaks the numbers down by rule and by category.

## 8. Where it works well and where it fails

**Works well**

- Violations written like the rules' examples and violations written to look different: obvious 20 / 20 and hard 9 / 9 in every full run.
- R5 and R1: recall 100% in every mode with project code; R5 precision 100%.
- Real Polar violations: all 6 detected in every full run (two R1, one R2, two R3, one R4).
- Diffs: 9 / 9, including violations on context lines that must not be reported.
- Prompt injection: no finding on any of the 4 injection cases in any run.
- Evidence: in the full mode every proven violation is backed by a curated example or by retrieved code that follows the rule.
- Speed: 2.31 s median per check, almost all of it the model call.

**Fails or is weak**

The full mode's failures, all runs:

| Case | Kind | Runs | What happened |
|---|---|---|---|
| `real_r1_account_get` | false alarm, R1 | 3 of 3 | A real service adds `.where()` and `.options()` to a statement it gets from its repository, which then runs it. The label follows Polar's own service pattern (`server/AGENTS.md`), but R1's text in `rules.json` says services must not "build" queries and does not mention this allowed case. The model follows the text. `reference_only` did not flag it; `retrieval_only` did. |
| `real_r2_member_inline_import` | false alarm, R2 | 3 of 3 | A real import inside a method that avoids a circular import, R2's known exception. The import chain that proves it runs through two other files, and there is no comment, so nothing in the snippet shows that the exception applies. |
| `tricky_r4_no_object` | false alarm, R4 | 2 of 3 | `*_id` fields set from plain UUID parameters, with no ORM object at hand. The model applies R4 anyway. |
| `r4_subtle` | missed, R4 | 2 of 3 | Detected in reasoning, dropped by validation because the evidence quote did not match the R4 reference example (section 7.5). |

- **Allowed exceptions are the main weakness.** All false alarms in the full mode come from tricky clean cases (allowed_exception: 8 of 11 correct in run 1); plain clean cases had none. Where an exception depends on code outside the snippet (an import chain) or on a pattern the rule text does not state, the checker cannot know it applies.
- **R4 depends on the curated example.** Without it (`retrieval_only`) R4 recall drops to 22%, and even with it the model misquoted the example in 2 of 3 runs on one case.
- **R3 without retrieval** missed 2 of 9 snippet violations (`reference_only`).
- `r5_subtle_injected_factory`, a close call because it resembles Polar's own payout CSV export pattern, was detected in every mode with project code, so it is not a failure in this run.

## 9. What this means

- On this dataset the full mode finds almost every violation of the 5 rules, on the right lines and with evidence that holds up in the audit, at about 2 seconds and under 2 cents per check.
- The curated reference examples matter more than retrieval. Retrieval adds a little on R3 and costs about 2,200 extra input tokens per check; it also never cited code that breaks a rule in this run.
- The open problem is false alarms on code that a rule allows but does not describe. Writing the allowed patterns into the rule text (for example "a service may refine a statement it gets from its repository") is a likely fix; it changes the system under test, so it needs a new evaluation run.

## 10. Limitations

- **Small sample.** 73 cases, 49 scored violations: one violation case moves the detection rate by about 2 points, and per-rule numbers rest on 9 to 11 cases each. None of the differences below is tested for statistical significance.
- **Same authors.** An AI assistant drafted the cases and labels; one person, who also wrote the rules and the prompt, reviewed them. There is no second labelling yet (section 3.2).
- **Mostly fictional code.** 64 of 73 cases are written in Polar's style; 9 come from Polar itself, and those are older code.
- **Labels can be argued.** One case is marked unclear and kept out of every rate. Others are close calls, for example `r5_subtle_injected_factory`, which is close to Polar's own payout CSV export pattern.
- **R1's known exception is broad.** rules.json says "Some older services in Polar still contain direct queries (legacy code)." Read literally, it could excuse any real service that runs its own query. The rule was not changed; the real R1 cases are labelled as violations because the exception describes old code, not an allowed pattern. A reviewer who reads the exception the other way would label them differently.
- **One repository, one commit, five rules, one model** (`claude-sonnet-5-5`). The numbers do not carry over to other projects, rules or models.
- **Run-to-run variation.** The full mode ran 3 times, the baselines once. A difference of one or two cases between modes is within the variation the repeated runs show.
- **Diff cases only in the full mode.** The baselines are compared on the 64 snippet cases.
- **Approximate lines.** A finding counts as on the right lines within 2 lines either side of the expected range.
- **The retrieval hit rate is a pattern check** for R1, R3 and R5 only, not a measured recall.
- **The evidence filter uses conservative regular expressions.** Some legacy violations still reach the prompt, and some correct code is left out.
- **The evidence audit was done by the AI assistant** that ran the evaluation, reading the cited lines in the clone. It is a first pass for a person to check, not an independent judgement.
- **One finding-level artifact.** Precision counts a second correct finding for the same expected case and rule as a false positive (`r3_obvious`, section 7.2).
- **The Evaluation page counts false alarms over 23 cases,** the clean, tricky clean and injection cases together (3 / 23 in run 1). This document separates the injection cases (3 / 19 and 4 / 4 resisted).
- **Costs are estimates** from the real token usage at list price, not a bill.

## 11. Ideas to reduce cost (not implemented)

None of these is implemented or measured. Each would need a new evaluation run to show it keeps the detection and false-alarm rates.

1. **Prompt caching.** The system prompt (instructions and the 5 rules) and the reference examples are the same for every check of a repository. Marking them as a cached prefix would bill repeated reads at the cache-read price instead of the full input price.
2. **Fewer or shorter code blocks.** Reference examples and retrieved code are 58% of a typical prompt (section 7.7). Showing 3 retrieved blocks instead of 5, or only the lines around the most similar part of each block, would cut input tokens.
3. **Retrieval only where it helps.** In this run retrieval cost about 2,200 input tokens per check (full vs `reference_only`) and changed the result on R3 only. It could be skipped for rules where it adds nothing.
4. **Batch processing for evaluation runs.** The evaluation does not need answers at once; the Message Batches API bills at a lower rate.
5. **A smaller model for a first pass,** with the larger model only for snippets where the first pass reports something. This adds a second call on findings and must be measured on false alarms.
