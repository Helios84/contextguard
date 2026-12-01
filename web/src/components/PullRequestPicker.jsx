// The "Pick pull request" tab. Live mode: the backend lists the repository's
// recent pull requests from GitHub (read-only; the browser never calls GitHub),
// with a search by number or title. Picking one shows the files a check will
// cover and their size; New check's Run check button (or Ctrl/Cmd+Enter) then
// runs the usual diff check on them.
// Mock mode has no saved pull request check, so it says the tab is available
// in live mode instead of showing anything invented.
import { ExternalLink, GitPullRequest } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { DEMO_PULL_REQUESTS } from '../api/demoBackend.js';
import { useAppState } from '../state/AppState.jsx';
import { formatCount, formatTime, pluralize } from '../utils/format.js';

function resetAt(error) {
  const iso = error?.data?.reset_at;
  const date = iso ? new Date(iso) : null;
  return date && !Number.isNaN(date.getTime()) ? formatTime(date) : null;
}

// One sentence for a failed GitHub read, by the error code the backend sends.
function githubProblem(error) {
  const code = error?.data?.code;
  if (code === 'github_rate_limited') {
    const when = resetAt(error);
    return `${error.message}${when ? ` It resets at ${when}.` : ''}`;
  }
  if (code === 'github_timeout' || code === 'github_network') {
    return `GitHub is not reachable from the backend right now. ${error.message}`;
  }
  return error?.message ?? 'Reading pull requests failed.';
}

