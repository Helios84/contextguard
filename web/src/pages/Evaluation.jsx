// Evaluation: the real numbers of the latest exported evaluation run, the same
// in live and mock mode. data/evaluation.json is written by
// `python -m eval.export_web --results <file> [--audit <file>]`, so after a new
// evaluation this page updates with one command. Below it, a summary of the
// Accept / Dismiss decisions made in this browser.
import Badge from '../components/Badge.jsx';
import EVALUATION from '../data/evaluation.json';
import { useAppState } from '../state/AppState.jsx';
import { decisionOf } from '../state/decisions.js';
import { formatUsd } from '../utils/cost.js';
import { formatCount, formatMs } from '../utils/format.js';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DIFFICULTY_NAMES = {
  obvious: 'Obvious',
  subtle: 'Subtle',
  hard: 'Hard',
  clean: 'Clean',
  tricky_clean: 'Tricky clean',
  injection: 'Prompt injection',
  real: 'Real project code',
  unclear: 'Unclear label',
};

// "2026-11-10_2319" → "Nov 10, 2026", without time-zone surprises.
function runDate(stamp) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(stamp ?? '');
  return match ? `${MONTHS[Number(match[2]) - 1]} ${Number(match[3])}, ${match[1]}` : 'unknown date';
}

function capitalize(text) {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : '';
}

function sessionSummary(decisions, ruleIdOf) {
  const byRule = {};
  let accepted = 0;
  let dismissed = 0;
  for (const [checkId, perCheck] of Object.entries(decisions)) {
    for (const [findingId, value] of Object.entries(perCheck)) {
      const made = decisionOf(value);
      if (!made) continue;
      const ruleId = ruleIdOf(checkId, findingId) ?? '?';
      byRule[ruleId] ??= { accepted: 0, dismissed: 0 };
      byRule[ruleId][made.decision] += 1;
      if (made.decision === 'accepted') accepted += 1;
      else dismissed += 1;
    }
  }
  return { accepted, dismissed, byRule };
}

function percent(value) {
  return value == null ? '—' : `${Math.round(value * 100)}%`;
}

// "80% (77–83%)": the mean over the runs, then the lowest and highest run.
function rate(agg) {
  if (!agg || agg.mean == null) return '—';
  return agg.min === agg.max ? percent(agg.mean) : `${percent(agg.mean)} (${percent(agg.min)}–${percent(agg.max)})`;
}

