// Live mode only: keeps the live checks (snippet, result with findings and
// evidence) and the Accept / Dismiss decisions on them in this browser's
// localStorage, so History survives a reload. Mock mode never uses it.
//
// Storage can be missing or blocked (private window, disabled site data, a
// full quota), and even reading `localStorage` can throw. Every access is
// wrapped, so the app then simply keeps its history in memory. This is a
// convenience copy for the viewer only: the backend's decision log
// (data/logs/decisions.jsonl) is the record, and nothing here touches it.

export const STORAGE_KEY = 'contextguard.liveHistory.v1';
export const MAX_SAVED_CHECKS = 30; // a check with its evidence is roughly 10-40 KB

function storage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function isLiveEntry(entry) {
  return (
    entry &&
    typeof entry.id === 'string' &&
    entry.check?.live === true &&
    entry.check.id === entry.id &&
    typeof entry.check.code === 'string' &&
    Array.isArray(entry.check.result?.findings)
  );
}

function revive(entry) {
  return {
    ...entry,
    time: new Date(entry.time),
    check: { ...entry.check, ranAt: new Date(entry.check.ranAt) },
  };
}

// { history, decisions } saved earlier, or empty lists when there is none or it is unreadable.
export function loadLiveHistory() {
  const empty = { history: [], decisions: {} };
  try {
    const raw = storage()?.getItem(STORAGE_KEY);
    if (!raw) return empty;
    const data = JSON.parse(raw);
    if (data?.version !== 1 || !Array.isArray(data.history)) return empty;
    const history = data.history.filter(isLiveEntry).map(revive);
    const ids = new Set(history.map((entry) => entry.id));
    const decisions = {};
    for (const [checkId, perCheck] of Object.entries(data.decisions ?? {})) {
      if (ids.has(checkId) && perCheck && typeof perCheck === 'object') decisions[checkId] = perCheck;
    }
    return { history, decisions };
  } catch {
    return empty;
  }
}

// Saves the live entries of `history` (newest first) and their decisions.
export function saveLiveHistory(history, decisions) {
  try {
    const store = storage();
    if (!store) return;
    const live = history.filter(isLiveEntry).slice(0, MAX_SAVED_CHECKS);
    const ids = new Set(live.map((entry) => entry.id));
    const kept = Object.fromEntries(Object.entries(decisions).filter(([checkId]) => ids.has(checkId)));
    store.setItem(STORAGE_KEY, JSON.stringify({ version: 1, history: live, decisions: kept }));
  } catch {
    // Storage full or blocked: the history stays in memory for this page.
  }
}

export function clearLiveHistory() {
  try {
    storage()?.removeItem(STORAGE_KEY);
  } catch {
    // Nothing to clear when storage is unavailable.
  }
}

// The highest N among ids like "check-N", so new checks never reuse a saved id.
export function highestCheckNumber(history) {
  let highest = 0;
  for (const entry of history) {
    const match = /^check-(\d+)$/.exec(entry.id);
    if (match) highest = Math.max(highest, Number(match[1]));
  }
  return highest;
}