function Notice({ tone = 'info', children, onRetry }) {
  return (
    <div className={`notice notice--${tone}`} role={tone === 'warning' ? 'alert' : 'status'}>
      <p>{children}</p>
      {onRetry && (
        <button type="button" className="button button--secondary" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

function updated(iso) {
  const date = iso ? new Date(iso) : null;
  return date && !Number.isNaN(date.getTime()) ? formatTime(date) : '—';
}

function counts(pull) {
  if (pull.changed_files == null) return 'files and lines when picked';
  return `${pluralize(pull.changed_files, 'file')} · +${formatCount(pull.additions)} −${formatCount(pull.deletions)}`;
}

function matches(pull, query) {
  const text = query.trim().toLowerCase().replace(/^#/, '');
  if (!text) return true;
  return String(pull.number).startsWith(text) || pull.title.toLowerCase().includes(text);
}

function PullRow({ pull, picked, onPick }) {
  return (
    <li className={`pr ${picked ? 'pr--selected' : ''}`} data-testid="pr-row">
      <button type="button" className="pr__pick" onClick={() => onPick(pull.number)} aria-pressed={picked}>
        <span className="pr__number">#{pull.number}</span>
        <span className="pr__title">{pull.title}</span>
        <span className="pr__meta">
          {pull.author} · {pull.state}
          {pull.draft ? ' · draft' : ''} · {counts(pull)} · updated {updated(pull.updated_at)}
        </span>
      </button>
      {pull.html_url && (
        <a className="pr__link" href={pull.html_url} target="_blank" rel="noopener noreferrer" aria-label={`Open #${pull.number} on GitHub`}>
          <ExternalLink size={14} aria-hidden="true" />
        </a>
      )}
    </li>
  );
}

function Preview({ preview }) {
  const { pull, files, out_of_scope: outOfScope, sizes, empty, too_large: tooLarge, scope } = preview;
  // The list can be long: bring the preview of the picked pull request into view.
  const ref = useRef(null);
  useEffect(() => {
    ref.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
  }, [pull.number]);
  return (
    <section className="pr-preview" aria-label={`Pull request #${pull.number}`} ref={ref}>
      <header className="pr-preview__head">
        <h2 className="pr-preview__title">
          PR #{pull.number}: {pull.title}
        </h2>
        {pull.html_url && (
          <a href={pull.html_url} target="_blank" rel="noopener noreferrer" className="pr-preview__link">
            Open on GitHub <ExternalLink size={13} aria-hidden="true" />
          </a>
        )}
      </header>

      {files.length > 0 && (
        <>
          <h3 className="section-label">Checked: {pluralize(files.length, 'file')} inside {scope.join(', ')}</h3>
          <ul className="pr-files" data-testid="pr-files">
            {files.map((file) => (
              <li key={file.path}>
                <code>{file.path}</code> · {file.status} · +{file.added_lines} −{file.removed_lines}
              </li>
            ))}
          </ul>
          <p className="muted" data-testid="pr-sizes">
            {formatCount(sizes.lines)} of {formatCount(sizes.limit_lines)} lines · {formatCount(sizes.bytes)} of{' '}
            {formatCount(sizes.limit_bytes)} bytes · {pluralize(sizes.added_lines, 'added line')}
          </p>
        </>
      )}

      {outOfScope.length > 0 && (
        <details className="fold fold--small">
          <summary>Not checked: {pluralize(outOfScope.length, 'file')}</summary>
          <ul className="pr-files">
            {outOfScope.map((file) => (
              <li key={file.path}>
                <code>{file.path}</code> · {file.reason}
              </li>
            ))}
          </ul>
        </details>
      )}

      {/* Only a pull request that will be checked needs the note about its base. */}
      {!empty && !tooLarge && (
        <p className="notice notice--info" data-testid="base-mismatch">
          {preview.base_mismatch_note}
        </p>
      )}

      {empty ? (
        <Notice tone="warning">
          Nothing to check: this pull request adds no lines to Python files inside {scope.join(', ')} (tests and
          migrations are left out). No model call is made.
        </Notice>
      ) : (
        tooLarge && (
          <Notice tone="warning">
            Too large to check in one call: the checked part has {formatCount(sizes.lines)} lines and{' '}
            {formatCount(sizes.bytes)} bytes; the limit is {formatCount(sizes.limit_lines)} lines and{' '}
            {formatCount(sizes.limit_bytes)} bytes.
          </Notice>
        )
      )}
    </section>
  );
}

// onReady(pull | null): the picked pull request once its preview shows it can be
// checked (loaded, with in-scope lines, within the size limit), else null. New
// check's Run check button then runs it.
export default function PullRequestPicker({ onReady }) {
  const { api, isLive, backend, selectedRepo, pickedPr, setPickedPr } = useAppState();
  const [list, setList] = useState({ status: 'idle', data: null, error: null });
  const [preview, setPreview] = useState({ status: 'idle', number: null, data: null, error: null });
  const [query, setQuery] = useState('');
  const connected = isLive && backend.status === 'connected' && selectedRepo;

  const loadList = useCallback(async () => {
    setList({ status: 'loading', data: null, error: null });
    try {
      setList({ status: 'done', data: await api.githubPulls(selectedRepo), error: null });
    } catch (error) {
      setList({ status: 'error', data: null, error });
    }
  }, [api, selectedRepo]);

  const loadPreview = useCallback(
    async (number) => {
      setPreview({ status: 'loading', number, data: null, error: null });
      try {
        const data = await api.githubPull(selectedRepo, number);
        setPreview((current) => (current.number === number ? { status: 'done', number, data, error: null } : current));
      } catch (error) {
        setPreview((current) => (current.number === number ? { status: 'error', number, data: null, error } : current));
      }
    },
    [api, selectedRepo],
  );

  useEffect(() => {
    if (connected) loadList();
  }, [connected, loadList]);

  // A pull request picked earlier (or by Re-run from History) opens its preview.
  useEffect(() => {
    if (connected && pickedPr != null && preview.number !== pickedPr) loadPreview(pickedPr);
  }, [connected, pickedPr, preview.number, loadPreview]);

  const ready =
    preview.status === 'done' && preview.number === pickedPr && !preview.data.empty && !preview.data.too_large
      ? preview.data.pull
      : null;

  useEffect(() => {
    onReady?.(ready);
  }, [ready, onReady]);

  // Leaving the tab forgets the ready pull request; the preview reloads on return.
  useEffect(() => () => onReady?.(null), [onReady]);

  const shown = useMemo(() => (list.data?.pulls ?? []).filter((pull) => matches(pull, query)), [list.data, query]);

  if (!isLive) {
    return (
      <div className="pr-empty" data-testid="pr-demo">
        <GitPullRequest size={22} aria-hidden="true" />
        <p>{DEMO_PULL_REQUESTS}</p>
      </div>
    );
  }
  if (!connected) {
    return <Notice tone="warning">Pull requests are read by the backend, which is not connected.</Notice>;
  }

  return (
    <div className="pr-picker">
      {list.status === 'loading' && <Notice>Loading pull requests from GitHub…</Notice>}
      {list.status === 'error' && (
        <Notice tone="warning" onRetry={loadList}>
          {githubProblem(list.error)}
        </Notice>
      )}
      {list.status === 'done' && (
        <>
          <div className="pr-picker__bar">
            <label className="field field--inline pr-picker__search">
              <span className="field__label">Search</span>
              <input
                className="input"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Number or title"
              />
            </label>
            <span className="muted">
              {list.data.github_repo} · newest first{list.data.counts_included ? '' : ' · file and line counts appear when you pick one'}
            </span>
          </div>
          {list.data.pulls.length === 0 ? (
            <Notice>No open or recently closed pull requests.</Notice>
          ) : shown.length === 0 ? (
            <Notice>No pull request matches “{query}”.</Notice>
          ) : (
            <ul className="pr-list" aria-label="Pull requests">
              {shown.map((pull) => (
                <PullRow key={pull.number} pull={pull} picked={pickedPr === pull.number} onPick={setPickedPr} />
              ))}
            </ul>
          )}
        </>
      )}

      {preview.status === 'loading' && <Notice>Reading pull request #{preview.number} from GitHub…</Notice>}
      {preview.status === 'error' && (
        <Notice tone="warning" onRetry={() => loadPreview(preview.number)}>
          {githubProblem(preview.error)}
        </Notice>
      )}
      {preview.status === 'done' && <Preview preview={preview.data} />}
    </div>
  );
}
