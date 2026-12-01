// Results of a check (LiveResults), or an invitation when there is none.
// Live checks and the saved demo checks of mock mode use the same screen.
import { ScanLine } from 'lucide-react';
import { useEffect } from 'react';
import { useNavigate, useParams } from 'react-router';
import EmptyState from '../components/EmptyState.jsx';
import { useAppState } from '../state/AppState.jsx';
import { useOpenEntry } from '../state/historyEntries.js';
import LiveResults from './LiveResults.jsx';

export default function Results() {
  const navigate = useNavigate();
  const { checkId } = useParams();
  const { currentCheck, history, openCheck } = useAppState();
  const openEntry = useOpenEntry();

  // /results/<id> opens that check from History; /results shows the current one.
  const check = checkId
    ? currentCheck?.id === checkId
      ? currentCheck
      : (history.find((entry) => entry.id === checkId)?.check ?? null)
    : currentCheck;

  useEffect(() => {
    if (check && check.id !== currentCheck?.id) openCheck(check);
  }, [check, currentCheck, openCheck]);

  if (check) return <LiveResults check={check} />;

  const latest = history.find((entry) => entry.check);
  return (
    <div className="page">
      <header className="page__header">
        <h1>Results</h1>
      </header>
      {checkId ? (
        <EmptyState
          title="This check is not in this browser"
          icon={<ScanLine size={28} aria-hidden="true" />}
          action={
            <button type="button" className="button button--primary" onClick={() => navigate('/history')}>
              Go to History
            </button>
          }
        >
          <p>Checks are kept only in the browser that ran them. This one may have been cleared, or the link comes from another browser.</p>
        </EmptyState>
      ) : (
        <EmptyState
          title={latest ? 'No check open' : 'No check yet'}
          icon={<ScanLine size={28} aria-hidden="true" />}
          action={
            <div className="button-row button-row--center">
              {latest && (
                <button type="button" className="button button--primary" onClick={() => openEntry(latest)}>
                  Open latest check
                </button>
              )}
              <button
                type="button"
                className={`button ${latest ? 'button--secondary' : 'button--primary'}`}
                onClick={() => navigate('/')}
              >
                Go to New check
              </button>
            </div>
          }
        >
          <p>Run a check to see where your code differs from this project’s rules, with examples from the repository.</p>
        </EmptyState>
      )}
    </div>
  );
}