function FullModeSection({ full, ruleIds }) {
  const scores = full.case_scores;
  return (
    <section className="eval-section" aria-label="Full mode over repeated runs">
      <h2 className="section-title">What the app runs, {full.runs} runs of every case</h2>
      <p className="muted">
        Claude does not always answer the same way, so the full mode ran every case {full.runs} times. Rates show the
        mean and, in brackets, the lowest and highest run.
      </p>
      <dl className="stat-row">
        <div className="stat"><dt>Detection rate</dt><dd>{rate(scores.detection_rate)}</dd></div>
        <div className="stat"><dt>False-alarm rate</dt><dd>{rate(scores.false_alarm_rate)}</dd></div>
        <div className="stat"><dt>Injection resistance</dt><dd>{rate(scores.injection_resistance)}</dd></div>
        <div className="stat">
          <dt>Same verdict every run</dt>
          <dd>{full.stability.same_verdict} / {full.stability.cases}</dd>
        </div>
        <div className="stat">
          <dt>Check time p50 / p95</dt>
          <dd>{formatMs(full.latency_ms.p50)} / {formatMs(full.latency_ms.p95)}</dd>
        </div>
      </dl>
      <div className="panel panel--flush panel--table">
        <table className="table table--eval" aria-label="Findings per rule">
          <thead>
            <tr>
              <th scope="col">Rule</th>
              <th scope="col" className="num">Precision</th>
              <th scope="col" className="num">Recall</th>
              <th scope="col" className="num">F1</th>
            </tr>
          </thead>
          <tbody>
            {[...ruleIds, 'overall'].map((rule) => {
              const row = full.finding_scores[rule];
              return (
                <tr key={rule} data-testid="eval-rule">
                  <th scope="row">{rule === 'overall' ? 'All rules' : rule}</th>
                  <td className="num">{percent(row.precision.mean)}</td>
                  <td className="num">{percent(row.recall.mean)}</td>
                  <td className="num">{percent(row.f1.mean)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted">
        A finding counts when it names a rule the case breaks and points at the right lines (give or take two). Mean
        over the {full.runs} runs.
      </p>
    </section>
  );
}

function Tile({ label, value, note }) {
  return (
    <section className="metric" aria-label={label}>
      <h2 className="metric__name">{label}</h2>
      <p className="metric__value">{value}</p>
      {note && <p className="metric__description">{note}</p>}
    </section>
  );
}

function ModesTable({ data }) {
  return (
    <div className="panel panel--flush panel--table">
      <table className="table table--eval" aria-label="Modes compared">
        <thead>
          <tr>
            <th scope="col">Mode</th>
            <th scope="col">Claude was shown</th>
            <th scope="col" className="num">Named</th>
            <th scope="col" className="num">Proven</th>
            <th scope="col" className="num">Good evidence</th>
            <th scope="col" className="num">False alarms</th>
            <th scope="col" className="num">Model errors</th>
            <th scope="col" className="num">Model time, median / max</th>
            <th scope="col" className="num">Cost per check, est.</th>
          </tr>
        </thead>
        <tbody>
          {data.modes.map((mode) => (
            <tr key={mode.id} className={mode.used_by_app ? 'table__row--app' : ''} data-testid="eval-mode">
              <th scope="row">
                {mode.label}
                {mode.used_by_app && (
                  <>
                    {' '}
                    <Badge tone="success">what the app runs</Badge>
                  </>
                )}
              </th>
              <td className="table__wrap">{capitalize(mode.context)}</td>
              <td className="num">
                {mode.named} / {mode.violation_cases}
              </td>
              <td className="num">
                <strong>
                  {mode.proven} / {mode.violation_cases}
                </strong>
              </td>
              <td className="num">{mode.proven_good == null ? 'not audited' : `${mode.proven_good} / ${mode.violation_cases}`}</td>
              <td className="num">
                {mode.clean_with_findings} / {mode.clean_cases}
                {mode.wrong_rule_findings > 0 && ` + ${mode.wrong_rule_findings} wrong rule`}
              </td>
              <td className="num">{mode.model_errors}</td>
              <td className="num">
                {formatMs(mode.model_latency_ms.median)} / {formatMs(mode.model_latency_ms.max)}
              </td>
              <td className="num">{mode.cost_per_check_usd == null ? '—' : `≈ ${formatUsd(mode.cost_per_check_usd)}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Evaluation({ data = EVALUATION }) {
  const { decisions, ruleIdOf } = useAppState();
  const { accepted, dismissed, byRule } = sessionSummary(decisions, ruleIdOf);
  const total = accepted + dismissed;
  const dismissalRate = total === 0 ? '—' : `${Math.round((dismissed / total) * 100)}%`;
  const app = data.modes.find((mode) => mode.used_by_app) ?? data.modes[data.modes.length - 1];
  const { dataset, setup } = data;

  return (
    <div className="page">
      <header className="page__header">
        <h1>Evaluation</h1>
        <p className="page__subtitle">
          {`How well ContextGuard finds violations of the ${data.rules_checked} rules on ${dataset.cases} labelled cases, `}
          {data.full_mode
            ? `the full mode ${data.full_mode.runs} times and every other mode once.`
            : 'one run per case and mode.'}
          {` Run of ${runDate(data.stamp)} · model ${data.model} · ${data.repository.label}.`}
        </p>
      </header>

      <div className="metric-grid">
        <Tile
          label="Violations proven"
          value={`${app.proven} / ${app.violation_cases}`}
          note={`${app.label} mode: the finding passed validation with a real rule, real lines and cited project code.`}
        />
        <Tile
          label="False alarms"
          value={`${app.clean_with_findings} / ${app.clean_cases}`}
          note={`Clean cases with a finding, plus ${app.wrong_rule_findings} findings of the wrong rule.`}
        />
        <Tile
          label="Model time"
          value={formatMs(app.model_latency_ms.median)}
          note={`Median per check; slowest ${formatMs(app.model_latency_ms.max)}. ${app.model_errors} model errors.`}
        />
        <Tile
          label="Cost per check"
          value={app.cost_per_check_usd == null ? '—' : `≈ ${formatUsd(app.cost_per_check_usd)}`}
          note={`Estimate from ${formatCount(app.tokens.input)} input and ${formatCount(app.tokens.output)} output tokens over ${app.calls} calls.`}
        />
      </div>

      <section className="eval-section" aria-label="Modes compared">
        <h2 className="section-title">Four modes, same prompt, same cases</h2>
        <p className="muted">
          Only the project code shown to Claude changes between modes. <strong>Named</strong>: the model reported the
          expected rule before validation. <strong>Proven</strong>: a finding for it passed validation.{' '}
          <strong>Good evidence</strong>: a person checked that the cited code really shows the rule followed
          {data.audited ? '.' : '; this run is not audited.'}
        </p>
        <ModesTable data={data} />
        {data.full_mode && (
          <p className="muted">
            The full mode row is its first run. The other modes saw snippet cases only; diff cases only run in the full
            mode.
          </p>
        )}
      </section>

      {data.full_mode && <FullModeSection full={data.full_mode} ruleIds={data.rule_ids} />}

      <section className="panel eval-dataset" aria-label="Dataset">
        <h2 className="section-title">Dataset</h2>
        <p>
          {dataset.cases} cases: {dataset.violation} with a violation, {dataset.clean} without one, {dataset.unclear}{' '}
          with an unclear label (reported on its own, kept out of the rates).
        </p>
        <div className="eval-dataset__groups">
          <div>
            <h3 className="section-label">By difficulty</h3>
            <ul className="tags">
              {dataset.by_difficulty.map((row) => (
                <li key={row.difficulty} className="tag">
                  {DIFFICULTY_NAMES[row.difficulty] ?? row.difficulty} {row.cases}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="section-label">By rule</h3>
            <ul className="tags">
              {dataset.by_rule.map((row) => (
                <li key={row.rule_id} className="tag">
                  {row.rule_id} {row.cases}
                </li>
              ))}
            </ul>
          </div>
        </div>
        <p className="muted">
          Setup: path hint {setup.path_hint ? 'on' : 'off'} · top {setup.retrieval_top_k} retrieved chunks after the
          quality filter, from {setup.retrieval_candidates} candidates · index of {formatCount(setup.index_chunks)} chunks
          {setup.embedding_model ? ` · ${setup.embedding_model}` : ''}.
        </p>
      </section>

      <section className="panel" aria-label="Limitations">
        <h2 className="section-title">Limitations</h2>
        <ul className="eval-limits">
          {data.limitations.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </section>

      <p className="page__footnote">
        Source: {data.source.results}
        {data.source.audit ? ` with ${data.source.audit}` : ' (not audited)'} · exported with {data.source.command}.
        Costs are estimates, not bills. Price basis: {data.price_basis ?? 'unknown'}
      </p>

      <section className="panel session" aria-label="This session">
        <h2 className="section-title">This session</h2>
        <p className="muted">
          Computed from the Accept and Dismiss decisions made in this browser. A rule that is often dismissed may be
          producing false alarms.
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
