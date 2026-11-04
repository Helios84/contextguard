// Three counters under the hero, and a short line on where snippets go.
import { ClipboardCheck, ListChecks, ScrollText } from 'lucide-react';

function Stat({ icon: Icon, value, label }) {
  return (
    <div className="stats__item">
      <span className="stats__icon">
        <Icon size={17} aria-hidden="true" />
      </span>
      <strong>{value ?? '—'}</strong>
      <span className="stats__label">{label}</span>
    </div>
  );
}

export default function StatsRow({ ruleCount, checks, decisions, note }) {
  return (
    <section className="stats" aria-label="Overview">
      <Stat icon={ScrollText} value={ruleCount} label={ruleCount === 1 ? 'project rule' : 'project rules'} />
      <Stat icon={ListChecks} value={checks} label={checks === 1 ? 'check' : 'checks'} />
      <Stat icon={ClipboardCheck} value={decisions} label={decisions === 1 ? 'decision' : 'decisions'} />
      <p className="stats__note">{note}</p>
    </section>
  );
}
