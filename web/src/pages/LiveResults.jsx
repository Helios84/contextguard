// Results of a check. States: running (the fixed steps and a timer), error,
// and done: the summary bar with the verdict first, how the check ran, the
// findings (or "No confident finding"), the checked input collapsed, and
// "What Claude saw". A diff check (pasted, or a pull request's in-scope files)
// shows its findings under each file; hunks without findings stay collapsed.
// In mock mode the same screen shows a saved result of a real run, and says so.
import { ExternalLink, ShieldCheck, TriangleAlert } from 'lucide-react';
import { Link, useNavigate } from 'react-router';
import Badge from '../components/Badge.jsx';
import { CheckProgress, CheckTimeline } from '../components/CheckSteps.jsx';
import CodeLegend from '../components/CodeLegend.jsx';
import CodePanel from '../components/CodePanel.jsx';
import EmptyState from '../components/EmptyState.jsx';
import LiveFindingCard from '../components/LiveFindingCard.jsx';
import SummaryBar from '../components/SummaryBar.jsx';
import WhatClaudeSaw from '../components/WhatClaudeSaw.jsx';
import { useAppState } from '../state/AppState.jsx';
import { decisionOf } from '../state/decisions.js';
import { canRerun, checkPath, useRerun } from '../state/historyEntries.js';
import { shortName, useProjectInfo } from '../state/projectInfo.js';
import { formatDay, formatTime, pluralize } from '../utils/format.js';

const STATUS_LABELS = { added: 'New file', renamed: 'Renamed', modified: 'Modified' };
const INPUT_LABELS = { snippet: 'Snippet', diff: 'Diff', pr: 'Pull request' };

// "16:00 UTC" style reset time of a GitHub rate limit, in the viewer's time.
function resetTime(iso) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : formatTime(date);
}

function PullRequestTitle({ pr }) {
  return (
    <p className="pr-title" data-testid="pr-title">
      <span>
        PR #{pr.number}: {pr.title}
      </span>
      {pr.html_url && (
        <a className="pr-title__link" href={pr.html_url} target="_blank" rel="noopener noreferrer">
          Open on GitHub <ExternalLink size={13} aria-hidden="true" />
        </a>
      )}
    </p>
  );
}

function DemoNote({ result }) {
  return (
    <p className="demo-label" data-testid="demo-note">
      <Badge tone="warning">Demo · saved results</Badge>
      <span>
        Saved result of a real check on {formatDay(result.demo?.ran_at)} ({result.demo?.results}). Nothing was sent;
        project code is linked, not stored.
      </span>
    </p>
  );
}
const WHOLE_HUNK_MAX_LINES = 40;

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

function inHunk(hunk, finding) {
  return hunk.start_line <= finding.snippet_start_line && finding.snippet_start_line <= hunk.end_line;
}

// One changed file of a diff: its path, then each hunk either as the finding
// cards on it (the card shows the hunk) or collapsed when it has no finding.
// `findings` holds { finding, index }, so decisions keep the result's order.
function DiffFile({ file, findings, renderFinding }) {
  const added = new Set(file.hunks.flatMap((hunk) => hunk.lines.filter((line) => line.added).map((line) => line.number)));
  const status = file.status === 'renamed' && file.old_path ? `Renamed from ${file.old_path}` : STATUS_LABELS[file.status];
  const loose = findings.filter((item) => !file.hunks.some((hunk) => inHunk(hunk, item.finding)));
  return (
    <section className="diff-file" aria-label={`File ${file.path}`}>
      <header className="diff-file__head">
        <h2 className="diff-file__path">{file.path}</h2>
        <span className="diff-file__meta">
          {status} · {pluralize(file.added_lines, 'added line')} · {pluralize(findings.length, 'finding')}
        </span>
      </header>
      {file.hunks.map((hunk) => {
        const items = findings.filter((item) => inHunk(hunk, item.finding));
        if (items.length) {
          const whole = items.length === 1 && hunk.lines.length <= WHOLE_HUNK_MAX_LINES;
          return items.map((item) => renderFinding(item, hunk, whole));
        }
        return (
          <details key={hunk.start_line} className="fold fold--hunk">
            <summary>
              Lines {hunk.start_line}–{hunk.end_line} of the new file · no findings
            </summary>
            <CodePanel
              code={hunk.lines.map((line) => line.text).join('\n')}
              firstLine={hunk.start_line}
              title={`${file.path} · lines ${hunk.start_line}–${hunk.end_line} of the new file`}
              addedLines={added}
            />
          </details>
        );
      })}
      {loose.map((item) => renderFinding(item, null, false))}
    </section>
  );
}

