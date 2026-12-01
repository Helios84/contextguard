// Shared state for the whole app.
//
// Mock mode (the default, and the Vercel site): every check uses mock data,
// and everything is kept in memory only, so a page refresh resets the demo.
// Live mode (VITE_BACKEND_MODE=live): the snippet and diff tabs run a real
// check through the backend; the pull request tab stays on mock data.
// Live checks and their decisions are also saved in this browser (see
// liveHistoryStore.js), so History survives a reload.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { backend, IS_LIVE } from '../api/backend.js';
import { LIVE_SAMPLE_DIFF, LIVE_SAMPLE_SNIPPET } from '../data/liveSample.js';
import {
  ANALYZE_DELAY_MS,
  FINDINGS,
  MOCK_DURATION_SECONDS,
  MOCK_HISTORY,
  RULES,
  SAMPLE_DIFF,
  SAMPLE_SNIPPET,
} from '../data/mockData.js';
import {
  clearLiveHistory,
  highestCheckNumber,
  loadLiveHistory,
  saveLiveHistory,
} from './liveHistoryStore.js';

const AppStateContext = createContext(null);

function loadMockHistory() {
  return MOCK_HISTORY.map((entry) => ({
    ...entry,
    time: new Date(Date.now() - entry.minutesAgo * 60_000),
  }));
}

// History and decisions at startup. Live mode starts from the checks saved in
// this browser (none the first time), so only real checks appear in it.
function loadStartingHistory() {
  return IS_LIVE ? loadLiveHistory() : { history: loadMockHistory(), decisions: {} };
}

function firstLine(text) {
  return text.trim().split('\n')[0];
}

// Backend connection in live mode. status: 'mock' | 'connecting' | 'connected' | 'unreachable'.
const INITIAL_BACKEND = { status: IS_LIVE ? 'connecting' : 'mock', health: null, repos: [], rules: null, error: null };

