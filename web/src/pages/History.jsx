// Past checks, newest first: mock entries plus every check run in this session.
import { useNavigate } from 'react-router';
import DemoControls from '../components/DemoControls.jsx';
import EmptyState from '../components/EmptyState.jsx';
import { INPUT_TYPE_LABELS } from '../data/mockData.js';
import { useAppState } from '../state/AppState.jsx';
import { formatTime } from '../utils/format.js';

// Accepted and dismissed counts for one history entry.
function countDecisions(entry, decisions) {
  if (!entry.check) return { accepted: entry.accepted, dismissed: entry.dismissed };
  const made = Object.values(decisions[entry.check.id] ?? {});
  return {
    accepted: made.filter((d) => d === 'accepted').length,
    dismissed: made.filter((d) => d === 'dismissed').length,
  };
}

export default function History() {
  const navigate = useNavigate();
  const { history, decisions, clearHistory, openCheck, notify, isLive } = useAppState();

  // In live mode, checks that did not go through the backend are mock data.
  const inputLabel = (entry) =>
    isLive && !entry.check?.live
      ? `${INPUT_TYPE_LABELS[entry.inputType]} · Demo data`
      : INPUT_TYPE_LABELS[entry.inputType];

  function view(entry) {
    if (entry.check) {
      openCheck(entry.check);
      navigate('/results');
    } else {
      notify('Opening checks from earlier sessions arrives in a later phase, when history is stored by the backend.');
    }
  }

  return (
    <div className="page">
      <header className="page__header">
        <h1>History</h1>
        <p className="page__subtitle">Every check and the decisions made on its findings.</p>
      </header>

      {history.length === 0 ? (
        <EmptyState
          title="No checks yet"
          action={
            <button type="button" className="button button--primary" onClick={() => navigate('/')}>
              Go to New check
            </button>
          }
        >
          <p>Run your first check to see it here</p>
        </EmptyState>
      ) : (
        <div className="panel panel--flush">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Input</th>
                <th scope="col">Checked code</th>
                <th scope="col" className="num">Findings</th>
                <th scope="col" className="num">Accepted</th>
                <th scope="col" className="num">Dismissed</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {history.map((entry) => {
                const { accepted, dismissed } = countDecisions(entry, decisions);
                return (
                  <tr key={entry.id} data-testid="history-row">
                    <td>{formatTime(entry.time)}</td>
                    <td>{inputLabel(entry)}</td>
                    <td className="table__wrap"><code className="table__code">{entry.summary}</code></td>
                    <td className="num">{entry.findings === 0 ? 'No finding' : entry.findings}</td>
                    <td className="num" data-testid="accepted-count">{accepted}</td>
                    <td className="num" data-testid="dismissed-count">{dismissed}</td>
                    <td className="num">
                      <button type="button" className="button button--text" onClick={() => view(entry)}>
                        View
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <DemoControls>
        <button type="button" className="button button--demo" onClick={clearHistory} disabled={history.length === 0}>
          Clear history
        </button>
      </DemoControls>
    </div>
  );
}
