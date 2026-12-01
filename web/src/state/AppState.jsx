// Shared state for the whole app.
//
// Both modes run the same flow and show the same Results screen; only the
// answering side differs:
// - Live mode (VITE_BACKEND_MODE=live): every check (snippet, diff or pull
//   request) goes to the local backend. Live checks and their decisions are
//   also saved in this browser (see liveHistoryStore.js), so History survives
//   a reload.
// - Mock mode (the default, and the Vercel site): demoBackend.js replays the
//   real saved results of a few samples and sends nothing. History starts
//   with those saved checks; everything is kept in memory only.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { backend, IS_LIVE } from '../api/backend.js';
import { DEMO_HEALTH, DEMO_REPOS, DEMO_RULES, demoBackend, demoHistory, demoSamples } from '../api/demoBackend.js';
import { LIVE_SAMPLE_DIFF, LIVE_SAMPLE_SNIPPET } from '../data/liveSample.js';
import {
  clearLiveHistory,
  highestCheckNumber,
  loadLiveHistory,
  saveLiveHistory,
} from './liveHistoryStore.js';

const AppStateContext = createContext(null);

// The one place that decides who answers: the backend, or the saved demo results.
const api = IS_LIVE ? backend : demoBackend;

// History and decisions at startup. Live mode starts from the checks saved in
// this browser (none the first time); mock mode from the saved demo checks.
function loadStartingHistory() {
  return IS_LIVE ? loadLiveHistory() : { history: demoHistory(), decisions: {} };
}

function firstLine(text) {
  return text.trim().split('\n')[0];
}

// status: 'mock' | 'connecting' | 'connected' | 'unreachable'. Mock mode starts
// with the repository and rules of the saved run.
const INITIAL_BACKEND = IS_LIVE
  ? { status: 'connecting', health: null, repos: [], rules: null, error: null }
  : { status: 'mock', health: DEMO_HEALTH, repos: DEMO_REPOS, rules: DEMO_RULES, error: null };

const FIRST_DRAFTS = IS_LIVE
  ? { snippet: LIVE_SAMPLE_SNIPPET, diff: LIVE_SAMPLE_DIFF }
  : { snippet: demoSamples('snippet')[0]?.code ?? '', diff: demoSamples('diff')[0]?.code ?? '' };

// A pull request as a check keeps it: what the results header and History show.
function prOf(pull) {
  return {
    number: pull.number,
    title: pull.title,
    html_url: pull.html_url,
    author: pull.author ?? null,
    github_repo: pull.github_repo ?? null,
  };
}

