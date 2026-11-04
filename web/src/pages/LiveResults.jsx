// Results of a real check from the backend. States: running, error,
// findings, and "No confident finding" when no finding survived validation.
// A diff check shows its findings grouped by file, under each file's new
// path and its hunks, with the added lines highlighted.
import { ShieldCheck, TriangleAlert } from 'lucide-react';
import { Link, useNavigate } from 'react-router';
import CodePanel from '../components/CodePanel.jsx';
import EmptyState from '../components/EmptyState.jsx';
import LiveFindingCard from '../components/LiveFindingCard.jsx';
import { useAppState } from '../state/AppState.jsx';
import { formatTime, pluralize } from '../utils/format.js';

const STATUS_LABELS = { added: 'New file', renamed: 'Renamed', modified: 'Modified' };

function snippetMarks(findings) {
  const marks = {};
  for (const finding of findings) {
    for (let line = finding.snippet_start_line; line <= finding.snippet_end_line; line += 1) {
      const existing = marks[line];
      const label = line === finding.snippet_start_line ? [finding.rule_id] : [];
      marks[line] = { kind: 'violation', ruleIds: [...(existing?.ruleIds ?? []), ...label] };
    }
  }
  return marks;
}

function hunkOf(file, line) {
  return file.hunks.find((hunk) => hunk.start_line <= line && line <= hunk.end_line) ?? null;
}

// One changed file of a diff: its path, its hunks, and the findings on it.
// `findings` holds { finding, index }, so decisions keep the result's order.
function DiffFile({ file, findings, renderFinding }) {
  const marks = snippetMarks(findings.map((item) => item.finding));
  const added = new Set(
    file.hunks.flatMap((hunk) => hunk.lines.filter((line) => line.added).map((line) => line.number)),
  );
  const status =
    file.status === 'renamed' && file.old_path ? `Renamed from ${file.old_path}` : STATUS_LABELS[file.status];
  return (
    <section className="diff-file" aria-label={`File ${file.path}`}>
      <header className="diff-file__head">
        <h2 className="diff-file__path">{file.path}</h2>
        <span className="diff-file__meta">
          {status} · {pluralize(file.added_lines, 'added line')} · {pluralize(findings.length, 'finding')}
        </span>
      </header>
      {file.hunks.map((hunk) => (
        <CodePanel
          key={hunk.start_line}
          code={hunk.lines.map((line) => line.text).join('\n')}
          firstLine={hunk.start_line}
          title={`${file.path} · lines ${hunk.start_line}–${hunk.end_line} of the new file`}
          marks={marks}
          addedLines={added}
        />
      ))}
      {findings.length > 0 && (
        <div className="findings" aria-label={`Findings in ${file.path}`}>
          {findings.map((item) => renderFinding(item, hunkOf(file, item.finding.snippet_start_line)))}
        </div>
      )}
    </section>
  );
}

function SkippedFiles({ skipped }) {
  if (!skipped?.length) return null;
  return (
    <section className="diff-skipped" aria-label="Skipped files">
      <h2 className="finding__label">Not checked</h2>
      <ul>
        {skipped.map((item) => (
          <li key={item.path}>
            <code>{item.path}</code> · {item.reason}
          </li>
        ))}
      </ul>
    </section>
  );
}

function RunDetails({ result }) {
  const retrieved = result.evidence.filter((block) => block.source === 'retrieved').length;
  const retrieval = result.retrieval ? `on (${pluralize(retrieved, 'similar chunk')})` : 'off';
  return (
    <footer className="run-details" aria-label="Check details">
      <span>Model: {result.model}</span>
      <span>Commit: {result.pinned_commit.slice(0, 7)}</span>
      <span>Retrieval: {retrieval}</span>
      <span>Latency: {(result.latency_ms / 1000).toFixed(1)} s</span>
      <span>Dropped by validation: {result.dropped.length}</span>
    </footer>
  );
}

export default function LiveResults({ check }) {
  const navigate = useNavigate();
  const { backend, decisions, decideLive } = useAppState();
  const { result } = check;
  const ruleCount = result?.rules_checked ?? backend.health?.rules_checked ?? 0;
  const repoLabel = result?.repo_label ?? backend.health?.repo_label ?? check.repo;
  const isDiff = check.inputType === 'diff';
  const snippetLines = check.code.split('\n');
  const findings = result?.findings ?? [];
  const indexed = findings.map((finding, index) => ({ finding, index }));

  const renderFinding = ({ finding, index }, hunk = null) => (
    <LiveFindingCard
      key={`${finding.path ?? ''}:${finding.rule_id}:${finding.snippet_start_line}:${index}`}
      finding={finding}
      snippetLines={snippetLines}
      hunk={hunk}
      repoLabel={repoLabel}
      decision={decisions[check.id]?.[String(index)]}
      onDecide={(decision, reason) => decideLive(check, index, decision, reason)}
    />
  );

  let summary;
  if (check.status === 'running') summary = `Checking against ${ruleCount} project rules…`;
  else if (check.status === 'error') summary = 'Check did not run · no rules were checked';
  else {
    summary = `Checked against ${ruleCount} project rules · ${pluralize(findings.length, 'finding')} · ${(result.latency_ms / 1000).toFixed(1)} s`;
  }

  const files = isDiff && result?.files ? ` · ${pluralize(result.files.length, 'file')} checked` : '';

  return (
    <div className="page">
      <header className="page__header">
        <h1>Results</h1>
        <p className="results-summary" aria-live="polite">{summary}</p>
        <p className="page__meta">
          {isDiff ? 'Diff' : 'Snippet'}
          {files} · {repoLabel} · {formatTime(check.ranAt)}
        </p>
      </header>

      {check.status === 'running' && (
        <EmptyState title="Checking" icon={<span className="spinner" aria-hidden="true" />}>
          <p>Retrieving similar code from {repoLabel}, then checking the rules with the model…</p>
        </EmptyState>
      )}

      {check.status === 'error' && (
        <EmptyState
          tone="warning"
          title="Check did not run"
          icon={<TriangleAlert size={28} aria-hidden="true" />}
          action={
            <button type="button" className="button button--primary" onClick={() => navigate('/')}>
              Back to New check
            </button>
          }
        >
          <p role="alert">{check.error}</p>
        </EmptyState>
      )}

      {check.status === 'done' && (
        <>
          {!isDiff && <CodePanel code={check.code} title="Checked snippet" marks={snippetMarks(findings)} />}

          {findings.length === 0 && (
            <EmptyState title="No confident finding." icon={<ShieldCheck size={28} aria-hidden="true" />}>
              <p>Checked against {ruleCount} project rules. Other issues are not covered.</p>
              <p className="muted">
                ContextGuard reports a finding only when it can cite a rule and an example from this repository.
              </p>
            </EmptyState>
          )}

          {isDiff ? (
            <>
              <section className="diff-files" aria-label="Checked files">
                {result.files.map((file) => (
                  <DiffFile
                    key={file.path}
                    file={file}
                    findings={indexed.filter((item) => item.finding.path === file.path)}
                    renderFinding={renderFinding}
                  />
                ))}
              </section>
              <SkippedFiles skipped={result.skipped} />
            </>
          ) : (
            findings.length > 0 && (
              <section className="findings" aria-label="Findings">
                {indexed.map((item) => renderFinding(item))}
              </section>
            )
          )}

          <p className="scope-note">
            Only the {ruleCount} rules listed on <Link to="/rules">Rules</Link> are checked. Other issues are not covered.
          </p>
          <RunDetails result={result} />
        </>
      )}
    </div>
  );
}
