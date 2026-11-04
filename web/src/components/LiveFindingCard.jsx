// One finding from a real check: the rule, the explanation, the snippet
// lines it is about, and the repository code cited as evidence. Accept and
// Dismiss are saved in the backend's decision log; Dismiss needs a reason.
// For a diff, `hunk` is the part of the diff the finding is in: its lines
// carry new-file line numbers, and the added ones are highlighted.
import { FileCode } from 'lucide-react';
import { useState } from 'react';
import Badge from './Badge.jsx';
import CodePanel from './CodePanel.jsx';

const CONTEXT_LINES = 2;
const SOURCE_LABELS = { reference: 'Reference example', retrieved: 'Similar code found by retrieval' };
const DECISION_LABELS = { accepted: 'Accepted', dismissed: 'Dismissed' };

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

function lineRange(start, end) {
  return start === end ? `Line ${start}` : `Lines ${start}–${end}`;
}

function EvidenceCard({ item }) {
  const { block } = item;
  const view = excerpt(block.lines, block.start_line, item.start_line, item.end_line);
  const cited =
    item.start_line === item.end_line
      ? `cited line ${item.start_line}`
      : `cited lines ${item.start_line}–${item.end_line}`;
  return (
    <li className="evidence evidence--live">
      <div className="evidence__head">
        <FileCode size={15} aria-hidden="true" className="evidence__icon" />
        <span className="evidence__file">
          {block.path}:{item.start_line}-{item.end_line}
        </span>
        <span className="evidence__meta">
          {SOURCE_LABELS[item.source] ?? item.source} · {cited}
        </span>
      </div>
      <CodePanel
        code={view.code}
        firstLine={view.firstLine}
        title={`${block.path} · lines ${view.firstLine}–${view.firstLine + view.code.split('\n').length - 1}`}
        marks={rangeMarks(item.start_line, item.end_line, 'cited')}
      />
    </li>
  );
}

export default function LiveFindingCard({ finding, snippetLines, hunk = null, repoLabel, decision, onDecide }) {
  const [dismissing, setDismissing] = useState(false);
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const start = finding.snippet_start_line;
  const end = finding.snippet_end_line;
  const lines = lineRange(start, end);
  const location = hunk ? `${finding.path} · ${lines}` : lines;
  const view = hunk
    ? excerpt(hunk.lines.map((line) => line.text), hunk.start_line, start, end)
    : excerpt(snippetLines, 1, start, end);
  const added = hunk ? new Set(hunk.lines.filter((line) => line.added).map((line) => line.number)) : null;

  async function save(choice, why) {
    setSaving(true);
    setError(null);
    try {
      await onDecide(choice, why);
      setDismissing(false);
    } catch (failure) {
      setError(`Could not save the decision: ${failure.message}`);
    } finally {
      setSaving(false);
    }
  }

  const className = ['finding', 'finding--violation', decision && `finding--${decision}`]
    .filter(Boolean)
    .join(' ');

  return (
    <article className={className} aria-label={`Finding at ${location}`}>
      <header className="finding__head">
        <span className="finding__location">{location}</span>
        <Badge tone="violation">Violation</Badge>
        <span className="finding__rule">
          <span className="finding__rule-id">{finding.rule_id}</span> {finding.rule_name}
        </span>
        <span className="finding__confidence">Confidence: {finding.confidence}</span>
      </header>

      <p className="finding__explanation">{finding.explanation}</p>

      <section className="finding__section">
        <h3 className="finding__label">{hunk ? 'In your diff' : 'In your snippet'}</h3>
        <CodePanel
          code={view.code}
          firstLine={view.firstLine}
          title={hunk ? `${finding.path} · ${lines.toLowerCase()} (new file)` : `Checked snippet · ${lines.toLowerCase()}`}
          marks={rangeMarks(start, end, 'violation', finding.rule_id)}
          addedLines={added}
        />
      </section>

      <section className="finding__section">
        <h3 className="finding__label">Evidence from {repoLabel}</h3>
        <ul className="evidence-list">
          {finding.evidence.map((item) => (
            <EvidenceCard key={`${item.evidence_id}:${item.start_line}`} item={item} />
          ))}
        </ul>
      </section>

      <footer className="finding__actions">
        {decision ? (
          <>
            <Badge tone={decision === 'accepted' ? 'success' : 'neutral'}>{DECISION_LABELS[decision]}</Badge>
            <span className="finding__logged">Saved to the decision log</span>
          </>
        ) : dismissing ? (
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
                placeholder="For example: legacy module, known exception"
                autoFocus
              />
            </label>
            <button type="submit" className="button button--secondary" disabled={saving || !reason.trim()}>
              Confirm dismiss
            </button>
            <button type="button" className="button button--text" onClick={() => setDismissing(false)} disabled={saving}>
              Cancel
            </button>
          </form>
        ) : (
          <>
            <button type="button" className="button button--secondary" onClick={() => save('accepted')} disabled={saving}>
              Accept
            </button>
            <button type="button" className="button button--secondary" onClick={() => setDismissing(true)} disabled={saving}>
              Dismiss
            </button>
          </>
        )}
      </footer>
      {error && (
        <p className="finding__error" role="alert">
          {error}
        </p>
      )}
    </article>
  );
}
