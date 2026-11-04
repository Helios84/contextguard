// Helpers shared by History, the sidebar's recent checks and the stats row.
import { useCallback } from 'react';
import { useNavigate } from 'react-router';
import { useAppState } from './AppState.jsx';

const EARLIER_SESSION =
  'Opening checks from earlier sessions arrives in a later phase, when history is stored by the backend.';

// Accepted and dismissed counts for one history entry.
export function countDecisions(entry, decisions) {
  if (!entry.check) return { accepted: entry.accepted, dismissed: entry.dismissed };
  const made = Object.values(decisions[entry.check.id] ?? {});
  return {
    accepted: made.filter((d) => d === 'accepted').length,
    dismissed: made.filter((d) => d === 'dismissed').length,
  };
}

// All Accept and Dismiss decisions across the history.
export function totalDecisions(history, decisions) {
  return history.reduce((sum, entry) => {
    const { accepted, dismissed } = countDecisions(entry, decisions);
    return sum + accepted + dismissed;
  }, 0);
}

// Opens a history entry on Results, or explains why an old one cannot open.
export function useOpenEntry() {
  const navigate = useNavigate();
  const { openCheck, notify } = useAppState();
  return useCallback(
    (entry) => {
      if (entry.check) {
        openCheck(entry.check);
        navigate('/results');
      } else {
        notify(EARLIER_SESSION);
      }
    },
    [navigate, openCheck, notify],
  );
}
