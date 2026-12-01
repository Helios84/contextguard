// The fixed steps of one check (backend/checking/pipeline.py), in the order
// they run. While a check runs, the backend answers only once at the end, so
// the page cannot know which step is running: CheckProgress lists the steps
// without marking any of them as current, with a running timer. After the
// answer, CheckTimeline gives every step a tick and its real time (timings_ms).
import { Check } from 'lucide-react';
import { useEffect, useState } from 'react';
import CodePanel from './CodePanel.jsx';
import { formatCount, formatMs, pluralize } from '../utils/format.js';

function checkSteps(project) {
  return [
    { key: 'input', label: 'Check input' },
    { key: 'retrieval', label: `Find similar ${project} code` },
    { key: 'filter', label: 'Filter evidence' },
    { key: 'references', label: 'Add reference examples' },
    { key: 'prompt', label: 'Build prompt' },
    { key: 'model', label: 'Ask Claude (1 call)' },
    { key: 'validation', label: 'Validate evidence' },
  ];
}

function stepDetail(key, result) {
  const references = result.evidence.filter((block) => block.source === 'reference').length;
  const filtered = result.evidence_filtered;
  switch (key) {
    case 'input':
      return 'size, encoding, pinned commit';
    case 'retrieval':
      if (!result.retrieval) return 'retrieval off';
      return result.retrieval_candidates == null ? 'candidates not recorded' : `${result.retrieval_candidates} candidates from the index`;
    case 'filter':
      if (!result.retrieval) return 'retrieval off';
      return filtered == null ? 'not recorded' : `${filtered.length} left out`;
    case 'references':
      return `${pluralize(references, 'block')} from rules.json`;
    case 'prompt':
      return `${pluralize(result.evidence.length, 'code block')} for Claude`;
    case 'model':
      return `${formatCount(result.usage?.input_tokens)} in / ${formatCount(result.usage?.output_tokens)} out tokens`;
    case 'validation':
      return `${result.findings.length} kept, ${result.dropped.length} dropped`;
    default:
      return '';
  }
}

function useElapsed(since) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(timer);
  }, []);
  return Math.max(0, now - new Date(since).getTime());
}

export function CheckProgress({ check, ruleCount, project }) {
  const elapsed = useElapsed(check.ranAt);
  const lines = check.code.split('\n').length;
  const what = check.inputType === 'diff' ? 'diff' : 'snippet';
  return (
    <section className="progress" aria-label="Check in progress">
      <div className="progress__head">
        <span className="spinner spinner--small" aria-hidden="true" />
        <p className="results-summary" aria-live="polite">
          Checking against {ruleCount} project rules…
        </p>
        <span className="progress__timer" title="Time since Run check">
          {(elapsed / 1000).toFixed(1)} s
        </span>
      </div>
      <ol className="steps">
        {checkSteps(project).map((step, index) => (
          <li key={step.key} className="step step--waiting">
            <span className="step__number" aria-hidden="true">{index + 1}</span>
            <span className="step__label">{step.label}</span>
          </li>
        ))}
      </ol>
      <p className="progress__note">
        The backend runs these steps in this order, in one request, so this page cannot see which one is running.
        Every step gets its real time when the answer arrives.
      </p>
      {check.inputType === 'pr' ? (
        <p className="progress__note">
          The backend fetches the diff of pull request #{check.pr?.number} from GitHub (read-only), keeps the
          in-scope Python files, then runs these steps.
        </p>
      ) : (
        <details className="fold">
          <summary>
            Submitted {what} ({pluralize(lines, 'line')})
          </summary>
          <CodePanel code={check.code} title={check.inputType === 'diff' ? 'Submitted diff' : 'Submitted snippet'} />
        </details>
      )}
    </section>
  );
}

export function CheckTimeline({ result, project }) {
  const times = result.timings_ms ?? null;
  return (
    <section className="timeline" aria-label="How this check ran">
      <h2 className="section-label">How this check ran</h2>
      <ol className="steps steps--done">
        {checkSteps(project).map((step) => (
          <li key={step.key} className={`step step--done${step.key === 'model' ? ' step--model' : ''}`}>
            <span className="step__tick" aria-hidden="true">
              <Check size={13} />
            </span>
            <span className="step__label">{step.label}</span>
            <span className="step__time">{times ? formatMs(times[step.key]) : '—'}</span>
            <span className="step__detail">{stepDetail(step.key, result)}</span>
          </li>
        ))}
      </ol>
      {!times && <p className="muted timeline__note">Step times were not recorded for this check (it ran before they were added).</p>}
    </section>
  );
}
