// One finding: where it is, which rule it breaks, the evidence from the
// repository, a suggested check, and Accept / Dismiss buttons.
import Badge from './Badge.jsx';

const KIND_LABELS = { violation: 'Violation', verify: 'Verify' };
const DECISION_LABELS = { accepted: 'Accepted', dismissed: 'Dismissed' };

export default function FindingCard({ finding, rule, location, decision, onDecide, onOpenEvidence }) {
  const className = ['finding', `finding--${finding.kind}`, decision && `finding--${decision}`]
    .filter(Boolean)
    .join(' ');

  return (
    <article className={className} aria-label={`Finding at ${location}`}>
      <header className="finding__head">
        <span className="finding__location">{location}</span>
        <Badge tone={finding.kind}>{KIND_LABELS[finding.kind]}</Badge>
        <span className="finding__rule">
          <span className="finding__rule-id">{rule.id}</span> {rule.statement}
        </span>
      </header>

      <p className="finding__explanation">{finding.explanation}</p>

      <section className="finding__section">
        <h3 className="finding__label">Evidence from this repository</h3>
        <ul className="evidence-list">
          {finding.evidence.map((item) => (
            <li key={`${item.path}:${item.line}`} className="evidence">
              <button type="button" className="evidence__path" onClick={() => onOpenEvidence(item)}>
                {item.path}:{item.line}
              </button>
              <code className="evidence__excerpt">{item.excerpt}</code>
            </li>
          ))}
        </ul>
      </section>

      <section className="finding__section">
        <h3 className="finding__label">Suggested check</h3>
        <p className="finding__suggestion">{finding.suggestedCheck}</p>
      </section>

      <footer className="finding__actions">
        {decision ? (
          <>
            <Badge tone={decision === 'accepted' ? 'success' : 'neutral'}>
              {DECISION_LABELS[decision]}
            </Badge>
            <span className="finding__logged">Logged for evaluation</span>
            <button type="button" className="button button--text" onClick={() => onDecide(null)}>
              Undo
            </button>
          </>
        ) : (
          <>
            <button type="button" className="button button--secondary" onClick={() => onDecide('accepted')}>
              Accept
            </button>
            <button type="button" className="button button--secondary" onClick={() => onDecide('dismissed')}>
              Dismiss
            </button>
          </>
        )}
      </footer>
    </article>
  );
}
