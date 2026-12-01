// Past checks, newest first: mock entries plus every check run in this session
// (live mode: also the checks saved in this browser). Each row is named by
// what was checked ("Snippet · GiftCardService"), tagged with its result and
// decisions, and can be opened or re-run.
import { History as HistoryIcon } from 'lucide-react';
import { useNavigate } from 'react-router';
import DemoControls from '../components/DemoControls.jsx';
import EmptyState from '../components/EmptyState.jsx';
import { useAppState } from '../state/AppState.jsx';
import { canRerun, countDecisions, useOpenEntry, useRerun } from '../state/historyEntries.js';
import { checkTitle, resultTags } from '../utils/checkTitle.js';
import { formatTime } from '../utils/format.js';

function ResultTags({ entry }) {
  return (
    <span className="tags">
      {resultTags(entry).map((tag) => (
        <span key={tag} className={`tag ${tag === 'No confident finding' ? 'tag--clean' : 'tag--violation'}`}>
          {tag}
        </span>
      ))}
    </span>
  );
}

function DecisionTags({ accepted, dismissed }) {
  if (!accepted && !dismissed) return <span className="muted">—</span>;
  return (
    <span className="tags">
      {accepted > 0 && (
        <span className="tag tag--accepted">
          Accepted <span data-testid="accepted-count">{accepted}</span>
        </span>
      )}
      {dismissed > 0 && (
        <span className="tag tag--dismissed">
          Dismissed <span data-testid="dismissed-count">{dismissed}</span>
        </span>
      )}
    </span>
  );
}

export default function History() {
  const navigate = useNavigate();
  const { history, decisions, clearHistory, isLive } = useAppState();
  const view = useOpenEntry();
  const rerun = useRerun();

  return (
    <div className="page">
      <header className="page__header">
        <h1>History</h1>
        <p className="page__subtitle">
          Every check and the decisions made on its findings.
          {isLive && ' Kept in this browser only.'}
        </p>
      </header>

      {history.length === 0 ? (
        <EmptyState
          title="No checks yet"
          icon={<HistoryIcon size={28} aria-hidden="true" />}
          action={
            <button type="button" className="button button--primary" onClick={() => navigate('/')}>
              Go to New check
            </button>
          }
        >
          <p>Run your first check to see it here</p>
        </EmptyState>
      ) : (
        <div className="panel panel--flush panel--table">
          <table className="table table--history">
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Check</th>
                <th scope="col">Result</th>
                <th scope="col">Decisions</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {history.map((entry) => {
                const { accepted, dismissed } = countDecisions(entry, decisions);
                const demo = isLive && !entry.check?.live;
                return (
                  <tr key={entry.id} data-testid="history-row">
                    <td className="table__time">{formatTime(entry.time)}</td>
                    <td className="table__wrap">
                      <span className="history__title">{checkTitle(entry)}</span>
                      {demo && <span className="history__demo"> · Demo data</span>}
                    </td>
                    <td className="table__wrap">
                      <ResultTags entry={entry} />
                    </td>
                    <td>
                      <DecisionTags accepted={accepted} dismissed={dismissed} />
                    </td>
                    <td className="num table__actions">
                      <button type="button" className="button button--text" onClick={() => view(entry)}>
                        View
                      </button>
                      {canRerun(entry.check) && (
                        <button type="button" className="button button--text" onClick={() => rerun(entry.check)}>
                          Re-run
                        </button>
                      )}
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
