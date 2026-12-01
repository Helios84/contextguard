// Results of the current check. States: findings, none (no confident finding),
// analyzing, error, plus an invitation when no check has been run yet.
// A real check from the backend is shown by LiveResults instead.
import { ScanLine, ShieldCheck, TriangleAlert } from 'lucide-react';
import { useEffect } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import Badge from '../components/Badge.jsx';
import CodePanel from '../components/CodePanel.jsx';
import DemoControls from '../components/DemoControls.jsx';
import EmptyState from '../components/EmptyState.jsx';
import FindingCard from '../components/FindingCard.jsx';
import { DIFF_FILE, FINDINGS, INPUT_TYPE_LABELS, REPOSITORIES } from '../data/mockData.js';
import { useAppState } from '../state/AppState.jsx';
import { useOpenEntry } from '../state/historyEntries.js';
import LiveResults from './LiveResults.jsx';
import { formatTime, pluralize } from '../utils/format.js';

const VIEWS = [
  { id: 'findings', label: 'Findings' },
  { id: 'none', label: 'No confident finding' },
  { id: 'analyzing', label: 'Analyzing' },
  { id: 'error', label: 'Error' },
];

export default function Results() {
  const navigate = useNavigate();
  const { checkId } = useParams();
  const state = useAppState();
  const { currentCheck, history, openCheck, resultsView, showResultsView, enabledRules, decisions, decide, notify, isLive } =
    state;
  const ruleCount = enabledRules.length;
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

  if (check?.live) return <LiveResults check={check} />;

  if (!check) {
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

  const enabledIds = new Set(enabledRules.map((rule) => rule.id));
  const findings = resultsView === 'findings' ? FINDINGS.filter((f) => enabledIds.has(f.ruleId)) : [];
  const view = resultsView === 'findings' && findings.length === 0 ? 'none' : resultsView;
  const isDiff = check.inputType === 'diff';

  const marks = {};
  for (const finding of findings) {
    const line = finding.inputLine[check.inputType];
    const existing = marks[line];
    marks[line] = {
      kind: existing?.kind === 'violation' ? 'violation' : finding.kind,
      ruleIds: [...(existing?.ruleIds ?? []), finding.ruleId],
    };
  }

  const location = (finding) =>
    isDiff ? `${DIFF_FILE}:${finding.line.diff}` : `Line ${finding.line.snippet}`;

  let summary;
  if (view === 'analyzing') summary = `Checking against ${ruleCount} project rules…`;
  else if (view === 'error') summary = 'Input could not be read · no rules were checked';
  else summary = `Checked against ${ruleCount} project rules · ${pluralize(findings.length, 'finding')} · ${check.durationSeconds} s`;

  return (
    <div className="page">
      <header className="page__header">
        <h1>Results</h1>
        <p className="results-summary">{summary}</p>
        <p className="page__meta">
          {INPUT_TYPE_LABELS[check.inputType]} · {REPOSITORIES[0].label} · {formatTime(check.ranAt)}
        </p>
        {isLive && (
          <p className="demo-label">
            <Badge tone="warning">Demo data</Badge> These results are mock data, not a real check.
          </p>
        )}
      </header>

      {view === 'analyzing' && (
        <EmptyState title="Analyzing" icon={<span className="spinner" aria-hidden="true" />}>
          <p>Retrieving similar code… then checking rules…</p>
        </EmptyState>
      )}

      {view === 'error' && (
        <EmptyState
          tone="warning"
          title="Check did not run"
          icon={<TriangleAlert size={28} aria-hidden="true" />}
          action={
            <button type="button" className="button button--primary" onClick={() => navigate('/')}>
              Back to New check
            </button>
          }
        >
          <p>Couldn’t read that input. Paste a unified diff or a code snippet, then try again.</p>
        </EmptyState>
      )}

      {(view === 'findings' || view === 'none') && (
        <CodePanel
          code={check.code}
          title={isDiff ? 'Checked diff' : 'Checked snippet'}
          marks={marks}
          isDiff={isDiff}
        />
      )}

      {view === 'none' && (
        <EmptyState title="No confident finding." icon={<ShieldCheck size={28} aria-hidden="true" />}>
          <p>Checked against {ruleCount} project rules. Other issues are not covered.</p>
          <p className="muted">ContextGuard reports a finding only when it can cite a rule and an example from this repository.</p>
        </EmptyState>
      )}

      {view === 'findings' && (
        <section className="findings" aria-label="Findings">
          {findings.map((finding) => (
            <FindingCard
              key={finding.id}
              finding={finding}
              rule={enabledRules.find((rule) => rule.id === finding.ruleId)}
              location={location(finding)}
              decision={decisions[check.id]?.[finding.id]}
              onDecide={(decision) => decide(check.id, finding.id, decision)}
              onOpenEvidence={(item) =>
                notify(`Opening repository files arrives in a later phase (${item.path}:${item.line}).`)
              }
            />
          ))}
          <p className="scope-note">
            Only the {ruleCount} rules listed on <Link to="/rules">Rules</Link> are checked. Other issues are not covered.
          </p>
        </section>
      )}

      <DemoControls>
        <span className="demo-controls__name" id="preview-state-label">Preview state</span>
        <div className="segmented" role="group" aria-labelledby="preview-state-label">
          {VIEWS.map((option) => (
            <button
              key={option.id}
              type="button"
              aria-pressed={resultsView === option.id}
              className={`segmented__option ${resultsView === option.id ? 'segmented__option--active' : ''}`}
              onClick={() => showResultsView(option.id)}
            >
              {option.label}
            </button>
          ))}
        </div>
      </DemoControls>
    </div>
  );
}
