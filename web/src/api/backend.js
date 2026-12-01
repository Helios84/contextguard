// The only place the interface talks to the Python backend.
//
// Live mode is switched on by VITE_BACKEND_MODE=live, which is set only in
// web/.env.development.local (gitignored). Every other build — the tests by
// default and the Vercel site — is mock mode: the app replays saved results
// (demoBackend.js) and this module never calls fetch. The Vite dev server forwards /api to the
// backend at 127.0.0.1:8000, so the browser never needs the backend address,
// and the API key stays in the backend.

export const IS_LIVE = import.meta.env.VITE_BACKEND_MODE === 'live';

export const START_COMMAND = 'python -m backend.api';
const UNREACHABLE = `The backend is not reachable. Start it with: ${START_COMMAND}`;

// Written out twice on purpose: in a mock build this whole expression is
// folded to null, so the built site holds no backend path at all.
const API_BASE = import.meta.env.VITE_BACKEND_MODE === 'live' ? '/api' : null;

export class BackendError extends Error {
  // data: the error body's other fields, e.g. { code, reset_at } for a GitHub rate
  // limit or { code, sizes } for a pull request that is too large.
  constructor(message, { status = null, unreachable = false, data = null } = {}) {
    super(message);
    this.name = 'BackendError';
    this.status = status;
    this.unreachable = unreachable;
    this.data = data;
  }
}

async function request(path, body) {
  if (API_BASE === null) throw new BackendError('Mock mode never calls the backend.');
  let response;
  try {
    response = await fetch(
      API_BASE + path,
      body === undefined
        ? undefined
        : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
    );
  } catch {
    throw new BackendError(UNREACHABLE, { unreachable: true });
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    if (typeof data?.detail === 'string') {
      throw new BackendError(data.detail, { status: response.status, data });
    }
    // Without JSON, the answer came from the dev server's proxy: the backend is down.
    throw new BackendError(UNREACHABLE, { status: response.status, unreachable: true });
  }
  if (data === null) throw new BackendError('The backend sent an answer that could not be read.');
  return data;
}

function checkBody({ repo, snippet, diff, prNumber, retrieval }) {
  if (prNumber !== undefined) return { repo, pr_number: prNumber, retrieval };
  return diff === undefined ? { repo, snippet, retrieval } : { repo, diff, retrieval };
}

export const backend = {
  health: (repo) => request(repo ? `/health?repo=${encodeURIComponent(repo)}` : '/health'),
  repos: () => request('/repos'),
  rules: (repo) => request(`/rules?repo=${encodeURIComponent(repo)}`),
  // Exactly one of snippet, diff or prNumber.
  check: ({ repo, snippet, diff, prNumber, retrieval = true }) =>
    request('/check', checkBody({ repo, snippet, diff, prNumber, retrieval })),
  decide: ({ checkId, findingIndex, decision, reason }) =>
    request('/decisions', { check_id: checkId, finding_index: findingIndex, decision, reason }),
  // Pull requests: the backend reads them from GitHub (read-only); the browser never does.
  githubPulls: (repo) => request(`/github/pulls?repo=${encodeURIComponent(repo)}`),
  githubPull: (repo, number) =>
    request(`/github/pulls/${encodeURIComponent(String(number))}?repo=${encodeURIComponent(repo)}`),
};