export function AppStateProvider({ children, analyzeDelayMs = ANALYZE_DELAY_MS }) {
  const [start] = useState(loadStartingHistory);
  const [rules, setRules] = useState(() => RULES.map((rule) => ({ ...rule })));
  const [repoIndexed, setRepoIndexed] = useState(true);
  const [inputMode, setInputMode] = useState('snippet');
  const [drafts, setDrafts] = useState({
    snippet: IS_LIVE ? LIVE_SAMPLE_SNIPPET : SAMPLE_SNIPPET,
    diff: IS_LIVE ? LIVE_SAMPLE_DIFF : SAMPLE_DIFF,
  });
  const [currentCheck, setCurrentCheck] = useState(null);
  const [resultsView, setResultsView] = useState('findings');
  const [history, setHistory] = useState(start.history);
  // Decisions per check: { [checkId]: { [findingId]: 'accepted' | 'dismissed' } }
  // For a live check, findingId is the finding's index in the result.
  const [decisions, setDecisions] = useState(start.decisions);
  const [toast, setToast] = useState(null);
  const [backendState, setBackendState] = useState(INITIAL_BACKEND);
  const [selectedRepo, setSelectedRepo] = useState(null);
  const [liveRunning, setLiveRunning] = useState(false);
  const analyzeTimer = useRef(null);
  // Continue after the highest saved id, so a new check never reuses one.
  const checkCounter = useRef(highestCheckNumber(start.history));
  // Finished live checks by id, for rule lookups (includes the restored ones).
  const [liveChecks] = useState(
    () => new Map(start.history.filter((entry) => entry.check?.live).map((entry) => [entry.id, entry.check])),
  );

  useEffect(() => () => clearTimeout(analyzeTimer.current), []);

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
      const [health, ruleSet] = await Promise.all([backend.health(name), backend.rules(name)]);
      setBackendState((state) => ({ ...state, health, rules: ruleSet }));
    } catch (error) {
      setBackendState((state) => ({ ...state, status: 'unreachable', error: error.message }));
    }
  }, []);

  const enabledRules = useMemo(() => rules.filter((rule) => rule.enabled), [rules]);

  const toggleRule = useCallback((ruleId) => {
    setRules((list) =>
      list.map((rule) => (rule.id === ruleId ? { ...rule, enabled: !rule.enabled } : rule)),
    );
  }, []);

  const setDraft = useCallback((mode, text) => {
    setDrafts((current) => ({ ...current, [mode]: text }));
  }, []);

  // Switch the Results screen to a state. Used by the "Preview state" demo control.
  const showResultsView = useCallback((view) => {
    clearTimeout(analyzeTimer.current);
    setResultsView(view);
  }, []);

  // A real check through the backend: one request, one model call.
  // inputType is 'snippet' or 'diff'.
  const runLiveCheck = useCallback(
    (inputType, code) => {
      checkCounter.current += 1;
      const check = {
        id: `check-${checkCounter.current}`,
        live: true,
        inputType,
        code: code.replace(/\r\n?/g, '\n'),
        repo: selectedRepo,
        ranAt: new Date(),
        status: 'running',
        result: null,
        error: null,
      };
      setCurrentCheck(check);
      setLiveRunning(true);
      const replace = (next) => setCurrentCheck((current) => (current?.id === check.id ? next : current));
      backend
        .check({ repo: selectedRepo, [inputType]: code, retrieval: true })
        .then((result) => {
          const done = { ...check, status: 'done', result };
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
          // A diff is summed up by the files it checked, not by its "diff --git" line.
          const files = inputType === 'diff' ? (result.files ?? []).map((file) => file.path) : [];
          setHistory((list) => [
            {
              id: check.id,
              time: check.ranAt,
              inputType,
              summary: files.length ? files.join(', ') : firstLine(code),
              findings: result.findings.length,
              check: done,
            },
            ...list,
          ]);
        })
        .catch((error) => replace({ ...check, status: 'error', error: error.message }))
        .finally(() => setLiveRunning(false));
      return check;
    },
    [selectedRepo, liveChecks],
  );

  // Runs a mock check. A diff without a hunk header is treated as unreadable.
  const runCheck = useCallback(
    ({ inputType, code }) => {
      if (IS_LIVE && inputType !== 'pr') return runLiveCheck(inputType, code);
      checkCounter.current += 1;
      const readable = inputType !== 'diff' || /^@@ /m.test(code);
      const enabledIds = new Set(enabledRules.map((rule) => rule.id));
      const check = {
        id: `check-${checkCounter.current}`,
        inputType,
        code,
        readable,
        ranAt: new Date(),
        durationSeconds: MOCK_DURATION_SECONDS[inputType],
        findingIds: readable ? FINDINGS.filter((f) => enabledIds.has(f.ruleId)).map((f) => f.id) : [],
      };
      setCurrentCheck(check);
      clearTimeout(analyzeTimer.current);
      setResultsView('analyzing');
      analyzeTimer.current = setTimeout(
        () => setResultsView(readable ? 'findings' : 'error'),
        analyzeDelayMs,
      );
      if (readable) {
        const entry = {
          id: check.id,
          time: check.ranAt,
          inputType,
          summary: firstLine(code),
          findings: check.findingIds.length,
          check,
        };
        setHistory((list) => [entry, ...list]);
      }
      return check;
    },
    [enabledRules, analyzeDelayMs, runLiveCheck],
  );

  // Re-open a check from this session (History → View).
  const openCheck = useCallback((check) => {
    clearTimeout(analyzeTimer.current);
    setCurrentCheck(check);
    setResultsView('findings');
  }, []);

  // decision is 'accepted', 'dismissed', { decision, reason }, or null to undo.
  const decide = useCallback((checkId, findingId, decision) => {
    setDecisions((all) => ({ ...all, [checkId]: { ...all[checkId], [findingId]: decision } }));
  }, []);

  // Live mode: save the decision in the backend's decision log first, then show it.
  // decision null is an undo; the log stays append-only, so it gets its own line.
  const decideLive = useCallback(
    async (check, findingIndex, decision, reason) => {
      const sent = decision === null ? 'undo' : decision === 'accepted' ? 'accept' : 'dismiss';
      await backend.decide({ checkId: check.result.check_id, findingIndex, decision: sent, reason });
      decide(check.id, String(findingIndex), decision === null ? null : { decision, reason: reason ?? null });
    },
    [decide],
  );

  // Re-run: put an earlier check's code back into New check, on its tab.
  const prepareRerun = useCallback((check) => {
    setInputMode(check.inputType);
    setDrafts((current) => ({ ...current, [check.inputType]: check.code }));
  }, []);

  // The rule a decided finding belongs to, for the Evaluation summary.
  const ruleIdOf = useCallback(
    (checkId, findingId) => {
      const live = liveChecks.get(checkId);
      if (live) return live.result.findings[Number(findingId)]?.rule_id;
      return FINDINGS.find((f) => f.id === findingId)?.ruleId;
    },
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
    rules,
    enabledRules,
    toggleRule,
    repoIndexed,
    setRepoIndexed,
    inputMode,
    setInputMode,
    drafts,
    setDraft,
    currentCheck,
    resultsView,
    showResultsView,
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
  };

  return <AppStateContext.Provider value={value}>{children}</AppStateContext.Provider>;
}

export function useAppState() {
  const value = useContext(AppStateContext);
  if (!value) throw new Error('useAppState must be used inside AppStateProvider');
  return value;
}
