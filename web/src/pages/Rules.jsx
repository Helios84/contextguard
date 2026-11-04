// The project rules ContextGuard checks. Mock mode: each rule has an on/off
// switch. Live mode: the real rules from the backend; every check uses all of them.
import { TriangleAlert } from 'lucide-react';
import { START_COMMAND } from '../api/backend.js';
import EmptyState from '../components/EmptyState.jsx';
import { RULES_SOURCE } from '../data/mockData.js';
import { useAppState } from '../state/AppState.jsx';

function LiveRules() {
  const { backend, connectBackend } = useAppState();
  const ruleSet = backend.rules;

  if (!ruleSet) {
    return (
      <div className="page">
        <header className="page__header">
          <h1>Rules</h1>
        </header>
        <EmptyState
          tone={backend.status === 'connecting' ? 'neutral' : 'warning'}
          icon={backend.status === 'connecting' ? <span className="spinner" aria-hidden="true" /> : <TriangleAlert size={28} aria-hidden="true" />}
          title={backend.status === 'connecting' ? 'Loading rules…' : 'Rules are not available'}
          action={
            backend.status === 'unreachable' && (
              <button type="button" className="button button--secondary" onClick={connectBackend}>
                Retry
              </button>
            )
          }
        >
          {backend.status === 'unreachable' && (
            <p>The rules come from the backend, which is not reachable. Start it with: {START_COMMAND}</p>
          )}
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="page">
      <header className="page__header">
        <h1>Rules</h1>
        <p className="page__subtitle">
          {ruleSet.rules.length} rules from {ruleSet.repo_label}. Every check uses all of them; everything else is not covered.
        </p>
      </header>

      <ul className="panel rule-list">
        {ruleSet.rules.map((rule) => (
          <li key={rule.id} className="rule rule--live">
            <span className="rule__id">{rule.id}</span>
            <div className="rule__body">
              <span className="rule__statement">{rule.title}</span>
              <p className="rule__description">{rule.description}</p>
              <p className="rule__source">Source: {rule.source}</p>
              <p className="rule__examples">
                Example{rule.examples.length > 1 ? 's' : ''}:{' '}
                {rule.examples.map((example, index) => (
                  <span key={`${example.file}:${example.line}`}>
                    {index > 0 && ', '}
                    <code>
                      {example.file}:{example.line}
                    </code>
                  </span>
                ))}
              </p>
              {rule.known_exceptions && <p className="rule__source">Known exceptions: {rule.known_exceptions}</p>}
            </div>
          </li>
        ))}
      </ul>

      <p className="page__footnote">
        Rules written by hand from the project’s own documentation · pinned commit {ruleSet.pinned_commit.slice(0, 7)}
      </p>
    </div>
  );
}

export default function Rules() {
  const { rules, enabledRules, toggleRule, isLive } = useAppState();

  if (isLive) return <LiveRules />;

  return (
    <div className="page">
      <header className="page__header">
        <h1>Rules</h1>
        <p className="page__subtitle">
          {enabledRules.length} of {rules.length} rules enabled. Only enabled rules are checked; everything else is not covered.
        </p>
      </header>

      <ul className="panel rule-list">
        {rules.map((rule) => (
          <li key={rule.id} className={`rule ${rule.enabled ? '' : 'rule--off'}`}>
            <span className="rule__id">{rule.id}</span>
            <span className="rule__statement">{rule.statement}</span>
            <button
              type="button"
              role="switch"
              aria-checked={rule.enabled}
              aria-label={`${rule.id} ${rule.statement}`}
              className="switch"
              onClick={() => toggleRule(rule.id)}
            >
              <span className="switch__thumb" />
            </button>
            <span className="rule__state" aria-hidden="true">{rule.enabled ? 'On' : 'Off'}</span>
          </li>
        ))}
      </ul>

      <p className="page__footnote">Source: {RULES_SOURCE}</p>
    </div>
  );
}
