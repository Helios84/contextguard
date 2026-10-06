// Shared state for the whole prototype, kept in memory only.
// A page refresh resets the demo on purpose.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  ANALYZE_DELAY_MS,
  FINDINGS,
  MOCK_DURATION_SECONDS,
  MOCK_HISTORY,
  RULES,
  SAMPLE_DIFF,
  SAMPLE_SNIPPET,
} from '../data/mockData.js';

const AppStateContext = createContext(null);

function loadMockHistory() {
  return MOCK_HISTORY.map((entry) => ({
    ...entry,
    time: new Date(Date.now() - entry.minutesAgo * 60_000),
  }));
}

function firstLine(text) {
  return text.trim().split('\n')[0];
}

export function AppStateProvider({ children, analyzeDelayMs = ANALYZE_DELAY_MS }) {
  const [rules, setRules] = useState(() => RULES.map((rule) => ({ ...rule })));
  const [repoIndexed, setRepoIndexed] = useState(true);
  const [inputMode, setInputMode] = useState('snippet');
  const [drafts, setDrafts] = useState({ snippet: SAMPLE_SNIPPET, diff: SAMPLE_DIFF });
  const [currentCheck, setCurrentCheck] = useState(null);
  const [resultsView, setResultsView] = useState('findings');
  const [history, setHistory] = useState(loadMockHistory);
  // Decisions per check: { [checkId]: { [findingId]: 'accepted' | 'dismissed' } }
  const [decisions, setDecisions] = useState({});
  const [toast, setToast] = useState(null);
  const analyzeTimer = useRef(null);
  const checkCounter = useRef(0);

  useEffect(() => () => clearTimeout(analyzeTimer.current), []);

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

  // Runs a mock check. A diff without a hunk header is treated as unreadable.
  const runCheck = useCallback(
    ({ inputType, code }) => {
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
    [enabledRules, analyzeDelayMs],
  );

  // Re-open a check from this session (History → View).
  const openCheck = useCallback((check) => {
    clearTimeout(analyzeTimer.current);
    setCurrentCheck(check);
    setResultsView('findings');
  }, []);

  // decision is 'accepted', 'dismissed', or null to undo.
  const decide = useCallback((checkId, findingId, decision) => {
    setDecisions((all) => ({ ...all, [checkId]: { ...all[checkId], [findingId]: decision } }));
  }, []);

  const clearHistory = useCallback(() => setHistory([]), []);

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
    toast,
    notify,
    closeToast,
  };

  return <AppStateContext.Provider value={value}>{children}</AppStateContext.Provider>;
}

export function useAppState() {
  const value = useContext(AppStateContext);
  if (!value) throw new Error('useAppState must be used inside AppStateProvider');
  return value;
}