export function AppStateProvider({ children }) {
  const [start] = useState(loadStartingHistory);
  const [inputMode, setInputMode] = useState('snippet');
  const [drafts, setDrafts] = useState(FIRST_DRAFTS);
  // The pull request picked on the pull request tab (its number), kept across pages.
  const [pickedPr, setPickedPr] = useState(null);
  const [currentCheck, setCurrentCheck] = useState(null);
  const [history, setHistory] = useState(start.history);
  // Decisions per check: { [checkId]: { [findingId]: 'accepted' | 'dismissed' } }
  // For a live check, findingId is the finding's index in the result.
  const [decisions, setDecisions] = useState(start.decisions);
  const [toast, setToast] = useState(null);
  const [backendState, setBackendState] = useState(INITIAL_BACKEND);
  const [selectedRepo, setSelectedRepo] = useState(IS_LIVE ? null : DEMO_HEALTH.repo);
  const [liveRunning, setLiveRunning] = useState(false);
  // Continue after the highest saved id, so a new check never reuses one.
  const checkCounter = useRef(highestCheckNumber(start.history));
  // Finished checks by id, for rule lookups (includes the restored or saved ones).
  const [liveChecks] = useState(
    () => new Map(start.history.filter((entry) => entry.check?.live).map((entry) => [entry.id, entry.check])),
  );

  // Live mode: keep the saved copy in step with History and the decisions.
  useEffect(() => {
    if (IS_LIVE) saveLiveHistory(history, decisions);
  }, [history, decisions]);

  // Live mode: ask the backend for its status, repositories and rules.
  const loadBackend = useCallback(async () => {
    try {
      const health = await backend.health();
      const [repoList, ruleSet] = await Promise.all([backend.repos(), backend.rules(health.repo)]);
      setBackendState({ status: 'connected', health, repos: repoList.repos, rules: ruleSet, error: null });
      setSelectedRepo((current) => current ?? health.repo);
    } catch (error) {
      setBackendState((state) => ({ ...state, status: 'unreachable', error: error.message }));
    }
  }, []);

  useEffect(() => {
    if (IS_LIVE) loadBackend();
  }, [loadBackend]);

  // "Retry" after the backend was not reachable.
  const connectBackend = useCallback(() => {
    if (!IS_LIVE) return;
    setBackendState((state) => ({ ...state, status: 'connecting', error: null }));
    loadBackend();
  }, [loadBackend]);

  // Live mode: pick another repository and load its status and rules.
  const selectRepo = useCallback(async (name) => {
    setSelectedRepo(name);
    try {
      const [health, ruleSet] = await Promise.all([api.health(name), api.rules(name)]);
      setBackendState((state) => ({ ...state, health, rules: ruleSet }));
    } catch (error) {
      setBackendState((state) => ({ ...state, status: 'unreachable', error: error.message }));
    }
  }, []);

  const setDraft = useCallback((mode, text) => {
    setDrafts((current) => ({ ...current, [mode]: text }));
  }, []);

  // One check: one request and, in live mode, one model call. inputType is
  // 'snippet', 'diff' or 'pr' (then `pull` is the picked pull request).
  const runCheck = useCallback(
    ({ inputType, code = '', pull = null }) => {
      checkCounter.current += 1;
      const check = {
        id: `check-${checkCounter.current}`,
        live: true,
        demo: !IS_LIVE,
        inputType,
        code: code.replace(/\r\n?/g, '\n'),
        pr: pull ? prOf(pull) : null,
        repo: selectedRepo,
        ranAt: new Date(),
        status: 'running',
        result: null,
        error: null,
        errorData: null,
      };
      setCurrentCheck(check);
      setLiveRunning(true);
      const replace = (next) => setCurrentCheck((current) => (current?.id === check.id ? next : current));
      const request = inputType === 'pr' ? { prNumber: pull.number } : { [inputType]: code };
      api
        .check({ repo: selectedRepo, ...request, retrieval: true })
        .then((result) => {
          const pr = result.pull_request ? prOf(result.pull_request) : check.pr;
          const done = { ...check, pr, status: 'done', result };
          liveChecks.set(check.id, done);
          replace(done);
          // A fresh answer names the backend's current session; if the backend
          // restarted since /api/health was read, take the new session id.
          if (result.backend_session) {
            setBackendState((state) =>
              state.health && state.health.session !== result.backend_session
                ? { ...state, health: { ...state.health, session: result.backend_session } }
                : state,
            );
          }
          // A diff is summed up by the files it checked, a pull request by its number
          // and title, not by a "diff --git" line.
          const files = inputType === 'diff' ? (result.files ?? []).map((file) => file.path) : [];
          const summary = pr ? `#${pr.number} ${pr.title}` : files.length ? files.join(', ') : firstLine(code);
          setHistory((list) => [
            { id: check.id, time: check.ranAt, inputType, summary, findings: result.findings.length, check: done },
            ...list,
          ]);
        })
        .catch((error) =>
          replace({ ...check, status: 'error', error: error.message, errorData: error.data ?? null }),
        )
        .finally(() => setLiveRunning(false));
      return check;
    },
    [selectedRepo, liveChecks],
  );

  // Re-open a check (History → View).
  const openCheck = useCallback((check) => {
    setCurrentCheck(check);
  }, []);

  // decision is 'accepted', 'dismissed', { decision, reason }, or null to undo.
  const decide = useCallback((checkId, findingId, decision) => {
    setDecisions((all) => ({ ...all, [checkId]: { ...all[checkId], [findingId]: decision } }));
  }, []);

  // Live mode: save the decision in the backend's decision log first, then show it.
  // decision null is an undo; the log stays append-only, so it gets its own line.
  // Mock mode keeps the decision in this browser's memory only.
  const decideLive = useCallback(
    async (check, findingIndex, decision, reason) => {
      const sent = decision === null ? 'undo' : decision === 'accepted' ? 'accept' : 'dismiss';
      await api.decide({ checkId: check.result.check_id, findingIndex, decision: sent, reason });
      decide(check.id, String(findingIndex), decision === null ? null : { decision, reason: reason ?? null });
    },
    [decide],
  );

  // Re-run: put an earlier check's input back into New check, on its tab
  // (the code, or the pull request it checked).
  const prepareRerun = useCallback((check) => {
    setInputMode(check.inputType);
    if (check.inputType === 'pr') setPickedPr(check.pr?.number ?? null);
    else setDrafts((current) => ({ ...current, [check.inputType]: check.code }));
  }, []);

  // The rule a decided finding belongs to, for the Evaluation summary.
  const ruleIdOf = useCallback(
    (checkId, findingId) => liveChecks.get(checkId)?.result?.findings[Number(findingId)]?.rule_id,
    [liveChecks],
  );

  // Live mode also forgets the decisions and the saved copy in this browser.
  // The backend's decision log is a separate record and is never touched.
  const clearHistory = useCallback(() => {
    setHistory([]);
    if (IS_LIVE) {
      setDecisions({});
      liveChecks.clear();
      clearLiveHistory();
    }
  }, [liveChecks]);

  const notify = useCallback((message) => setToast({ id: Date.now(), message }), []);
  const closeToast = useCallback(() => setToast(null), []);

  const value = {
    inputMode,
    setInputMode,
    drafts,
    setDraft,
    pickedPr,
    setPickedPr,
    currentCheck,
    runCheck,
    openCheck,
    history,
    clearHistory,
    decisions,
    decide,
    decideLive,
    prepareRerun,
    ruleIdOf,
    toast,
    notify,
    closeToast,
    isLive: IS_LIVE,
    backend: backendState,
    connectBackend,
    selectedRepo,
    selectRepo,
    liveRunning,
    // The backend, or the saved demo answers in mock mode (pull request reads go through it).
    api,
  };

  return <AppStateContext.Provider value={value}>{children}</AppStateContext.Provider>;
}

export function useAppState() {
  const value = useContext(AppStateContext);
  if (!value) throw new Error('useAppState must be used inside AppStateProvider');
  return value;
}
