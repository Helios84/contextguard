// Three small counters for the New check card, and a short line on where code goes.
import { ClipboardCheck, ListChecks, ScrollText } from 'lucide-react';

function Stat({ icon: Icon, value, label }) {
  return (
    <div className="stats__item">
      <Icon size={14} aria-hidden="true" className="stats__icon" />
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
