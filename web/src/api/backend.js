// The only place the interface talks to the Python backend.
//
// Live mode is switched on by VITE_BACKEND_MODE=live, which is set only in
// web/.env.development.local (gitignored). Every other build — the tests by
// default and the Vercel site — is mock mode: the app shows mock data and
// this module never calls fetch. The Vite dev server forwards /api to the
// backend at 127.0.0.1:8000, so the browser never needs the backend address,
// and the API key stays in the backend.

export const IS_LIVE = import.meta.env.VITE_BACKEND_MODE === 'live';

export const START_COMMAND = 'python -m backend.api';
const UNREACHABLE = `The backend is not reachable. Start it with: ${START_COMMAND}`;

// Written out twice on purpose: in a mock build this whole expression is
// folded to null, so the built site holds no backend path at all.
const API_BASE = import.meta.env.VITE_BACKEND_MODE === 'live' ? '/api' : null;

export class BackendError extends Error {
  constructor(message, { status = null, unreachable = false } = {}) {
    super(message);
    this.name = 'BackendError';
    this.status = status;
    this.unreachable = unreachable;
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
    if (typeof data?.detail === 'string') throw new BackendError(data.detail, { status: response.status });
    // Without JSON, the answer came from the dev server's proxy: the backend is down.
    throw new BackendError(UNREACHABLE, { status: response.status, unreachable: true });
  }
  if (data === null) throw new BackendError('The backend sent an answer that could not be read.');
  return data;
}

export const backend = {
  health: (repo) => request(repo ? `/health?repo=${encodeURIComponent(repo)}` : '/health'),
  repos: () => request('/repos'),
  rules: (repo) => request(`/rules?repo=${encodeURIComponent(repo)}`),
  // Exactly one of snippet or diff.
  check: ({ repo, snippet, diff, retrieval = true }) =>
    request('/check', diff === undefined ? { repo, snippet, retrieval } : { repo, diff, retrieval }),
  decide: ({ checkId, findingIndex, decision, reason }) =>
    request('/decisions', { check_id: checkId, finding_index: findingIndex, decision, reason }),
};
