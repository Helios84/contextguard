// One finding from a real check: the rule as the title, why the code breaks
// it, then the checked lines next to the project code cited as the correct
// pattern (two columns from 1100 px, one on narrow screens). Accept and
// Dismiss are saved in the backend's decision log; Dismiss needs a reason
// (preset chips or Other), and both can be undone (the undo is logged too).
// For a diff, `hunk` is the part of the diff the finding is in; `wholeHunk`
// shows all of it instead of a few lines around the finding.
import { useState } from 'react';
import CodePanel from './CodePanel.jsx';
import { ExternalLink } from 'lucide-react';
import RepoPath from './RepoPath.jsx';
import { lineRange, pathLines } from '../utils/format.js';
import { githubUrl } from '../utils/links.js';

const CONTEXT_LINES = 2;
const SOURCE_LABELS = { reference: 'Reference example (rules.json)', retrieved: 'Retrieved by search' };
const DECISION_LABELS = { accepted: 'Accepted', dismissed: 'Dismissed' };
const PRESET_REASONS = ['Known exception', 'Legacy code', 'Wrong rule'];

export const STALE_MESSAGE = 'This check is from an earlier backend session — re-run it to accept or dismiss.';

// Marks every line from start to end; only the first line carries the label.
function rangeMarks(start, end, kind, label) {
  const marks = {};
  for (let line = start; line <= end; line += 1) {
    marks[line] = { kind, ruleIds: line === start && label ? [label] : [] };
  }
  return marks;
}

// A few lines around [start, end], cut from `lines` whose first line is `firstLine`.
function excerpt(lines, firstLine, start, end, context = CONTEXT_LINES) {
  const from = Math.max(firstLine, start - context);
  const to = Math.min(firstLine + lines.length - 1, end + context);
  return { code: lines.slice(from - firstLine, to - firstLine + 1).join('\n'), firstLine: from };
}

// The demo data never holds project code (see api/demoBackend.js): the card then
// links to the cited lines on GitHub at the pinned commit instead.
export const NO_CODE_NOTE = 'The demo does not store project code.';

function EvidenceCard({ item, repoUrl, commit }) {
  const { block } = item;
  const meta = (
    <div className="evidence__head">
      <RepoPath repoUrl={repoUrl} commit={commit} path={block.path} start={item.start_line} end={item.end_line} />
      <span className="evidence__meta">
        {SOURCE_LABELS[item.source] ?? item.source} · cited {lineRange(item.start_line, item.end_line).toLowerCase()}
      </span>
    </div>
  );
  if (!Array.isArray(block.lines)) {
    const href = githubUrl(repoUrl, commit, block.path, item.start_line, item.end_line);
    return (
      <li className="evidence evidence--live">
        {meta}
        <div className="evidence__no-code">
          <span className="muted">{NO_CODE_NOTE}</span>
          {href && (
            <a className="button button--secondary button--small" href={href} target="_blank" rel="noopener noreferrer">
              Open the cited lines on GitHub <ExternalLink size={13} aria-hidden="true" />
            </a>
          )}
        </div>
      </li>
    );
  }
  const view = excerpt(block.lines, block.start_line, item.start_line, item.end_line);
  const last = view.firstLine + view.code.split('\n').length - 1;
  return (
    <li className="evidence evidence--live">
      {meta}
      <CodePanel
        code={view.code}
        firstLine={view.firstLine}
        title={`${block.path} · ${lineRange(view.firstLine, last).toLowerCase()}`}
        marks={rangeMarks(item.start_line, item.end_line, 'cited')}
      />
    </li>
  );
}

