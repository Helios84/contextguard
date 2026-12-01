// Helpers shared by History, the sidebar's recent checks, Results and the stats row.
import { useCallback } from 'react';
import { useNavigate } from 'react-router';
import { useAppState } from './AppState.jsx';
import { decisionsOfCheck } from './decisions.js';

const EARLIER_SESSION =
  'Opening checks from earlier sessions arrives in a later phase, when history is stored by the backend.';

// Accepted and dismissed counts for one history entry.
export function countDecisions(entry, decisions) {
  if (!entry.check) return { accepted: entry.accepted, dismissed: entry.dismissed };
  const made = decisionsOfCheck(decisions, entry.check.id);
  return {
    accepted: made.filter((d) => d.decision === 'accepted').length,
    dismissed: made.filter((d) => d.decision === 'dismissed').length,
  };
}

// All Accept and Dismiss decisions across the history.
export function totalDecisions(history, decisions) {
  return history.reduce((sum, entry) => {
    const { accepted, dismissed } = countDecisions(entry, decisions);
    return sum + accepted + dismissed;
  }, 0);
}

// The page of one check: /results/<check id>.
export function checkPath(checkId) {
  return `/results/${encodeURIComponent(checkId)}`;
}

// Opens a history entry on its Results page, or explains why an old one cannot open.
export function useOpenEntry() {
  const navigate = useNavigate();
  const { openCheck, notify } = useAppState();
  return useCallback(
    (entry) => {
      if (entry.check) {
        openCheck(entry.check);
        navigate(checkPath(entry.check.id));
      } else {
        notify(EARLIER_SESSION);
      }
    },
    [navigate, openCheck, notify],
  );
}

// A check can be run again when its input was kept: the code of a snippet or a
// diff, or the number of a pull request.
export function canRerun(check) {
  if (!check) return false;
  if (check.inputType === 'pr') return Number.isInteger(check.pr?.number);
  return typeof check.code === 'string' && (check.inputType === 'snippet' || check.inputType === 'diff');
}

// Re-run: New check opens on the right tab with the old code, or with the same
// pull request picked. Nothing is sent until the user presses Check.
export function useRerun() {
  const navigate = useNavigate();
  const { prepareRerun } = useAppState();
  return useCallback(
    (check) => {
      if (!canRerun(check)) return;
      prepareRerun(check);
      navigate('/');
    },
    [navigate, prepareRerun],
  );
}