function SkippedFiles({ skipped }) {
  if (!skipped?.length) return null;
  return (
    <section className="diff-skipped" aria-label="Skipped files">
      <h2 className="section-label">Not checked</h2>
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

export default function LiveResults({ check }) {
  const navigate = useNavigate();
  const { backend, decisions, decideLive, notify } = useAppState();
  const rerun = useRerun();
  const project = useProjectInfo();
  const projectName = shortName(project.repository);
  const { result } = check;
  const ruleCount = result?.rules_checked ?? backend.health?.rules_checked ?? 0;
  const repoLabel = result?.repo_label ?? backend.health?.repo_label ?? check.repo;
  const isPr = check.inputType === 'pr';
  const isDiff = check.inputType === 'diff' || isPr;
  const snippetLines = check.code.split('\n');
  const findings = result?.findings ?? [];
  const indexed = findings.map((finding, index) => ({ finding, index }));
  const session = backend.health?.session;
  // A check from an earlier backend session: the backend no longer knows its id.
  const stale = Boolean(session && result && result.backend_session !== session);
  const onRerun = canRerun(check) ? () => rerun(check) : null;

  async function copyLink() {
    const url = `${window.location.origin}${checkPath(check.id)}`;
    try {
      await navigator.clipboard.writeText(url);
      notify('Link copied. It opens this check in this browser, where its History is kept.');
    } catch {
      notify(`Copying is not available here. The link is ${url}`);
    }
  }

  const renderFinding = ({ finding, index }, hunk = null, wholeHunk = false) => (
    <LiveFindingCard
      key={`${finding.path ?? ''}:${finding.rule_id}:${finding.snippet_start_line}:${index}`}
      finding={finding}
      snippetLines={snippetLines}
      hunk={hunk}
      wholeHunk={wholeHunk}
      project={projectName}
      repoUrl={result.repo_url ?? backend.health?.repo_url ?? null}
      commit={result.pinned_commit}
      decision={decisionOf(decisions[check.id]?.[String(index)])}
      stale={stale}
      demo={Boolean(check.demo)}
      onDecide={(decision, reason) => decideLive(check, index, decision, reason)}
      onRerun={onRerun}
    />
  );

  const files = isDiff && result?.files ? ` · ${pluralize(result.files.length, 'file')} checked` : '';

  return (
    <div className="page">
      <header className="page__header">
        <h1>Results</h1>
        {isPr && check.pr && <PullRequestTitle pr={check.pr} />}
        <p className="page__meta">
          {INPUT_LABELS[check.inputType] ?? 'Check'}
          {files} · {repoLabel} ·{' '}
          {check.demo && result?.demo ? `saved run of ${formatDay(result.demo.ran_at)}` : formatTime(check.ranAt)}
        </p>
        {check.demo && result && <DemoNote result={result} />}
      </header>

      {check.status === 'running' && <CheckProgress check={check} ruleCount={ruleCount} project={projectName} />}

      {check.status === 'error' && (
        <EmptyState
          tone="warning"
          title="Check did not run"
          icon={<TriangleAlert size={28} aria-hidden="true" />}
          action={
            <button
              type="button"
              className="button button--primary"
              onClick={() => (onRerun ? onRerun() : navigate('/'))}
            >
              Back to New check
            </button>
          }
        >
          <p role="alert">{check.error}</p>
          {check.errorData?.reset_at && resetTime(check.errorData.reset_at) && (
            <p data-testid="rate-limit-reset">The GitHub rate limit resets at {resetTime(check.errorData.reset_at)}.</p>
          )}
          <p className="muted">
            {isPr ? 'No rules were checked. The pull request is still picked in New check.' : 'No rules were checked. Your code is still in New check.'}
          </p>
        </EmptyState>
      )}

      {check.status === 'done' && (
        <>
          {result.base_mismatch_note && (
            <p className="notice notice--info" data-testid="base-mismatch">
              {result.base_mismatch_note}
            </p>
          )}
          <SummaryBar
            result={result}
            onNewCheck={() => navigate('/')}
            onRerun={onRerun}
            onCopyLink={copyLink}
          />
          <CheckTimeline result={result} project={projectName} />

          {findings.length === 0 && (
            <EmptyState title="No confident finding." icon={<ShieldCheck size={28} aria-hidden="true" />}>
              <p>Checked against {ruleCount} project rules. Other issues are not covered.</p>
              <p className="muted">
                ContextGuard reports a finding only when it can cite a rule and an example from this repository.
                See what Claude was shown below.
              </p>
            </EmptyState>
          )}

          {findings.length > 0 && <CodeLegend project={projectName} diff={isDiff} />}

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
              <SkippedFiles skipped={[...(result.out_of_scope ?? []), ...(result.skipped ?? [])]} />
            </>
          ) : (
            <>
              {findings.length > 0 && (
                <section className="findings" aria-label="Findings">
                  {indexed.map((item) => renderFinding(item))}
                </section>
              )}
              <details className="fold">
                <summary>Show full snippet ({pluralize(snippetLines.length, 'line')})</summary>
                <CodePanel code={check.code} title="Checked snippet" marks={snippetMarks(findings)} />
              </details>
            </>
          )}

          <WhatClaudeSaw result={result} project={projectName} />

          <p className="scope-note">
            Only the {ruleCount} rules listed on <Link to="/rules">Rules</Link> are checked. Other issues are not covered.
          </p>
        </>
      )}
    </div>
  );
}