// Accept / Dismiss, the saved decision with Undo, or why a decision cannot be saved.
function FindingActions({ decision, stale, demo, onDecide, onRerun }) {
  const [mode, setMode] = useState('idle'); // 'idle' | 'choosing' | 'other'
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [expired, setExpired] = useState(false);

  async function save(choice, why) {
    setSaving(true);
    setError(null);
    try {
      await onDecide(choice, why);
      setMode('idle');
      setReason('');
    } catch (failure) {
      // The backend no longer knows this check (it restarted): say so, no error.
      if (failure?.status === 404) setExpired(true);
      else setError(`Could not save the decision: ${failure.message}`);
    } finally {
      setSaving(false);
    }
  }

  if (stale || expired) {
    return (
      <footer className="finding__actions finding__actions--stale">
        <p className="finding__stale">{STALE_MESSAGE}</p>
        {onRerun && (
          <button type="button" className="button button--secondary" onClick={onRerun}>
            Re-run
          </button>
        )}
      </footer>
    );
  }

  let body;
  if (decision) {
    const label = DECISION_LABELS[decision.decision];
    body = (
      <>
        <p className={`finding__decision finding__decision--${decision.decision}`}>
          {decision.reason ? `${label}: ${decision.reason}` : label}
        </p>
        <span className="finding__logged">{demo ? 'Kept in this browser (demo)' : 'Saved to the decision log'}</span>
        <button type="button" className="button button--text" onClick={() => save(null)} disabled={saving}>
          Undo
        </button>
      </>
    );
  } else if (mode === 'choosing') {
    body = (
      <div className="dismiss-chips" role="group" aria-label="Why dismiss this finding?">
        <span className="field__label">Why dismiss this finding?</span>
        {PRESET_REASONS.map((preset) => (
          <button key={preset} type="button" className="chip" onClick={() => save('dismissed', preset)} disabled={saving}>
            {preset}
          </button>
        ))}
        <button type="button" className="chip" onClick={() => setMode('other')} disabled={saving}>
          Other
        </button>
        <button type="button" className="button button--text" onClick={() => setMode('idle')} disabled={saving}>
          Cancel
        </button>
      </div>
    );
  } else if (mode === 'other') {
    body = (
      <form
        className="dismiss-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (reason.trim()) save('dismissed', reason.trim());
        }}
      >
        <label className="field dismiss-form__field">
          <span className="field__label">Why dismiss this finding?</span>
          <input
            className="input"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            maxLength={500}
            placeholder="Your reason"
            autoFocus
          />
        </label>
        <button type="submit" className="button button--secondary" disabled={saving || !reason.trim()}>
          Confirm dismiss
        </button>
        <button type="button" className="button button--text" onClick={() => setMode('choosing')} disabled={saving}>
          Back
        </button>
      </form>
    );
  } else {
    body = (
      <>
        <button type="button" className="button button--secondary" onClick={() => save('accepted')} disabled={saving}>
          Accept
        </button>
        <button type="button" className="button button--secondary" onClick={() => setMode('choosing')} disabled={saving}>
          Dismiss
        </button>
      </>
    );
  }

  return (
    <>
      <footer className="finding__actions">{body}</footer>
      {error && (
        <p className="finding__error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}

export default function LiveFindingCard({
  finding,
  snippetLines,
  hunk = null,
  wholeHunk = false,
  project,
  repoUrl,
  commit,
  decision,
  stale = false,
  demo = false,
  onDecide,
  onRerun,
}) {
  const start = finding.snippet_start_line;
  const end = finding.snippet_end_line;
  const lines = lineRange(start, end);
  const location = hunk ? `${finding.path} · ${lines}` : lines;
  const hunkLines = hunk?.lines.map((line) => line.text);
  const view = hunk
    ? wholeHunk
      ? { code: hunkLines.join('\n'), firstLine: hunk.start_line }
      : excerpt(hunkLines, hunk.start_line, start, end)
    : excerpt(snippetLines, 1, start, end);
  const added = hunk ? new Set(hunk.lines.filter((line) => line.added).map((line) => line.number)) : null;
  const lastShown = view.firstLine + view.code.split('\n').length - 1;
  const yourTitle = hunk
    ? wholeHunk
      ? `${finding.path} · lines ${hunk.start_line}–${hunk.end_line} of the new file`
      : `${finding.path} · ${lines.toLowerCase()} (new file)`
    : `Checked snippet · ${lines.toLowerCase()}`;
  const [first] = finding.evidence;
  const howLabel =
    finding.evidence.length === 1
      ? `How ${project} does it · ${pathLines(first.path, first.start_line, first.end_line)}`
      : `How ${project} does it · ${finding.evidence.length} examples`;

  const className = ['finding', 'finding--violation', decision && `finding--${decision.decision}`]
    .filter(Boolean)
    .join(' ');

  return (
    <article className={className} aria-label={`Finding at ${location}`}>
      <header className="finding__head">
        <h3 className="finding__title">
          <span className="finding__rule-id">{finding.rule_id}</span>
          <span className="finding__sep" aria-hidden="true">
            ·
          </span>
          <span className="finding__rule-name">{finding.rule_name}</span>
        </h3>
        <span className="finding__meta">
          {location} · Confidence: {finding.confidence}
        </span>
      </header>

      <p className="finding__why">
        <strong>Why:</strong> {finding.explanation}
      </p>

      <div className="finding__compare">
        <section className="finding__side" aria-label={hunk ? 'Your diff' : 'Your code'}>
          <h4 className="finding__side-title">
            {hunk ? `Your diff · ${finding.path} · ${lines.toLowerCase()}` : `Your code · ${lines.toLowerCase()}`}
          </h4>
          <CodePanel
            code={view.code}
            firstLine={view.firstLine}
            title={yourTitle}
            marks={rangeMarks(start, Math.min(end, lastShown), 'violation', finding.rule_id)}
            addedLines={added}
          />
        </section>
        <section className="finding__side finding__side--project" aria-label={`How ${project} does it`}>
          <h4 className="finding__side-title">{howLabel}</h4>
          <ul className="evidence-list">
            {finding.evidence.map((item) => (
              <EvidenceCard key={`${item.evidence_id}:${item.start_line}`} item={item} repoUrl={repoUrl} commit={commit} />
            ))}
          </ul>
        </section>
      </div>

      <FindingActions decision={decision} stale={stale} demo={demo} onDecide={onDecide} onRerun={onRerun} />
    </article>
  );
}
