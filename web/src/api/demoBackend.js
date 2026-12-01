// Mock mode (the Vercel site, and the app without VITE_BACKEND_MODE=live):
// answers like the backend, from data/demo.json, and never calls fetch.
//
// demo.json is written by `python -m eval.export_demo` from a real evaluation
// run (eval/results/2026-11-30_2147.json): the real repository, its 5 rules,
// and for each sample the answer the live system gave to exactly that input —
// findings, evidence paths and lines, timings and token usage. Nothing is
// invented. Inputs other than the samples get an honest "not available"
// answer; pull requests are only available in live mode. Fields the run did
// not keep (the model's quotes, and the project code of each evidence block,
// which is never stored in this repository) are null; the page links the
// block to GitHub instead.
import DEMO from '../data/demo.json';
import { BackendError } from './backend.js';

export const DEMO_SOURCE = DEMO.source;
export const DEMO_MISSING_FIELDS = DEMO.missing_fields;

export const DEMO_UNKNOWN_INPUT =
  'Mock mode only replays the saved results of its samples, and nothing is sent. Load one of the samples, or run the app in live mode to check your own code.';
export const DEMO_PULL_REQUESTS =
  'Available in live mode: the backend reads pull requests from GitHub. The demo has no saved pull request check, so none is shown here.';

function normalize(code) {
  return (code ?? '').replace(/\r\n?/g, '\n').trim();
}

function copy(value) {
  return JSON.parse(JSON.stringify(value));
}

// The samples for the Load sample menu: { id, tag, title, code, inputType, caseId }.
export const DEMO_SAMPLES = DEMO.samples.map((sample) => ({
  id: sample.id,
  tag: sample.tag,
  title: sample.title,
  code: sample.code,
  inputType: sample.input_type,
  caseId: sample.case_id,
}));

export function demoSamples(inputType) {
  return DEMO_SAMPLES.filter((sample) => sample.inputType === inputType);
}

// The saved sample with exactly this input, or null.
export function demoSampleFor(inputType, code) {
  const wanted = normalize(code);
  return DEMO.samples.find((sample) => sample.input_type === inputType && normalize(sample.code) === wanted) ?? null;
}

function savedResult(sample) {
  return {
    ...copy(sample.result),
    backend_session: DEMO.health.session,
    demo: { case_id: sample.case_id, ran_at: DEMO.source.ran_at, results: DEMO.source.results },
  };
}

export const demoBackend = {
  health: async () => copy(DEMO.health),
  repos: async () => copy(DEMO.repos),
  rules: async () => copy(DEMO.rules),
  check: async ({ snippet, diff, prNumber }) => {
    if (prNumber !== undefined) throw new BackendError(DEMO_PULL_REQUESTS, { status: 422 });
    const inputType = diff === undefined ? 'snippet' : 'diff';
    const sample = demoSampleFor(inputType, diff ?? snippet);
    if (!sample) throw new BackendError(DEMO_UNKNOWN_INPUT, { status: 422 });
    return savedResult(sample);
  },
  // Decisions on demo checks stay in this browser's memory; there is no decision log.
  decide: async ({ decision }) => ({ status: 'kept in this browser', decision }),
  githubPulls: async () => {
    throw new BackendError(DEMO_PULL_REQUESTS, { status: 422 });
  },
  githubPull: async () => {
    throw new BackendError(DEMO_PULL_REQUESTS, { status: 422 });
  },
};

export const DEMO_HEALTH = DEMO.health;
export const DEMO_REPOS = DEMO.repos.repos;
export const DEMO_RULES = DEMO.rules;

// History at start in mock mode: one entry per sample, as saved on the run date.
export function demoHistory() {
  const ranAt = new Date(DEMO.source.ran_at);
  return DEMO.samples.map((sample) => {
    const result = savedResult(sample);
    const id = `demo-${sample.case_id}`;
    const files = sample.input_type === 'diff' ? (result.files ?? []).map((file) => file.path) : [];
    return {
      id,
      saved: true, // came with the demo, not run by this visitor
      time: ranAt,
      inputType: sample.input_type,
      summary: files.length ? files.join(', ') : normalize(sample.code).split('\n')[0],
      findings: result.findings.length,
      check: {
        id,
        live: true,
        demo: true,
        inputType: sample.input_type,
        code: sample.code,
        pr: null,
        repo: DEMO.health.repo,
        ranAt,
        status: 'done',
        result,
        error: null,
        errorData: null,
      },
    };
  });
}
