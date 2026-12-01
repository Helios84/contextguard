// "What Claude saw": every code block sent to the model with the input, in
// the two groups the prompt has (reference examples from rules.json, then the
// code found by search), each marked cited or not cited by a finding; the
// retrieved candidates the quality filter left out (paths and the rule they
// break, never their code); and the findings validation dropped. Collapsed
// by default; this is where retrieval becomes visible.
import CodePanel from './CodePanel.jsx';
import RepoPath from './RepoPath.jsx';
import { lineRange, pluralize } from '../utils/format.js';

function CitedBadge({ cited }) {
  return <span className={`cite ${cited ? 'cite--yes' : 'cite--no'}`}>{cited ? 'cited' : 'not cited'}</span>;
}

function BlockRow({ block, cited, repoUrl, commit }) {
  const stored = Array.isArray(block.lines); // the demo data keeps paths and lines, never the code
  const lines = stored ? block.lines.length : block.end_line - block.start_line + 1;
  const meta =
    block.source === 'reference'
      ? `example for ${block.rule_ids?.length ? block.rule_ids.join(', ') : 'a rule'}`
      : [
          block.name && `${block.kind ? `${block.kind} ` : ''}${block.name}`,
          block.rank != null && `rank ${block.rank}`,
          block.score != null && `similarity ${block.score.toFixed(2)}`,
          block.note,
        ]
          .filter(Boolean)
          .join(' · ');
  return (
    <li className="saw-block" data-testid="saw-block">
      <div className="saw-block__head">
        <span className="saw-block__id">{block.evidence_id}</span>
        <RepoPath repoUrl={repoUrl} commit={commit} path={block.path} start={block.start_line} end={block.end_line} />
        <span className="saw-block__meta">{meta}</span>
        <CitedBadge cited={cited} />
      </div>
      {stored ? (
        <details className="fold fold--small">
          <summary>Show code ({pluralize(lines, 'line')})</summary>
          <CodePanel
            code={block.lines.join('\n')}
            firstLine={block.start_line}
            title={`${block.evidence_id} · ${block.path} · ${lineRange(block.start_line, block.end_line).toLowerCase()}`}
          />
        </details>
      ) : (
        <p className="muted saw-block__no-code">{pluralize(lines, 'line')} · code not stored in the demo, open the path on GitHub</p>
      )}
    </li>
  );
}

function FilteredList({ result, repoUrl, commit }) {
  const filtered = result.evidence_filtered;
  if (!result.retrieval) return <p className="muted">Retrieval was off for this check.</p>;
  if (filtered == null) return <p className="muted">Not recorded for this check (it ran before this was added).</p>;
  if (filtered.length === 0) return <p className="muted">None: every candidate before the top results passed.</p>;
  return (
    <ul className="saw-list">
      {filtered.map((chunk) => (
        <li key={`${chunk.path}:${chunk.start_line}`} className="saw-block saw-block--filtered" data-testid="saw-filtered">
          <div className="saw-block__head">
            <RepoPath repoUrl={repoUrl} commit={commit} path={chunk.path} start={chunk.start_line} end={chunk.end_line} />
            <span className="saw-block__meta">
              {chunk.kind} {chunk.name} · candidate {chunk.rank}
            </span>
            <span className="cite cite--filtered">
              breaks {chunk.matches.map((match) => `${match.rule_id} (line ${match.line})`).join(', ')}
            </span>
          </div>
        </li>
      ))}
    </ul>
  );
}

export default function WhatClaudeSaw({ result, project }) {
  const repoUrl = result.repo_url ?? null;
  const commit = result.pinned_commit;
  const cited = new Set(result.findings.flatMap((finding) => finding.evidence.map((item) => item.evidence_id)));
  const references = result.evidence.filter((block) => block.source === 'reference');
  const retrieved = result.evidence.filter((block) => block.source === 'retrieved');
  const citedCount = result.evidence.filter((block) => cited.has(block.evidence_id)).length;
  const filtered = result.evidence_filtered;
  const counts = [
    pluralize(result.evidence.length, 'code block'),
    `${citedCount} cited`,
    filtered != null && result.retrieval && `${filtered.length} left out by the quality filter`,
  ].filter(Boolean);

  return (
    <details className="saw" aria-label="What Claude saw">
      <summary className="saw__summary">
        <span className="saw__title">What Claude saw</span>
        <span className="saw__counts">{counts.join(' · ')}</span>
      </summary>
      <div className="saw__body">
        <p className="saw__intro">
          One request to Claude held the checked code, the {result.rules_checked} rules and the code blocks below. A
          finding is shown only if it cites one of these blocks and validation finds its quote there.
        </p>

        <section aria-label="Reference examples">
          <h3 className="saw__group">Reference examples (from rules.json) · {references.length}</h3>
          <ul className="saw-list">
            {references.map((block) => (
              <BlockRow key={block.evidence_id} block={block} cited={cited.has(block.evidence_id)} repoUrl={repoUrl} commit={commit} />
            ))}
          </ul>
        </section>

        <section aria-label="Retrieved by search">
          <h3 className="saw__group">
            Retrieved by search (top {retrieved.length} after quality filter)
            {result.retrieval_candidates != null && result.retrieval && ` · from ${result.retrieval_candidates} candidates`}
          </h3>
          {result.retrieval ? (
            <ul className="saw-list">
              {retrieved.map((block) => (
                <BlockRow key={block.evidence_id} block={block} cited={cited.has(block.evidence_id)} repoUrl={repoUrl} commit={commit} />
              ))}
            </ul>
          ) : (
            <p className="muted">Retrieval was off for this check.</p>
          )}
          <p className="saw__note">
            Similar {project} code is extra context: the project has older code that breaks its own rules, so code
            that matches a rule&rsquo;s violation signals is left out before Claude sees it.
          </p>
        </section>

        <section aria-label="Filtered out by quality filter">
          <h3 className="saw__group">
            Filtered out by quality filter{filtered != null && result.retrieval ? `: ${pluralize(filtered.length, 'chunk')}` : ''}
          </h3>
          <FilteredList result={result} repoUrl={repoUrl} commit={commit} />
        </section>

        {result.dropped.length > 0 && (
          <section aria-label="Dropped by validation">
            <h3 className="saw__group">Dropped by validation: {pluralize(result.dropped.length, 'finding')}</h3>
            <ul className="saw-dropped">
              {result.dropped.map((item, index) => (
                <li key={index}>
                  <span className="finding__rule-id">{item.rule_id ?? '?'}</span>{' '}
                  {item.path ? `${item.path} · ` : ''}
                  {item.snippet_start_line != null ? lineRange(item.snippet_start_line, item.snippet_end_line) : 'no lines'}: {item.reason}
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </details>
  );
}
