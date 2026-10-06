// The project rules ContextGuard checks, each with an on/off switch.
import { RULES_SOURCE } from '../data/mockData.js';
import { useAppState } from '../state/AppState.jsx';

export default function Rules() {
  const { rules, enabledRules, toggleRule } = useAppState();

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
