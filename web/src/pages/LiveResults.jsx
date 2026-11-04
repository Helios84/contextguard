// Results of a real check from the backend. States: running, error,
// findings, and "No confident finding" when no finding survived validation.
import { ShieldCheck, TriangleAlert } from 'lucide-react';
import { Link, useNavigate } from 'react-router';
import CodePanel from '../components/CodePanel.jsx';
import EmptyState from '../components/EmptyState.jsx';
import LiveFindingCard from '../components/LiveFindingCard.jsx';
import { useAppState } from '../state/AppState.jsx';
import { formatTime, pluralize } from '../utils/format.js';

function snippetMarks(findings) {
  const marks = {};
  for (const finding of findings) {
    for (let line = finding.snippet_start_line; line <= finding.snippet_end_line; line += 1) {
      const existing = marks[line];
      const label = line === finding.snippet_start_line ? [finding.rule_id] : [];
      marks[line] = { kind: 'violation', ruleIds: [...(existing?.ruleIds ?? []), ...label] };
    }
  }
  return marks;
}

function RunDetails({ result }) {
  const retrieved = result.evidence.filter((block) => block.source === 'retrieved').length;
  const retrieval = result.retrieval ? `on (${pluralize(retrieved, 'similar chunk')})` : 'off';
  return (
    <footer className="run-details" aria-label="Check details">
      <span>Model: {result.model}</span>
      <span>Commit: {result.pinned_commit.slice(0, 7)}</span>
      <span>Retrieval: {retrieval}</span>
      <span>Latency: {(result.latency_ms / 1000).toFixed(1)} s</span>
      <span>Dropped by validation: {result.dropped.length}</span>
    </footer>
  );
}

export default function LiveResults({ check }) {
  const navigate = useNavigate();
  const { backend, decisions, decideLive } = useAppState();
  const { result } = check;
  const ruleCount = result?.rules_checked ?? backend.health?.rules_checked ?? 0;
  const repoLabel = result?.repo_label ?? backend.health?.repo_label ?? check.repo;
  const snippetLines = check.code.split('\n');
  const findings = result?.findings ?? [];

  let summary;
  if (check.status === 'running') summary = `Checking against ${ruleCount} project rules…`;
  else if (check.status === 'error') summary = 'Check did not run · no rules were checked';
  else {
    summary = `Checked against ${ruleCount} project rules · ${pluralize(findings.length, 'finding')} · ${(result.latency_ms / 1000).toFixed(1)} s`;
  }

  return (
    <div className="page">
      <header className="page__header">
        <h1>Results</h1>
        <p className="results-summary" aria-live="polite">{summary}</p>
        <p className="page__meta">
          Snippet · {repoLabel} · {formatTime(check.ranAt)}
        </p>
      </header>

      {check.status === 'running' && (
        <EmptyState title="Checking" icon={<span className="spinner" aria-hidden="true" />}>
          <p>Retrieving similar code from {repoLabel}, then checking the rules with the model…</p>
        </EmptyState>
      )}

      {check.status === 'error' && (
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
          <p role="alert">{check.error}</p>
        </EmptyState>
      )}

      {check.status === 'done' && (
        <>
          <CodePanel code={check.code} title="Checked snippet" marks={snippetMarks(findings)} />

          {findings.length === 0 ? (
            <EmptyState title="No confident finding." icon={<ShieldCheck size={28} aria-hidden="true" />}>
              <p>Checked against {ruleCount} project rules. Other issues are not covered.</p>
              <p className="muted">
                ContextGuard reports a finding only when it can cite a rule and an example from this repository.
              </p>
            </EmptyState>
          ) : (
            <section className="findings" aria-label="Findings">
              {findings.map((finding, index) => (
                <LiveFindingCard
                  key={`${finding.rule_id}:${finding.snippet_start_line}:${index}`}
                  finding={finding}
                  snippetLines={snippetLines}
                  repoLabel={repoLabel}
                  decision={decisions[check.id]?.[String(index)]}
                  onDecide={(decision, reason) => decideLive(check, index, decision, reason)}
                />
              ))}
            </section>
          )}

          <p className="scope-note">
            Only the {ruleCount} rules listed on <Link to="/rules">Rules</Link> are checked. Other issues are not covered.
          </p>
          <RunDetails result={result} />
        </>
      )}
    </div>
  );
}
