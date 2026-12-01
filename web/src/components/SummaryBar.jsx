// The top of a finished live check: the verdict first, then what was checked
// and what it took. Total time is the whole check on the backend; model time
// is the one model call inside it, never labelled as the total. The cost is an
// estimate from token usage and a list price, marked "est.".
import { Link2, RotateCcw, ShieldAlert, ShieldCheck, SquarePen } from 'lucide-react';
import { estimateCost, formatUsd } from '../utils/cost.js';
import { formatCount, formatMs } from '../utils/format.js';

function verdictOf(findings) {
  if (!findings.length) return 'No confident finding';
  const rules = [...new Set(findings.map((finding) => finding.rule_id))];
  return `${findings.length} violation${findings.length === 1 ? '' : 's'} · ${rules.join(', ')}`;
}

function Stat({ label, value, title }) {
  return (
    <div className="summary__stat" title={title}>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

export default function SummaryBar({ result, onNewCheck, onRerun, onCopyLink }) {
  const findings = result.findings;
  const clean = findings.length === 0;
  const cost = estimateCost(result.usage, result.model);
  const total = result.timings_ms?.total;
  const model = result.timings_ms?.model ?? result.latency_ms;
  const checked = result.rule_ids?.length ?? result.rules_checked;
  const Icon = clean ? ShieldCheck : ShieldAlert;

  return (
    <section className={`summary ${clean ? 'summary--clean' : 'summary--violation'}`} aria-label="Check summary">
      <div className="summary__main">
        <Icon size={26} aria-hidden="true" className="summary__icon" />
        <div className="summary__text">
          <p className="summary__verdict" aria-live="polite">
            {verdictOf(findings)}
          </p>
          <p className="summary__scope">
            {result.rules_checked} of {checked} rules checked · other issues are not covered
          </p>
        </div>
        <div className="summary__actions">
          <button type="button" className="button button--secondary" onClick={onNewCheck}>
            <SquarePen size={15} aria-hidden="true" /> New check
          </button>
          <button type="button" className="button button--secondary" onClick={onRerun} disabled={!onRerun}>
            <RotateCcw size={15} aria-hidden="true" /> Re-run
          </button>
          <button type="button" className="button button--secondary" onClick={onCopyLink}>
            <Link2 size={15} aria-hidden="true" /> Copy link
          </button>
        </div>
      </div>
      <dl className="summary__stats">
        <Stat label="Total time" value={formatMs(total)} title="The whole check on the backend, from input check to validated result" />
        <Stat label="Model time" value={formatMs(model)} title="The one call to Claude, inside the total" />
        <Stat
          label="Tokens in / out"
          value={`${formatCount(result.usage?.input_tokens)} / ${formatCount(result.usage?.output_tokens)}`}
        />
        <Stat
          label="Cost"
          value={cost ? `≈ ${formatUsd(cost.usd)} est.` : '—'}
          title={cost ? `Estimate from token usage: ${cost.basis}. Not a bill.` : 'No list price known for this model'}
        />
        <Stat
          label="Dropped by validation"
          value={result.dropped.length}
          title="Findings the model reported that did not pass validation (see What Claude saw)"
        />
      </dl>
    </section>
  );
}
