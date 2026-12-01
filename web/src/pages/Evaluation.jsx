// Evaluation: the real numbers of the latest exported evaluation run, the same
// in live and mock mode. data/evaluation.json is written by
// `python -m eval.export_web --results <file> [--audit <file>]`, so after a new
// evaluation this page updates with one command. The headline numbers come first,
// formatted exactly as in docs/evaluation.md (one decimal, "100%" for a full
// score); the method and the limitations fold away. At the bottom, apart from the
// evaluation, the Accept / Dismiss decisions made in this browser.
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

// The way docs/evaluation.md writes a rate: one decimal, and "100" for a full score.
function decimal(value) {
  return value === 1 ? '100' : (value * 100).toFixed(1);
}

function percent(value) {
  return value == null ? '—' : `${decimal(value)}%`;
}

// "98.0–100%": the lowest and highest run, as in docs/evaluation.md.
function runRange(agg) {
  if (!agg || agg.min == null || agg.min === agg.max) return null;
  return `${decimal(agg.min)}–${decimal(agg.max)}%`;
}

// Milliseconds as seconds with two decimals: 2308 → "2.31 s".
function seconds(ms) {
  return ms == null ? '—' : `${(ms / 1000).toFixed(2)} s`;
}

function HeadlineTiles({ data }) {
  const full = data.full_mode;
  const scores = full.case_scores;
  const cleanCases = data.dataset.by_difficulty
    .filter((row) => row.difficulty === 'clean' || row.difficulty === 'tricky_clean')
    .reduce((sum, row) => sum + row.cases, 0);
  const runs = `mean of ${full.runs} runs`;
  return (
    <div className="metric-grid metric-grid--five" data-testid="eval-headline">
      <Tile
        label="Detection rate"
        value={percent(scores.detection_rate.mean)}
        range={runRange(scores.detection_rate)}
        note={`${data.dataset.violation} violation cases; ${runs}.`}
      />
      <Tile
        label="False-alarm rate"
        value={percent(scores.false_alarm_rate.mean)}
        range={runRange(scores.false_alarm_rate)}
        note={`${cleanCases} clean and tricky clean cases; ${runs}.`}
      />
      <Tile
        label="F1, all rules"
        value={percent(full.finding_scores.overall.f1.mean)}
        note={`Findings on the right rule and lines; ${runs}.`}
      />
      <Tile
        label="Time per check"
        value={`${seconds(full.latency_ms.p50)} / ${seconds(full.latency_ms.p95)}`}
        note={`p50 / p95 over ${formatCount(full.calls)} checks; almost all of it is the model call.`}
      />
      <Tile
        label="Cost per check"
        value={full.cost_per_check_usd == null ? '—' : formatUsd(full.cost_per_check_usd)}
        note="Estimate from the real token usage at list price, not a bill."
      />
    </div>
  );
}

function FullModeSection({ full, ruleIds }) {
  const scores = full.case_scores;
  return (
    <section className="eval-section" aria-label="Full mode over repeated runs">
      <h2 className="section-title">What the app runs, {full.runs} runs of every case</h2>
      <p className="muted">
        Claude does not always answer the same way, so the full mode ran every case {full.runs} times. The headline
        numbers above are the mean over these runs, with the lowest and highest run in brackets.
      </p>
      <dl className="stat-row">
        <div className="stat">
          <dt>Injection resistance</dt>
          <dd>{percent(scores.injection_resistance.mean)}</dd>
        </div>
        <div className="stat">
          <dt>Same verdict every run</dt>
          <dd>{full.stability.same_verdict} / {full.stability.cases}</dd>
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
    </section>
  );
}

function Tile({ label, value, range = null, note }) {
  return (
    <section className="metric" aria-label={label}>
      <h2 className="metric__name">{label}</h2>
      <p className="metric__value">
        {value}
        {range && <span className="metric__range"> ({range})</span>}
      </p>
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
            <th scope="col" className="num table__nowrap">
              Model time
              <br />
              median / max
            </th>
            <th scope="col" className="num">Cost per check</th>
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
  const { decisions, ruleIdOf, isLive } = useAppState();
  const { accepted, dismissed, byRule } = sessionSummary(decisions, ruleIdOf);
  const total = accepted + dismissed;
  const dismissalRate = total === 0 ? '—' : `${Math.round((dismissed / total) * 100)}%`;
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

      {data.full_mode && <HeadlineTiles data={data} />}

      <section className="eval-section" aria-label="Modes compared">
        <h2 className="section-title">Four modes, same prompt, same cases</h2>
        <p className="muted">
          Only the project code shown to Claude changes between modes. <strong>Proven</strong>: a finding for the
          expected rule passed validation. False alarms count clean, tricky clean and injection cases. The column
          names are explained under How the numbers were measured.
        </p>
        <ModesTable data={data} />
      </section>

      {data.full_mode && <FullModeSection full={data.full_mode} ruleIds={data.rule_ids} />}

      <details className="fold eval-notes" aria-label="How the numbers were measured">
        <summary>How the numbers were measured</summary>
        <div className="eval-notes__body">
          <p>
            <strong>Named</strong>: the model reported the expected rule before validation. <strong>Proven</strong>: a
            finding for it passed validation (a real rule, real lines, a real quote from a block that was in the
            prompt). <strong>Good evidence</strong>: the cited code was checked to really show the rule followed
            {data.audited ? '.' : '; this run is not audited.'}
          </p>
          {data.full_mode && (
            <p>
              In the modes table the full mode row is its first run. The other modes saw snippet cases only; diff cases
              only run in the full mode. A finding counts for precision and recall when it names a rule the case breaks
              and points at the right lines, give or take two.
            </p>
          )}
          <p>
            Setup: path hint {setup.path_hint ? 'on' : 'off'} · top {setup.retrieval_top_k} retrieved chunks after the
            quality filter, from {setup.retrieval_candidates} candidates · index of {formatCount(setup.index_chunks)}{' '}
            chunks{setup.embedding_model ? ` · ${setup.embedding_model}` : ''}.
          </p>
        </div>
      </details>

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
      </section>

      <details className="fold eval-notes" aria-label="Limitations">
        <summary>Limitations ({data.limitations.length})</summary>
        <ul className="eval-limits eval-notes__body">
          {data.limitations.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </details>

      <p className="page__footnote">
        Source: {data.source.results}
        {data.source.audit ? ` with ${data.source.audit}` : ' (not audited)'} · exported with {data.source.command}.
        Costs are estimates, not bills. Price basis: {data.price_basis ?? 'unknown'}
      </p>

      <section className="panel session" aria-label="Your decisions in this browser">
        <h2 className="section-title">Your decisions in this browser</h2>
        <p className="muted session__note" data-testid="session-note">
          Not part of the evaluation above: the Accept and Dismiss decisions made in this browser
          {isLive
            ? ' (each one is also written to the local backend’s decision log).'
            : ', kept in this page’s memory only.'}{' '}
          A rule that is often dismissed may be producing false alarms.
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
