// Quality metrics (filled later by the metrics harness) and a live summary
// of the Accept / Dismiss decisions made in this session.
import { EVALUATION_DATASETS, EVALUATION_METRICS } from '../data/mockData.js';
import { useAppState } from '../state/AppState.jsx';

function sessionSummary(decisions, ruleIdOf) {
  const made = Object.entries(decisions).flatMap(([checkId, perCheck]) =>
    Object.entries(perCheck).map(([findingId, decision]) => [checkId, findingId, decision]),
  );
  const byRule = {};
  let accepted = 0;
  let dismissed = 0;
  for (const [checkId, findingId, decision] of made) {
    if (!decision) continue;
    const ruleId = ruleIdOf(checkId, findingId) ?? '?';
    byRule[ruleId] ??= { accepted: 0, dismissed: 0 };
    byRule[ruleId][decision] += 1;
    if (decision === 'accepted') accepted += 1;
    else dismissed += 1;
  }
  return { accepted, dismissed, byRule };
}

export default function Evaluation() {
  const { decisions, ruleIdOf } = useAppState();
  const { accepted, dismissed, byRule } = sessionSummary(decisions, ruleIdOf);
  const total = accepted + dismissed;
  const dismissalRate = total === 0 ? '—' : `${Math.round((dismissed / total) * 100)}%`;

  return (
    <div className="page">
      <header className="page__header">
        <h1>Evaluation</h1>
        <p className="page__subtitle">How well ContextGuard finds rule violations, measured on fixed datasets.</p>
      </header>

      <div className="metric-grid">
        {EVALUATION_METRICS.map((metric) => (
          <section key={metric.id} className="metric" aria-label={metric.name}>
            <h2 className="metric__name">{metric.name}</h2>
            <p className="metric__value">{metric.value ?? '—'}</p>
            <p className="metric__description">{metric.description}</p>
          </section>
        ))}
      </div>
      <p className="page__footnote">
        Sample data, not connected to the evaluation results yet. Datasets: {EVALUATION_DATASETS}.
      </p>

      <section className="panel session" aria-label="This session">
        <h2 className="section-title">This session</h2>
        <p className="muted">
          Computed from the Accept and Dismiss decisions made so far. A rule that is often dismissed may be producing false alarms.
        </p>
        <dl className="stat-row">
          <div className="stat"><dt>Accepted</dt><dd data-testid="session-accepted">{accepted}</dd></div>
          <div className="stat"><dt>Dismissed</dt><dd data-testid="session-dismissed">{dismissed}</dd></div>
          <div className="stat"><dt>Dismissal rate</dt><dd>{dismissalRate}</dd></div>
        </dl>
        {total === 0 ? (
          <p className="muted">No decisions yet. Accept or dismiss a finding on Results to see it here.</p>
        ) : (
          <ul className="rule-breakdown">
            {Object.entries(byRule).map(([ruleId, counts]) => (
              <li key={ruleId}>
                <span className="rule__id">{ruleId}</span> {counts.accepted} accepted · {counts.dismissed} dismissed
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
