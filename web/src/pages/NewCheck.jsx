// Start screen: choose the input, then run a check against the project rules.
// In live mode the snippet and diff tabs run a real check; the pull request
// tab stays on mock data and says so. The welcome band is short, so the
// editor and Run check fit on the first screen; Ctrl/Cmd+Enter runs the check.
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { START_COMMAND } from '../api/backend.js';
import Badge from '../components/Badge.jsx';
import CodeEditor from '../components/CodeEditor.jsx';
import DemoControls from '../components/DemoControls.jsx';
import Hero from '../components/Hero.jsx';
import SampleMenu from '../components/SampleMenu.jsx';
import StatsRow from '../components/StatsRow.jsx';
import { LIVE_DIFF_SAMPLES, LIVE_SNIPPET_SAMPLES } from '../data/liveSamples.js';
import { PULL_REQUESTS, REPOSITORIES, SAMPLE_DIFF, SAMPLE_SNIPPET } from '../data/mockData.js';
import { useAppState } from '../state/AppState.jsx';
import { checkPath, totalDecisions } from '../state/historyEntries.js';
import { useProjectInfo } from '../state/projectInfo.js';
import { pluralize } from '../utils/format.js';

const TABS = [
  { id: 'snippet', label: 'Paste snippet' },
  { id: 'diff', label: 'Paste diff' },
  { id: 'pr', label: 'Pick pull request' },
];

const PR_LATER = 'Pull request selection arrives in a later phase. For this demo, paste the diff instead.';
const DEMO_TABS_NOTE = 'Demo data: the pull request tab shows mock results in this phase. Paste snippet and Paste diff run real checks.';
const SENT_NOTE = {
  live: 'Snippets and diffs are sent to the Anthropic API for checking.',
  mock: 'Demo: nothing is sent. Live checks send snippets to the Anthropic API.',
};
// The one sample per tab of mock mode, named like the live samples.
const MOCK_SAMPLES = {
  snippet: [{ id: 'demo', tag: 'Demo', title: 'Raw SQL query in a handler', code: SAMPLE_SNIPPET }],
  diff: [{ id: 'demo', tag: 'Demo', title: 'Handler with a raw SQL query', code: SAMPLE_DIFF }],
};

const IS_MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform ?? '');
const SHORTCUT = IS_MAC ? '⌘ Enter' : 'Ctrl Enter';

function sameCode(a, b) {
  return a.replace(/\r\n?/g, '\n').trim() === b.replace(/\r\n?/g, '\n').trim();
}

function LiveRepoBadge({ backend }) {
  if (backend.status === 'connecting') return <Badge tone="neutral">Connecting to backend…</Badge>;
  if (backend.status !== 'connected') return <Badge tone="warning">Backend not reachable</Badge>;
  const count = backend.health.rules_checked;
  return backend.health.index_ready ? (
    <Badge tone="success">Repository indexed · {count} rules loaded</Badge>
  ) : (
    <Badge tone="warning">Repository not indexed · {count} rules loaded</Badge>
  );
}

export default function NewCheck() {
  const navigate = useNavigate();
  const state = useAppState();
  const { enabledRules, repoIndexed, inputMode, drafts, notify, isLive, backend, liveRunning } = state;
  // message: { tone: 'warning' | 'info', text, action? }
  const [message, setMessage] = useState(null);
  const [selectedPr, setSelectedPr] = useState(null);
  // The hero buttons switch the tab, then bring the input into view.
  const [focusRequest, setFocusRequest] = useState(0);
  const panelRef = useRef(null);
  const inputRef = useRef(null);
  const project = useProjectInfo();

  useEffect(() => {
    if (focusRequest === 0) return;
    panelRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    inputRef.current?.focus({ preventScroll: true });
  }, [focusRequest]);

  // The snippet and diff tabs run real checks in live mode.
  const liveInput = isLive && inputMode !== 'pr';
  const ruleCount = liveInput ? (backend.health?.rules_checked ?? 0) : enabledRules.length;
  const code = drafts[inputMode] ?? '';
  const samples = inputMode === 'pr' ? [] : isLive ? (inputMode === 'diff' ? LIVE_DIFF_SAMPLES : LIVE_SNIPPET_SAMPLES) : MOCK_SAMPLES[inputMode];
  const loadedSample = code.trim() ? samples.find((sample) => sameCode(sample.code, code)) : null;
  const sampleLabel = isLive && inputMode === 'diff' ? 'Load sample diff' : 'Load sample';
  // After the first check of this session (or a saved live check) the hero is one line.
  const hasChecked = state.history.some((entry) => entry.check);
  const running = liveInput && liveRunning;

  function changeTab(id) {
    state.setInputMode(id);
    setMessage(null);
  }

  function startWith(id) {
    changeTab(id);
    setFocusRequest((count) => count + 1);
  }

  function editDraft(text) {
    state.setDraft(inputMode, text);
    setMessage(null);
  }

  function pickPr(pr) {
    setSelectedPr(pr.number);
    setMessage({ tone: 'info', text: PR_LATER, action: 'diff' });
  }

  function runCheck() {
    if (running) return;
    if (liveInput && backend.status !== 'connected') {
      setMessage({
        tone: 'warning',
        text: `The backend is not reachable, so the check cannot run. Start it with: ${START_COMMAND}`,
        action: 'retry',
      });
    } else if (!liveInput && !repoIndexed) {
      setMessage({
        tone: 'warning',
        text: 'This repository is not indexed yet. ContextGuard needs the index to find examples from the project’s own files, so the check cannot run until indexing finishes.',
        action: 'index',
      });
    } else if (inputMode === 'pr') {
      setMessage({ tone: 'info', text: PR_LATER, action: 'diff' });
    } else if (!liveInput && ruleCount === 0) {
      setMessage({ tone: 'warning', text: 'All rules are turned off. Turn on at least one rule on the Rules screen.', action: 'rules' });
    } else if (!code.trim()) {
      const what = inputMode === 'diff' ? 'a unified diff' : 'a code snippet';
      setMessage({ tone: 'warning', text: `Paste ${what} to check, or load the sample.` });
    } else {
      const check = state.runCheck({ inputType: inputMode, code });
      navigate(checkPath(check.id));
    }
  }

  // Ctrl+Enter (Cmd+Enter on a Mac) anywhere in the panel runs the check.
  function onPanelKeyDown(event) {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      runCheck();
    }
  }

  const stats = (
    <StatsRow
      ruleCount={project.ruleCount}
      checks={state.history.length}
      decisions={totalDecisions(state.history, state.decisions)}
      note={isLive ? SENT_NOTE.live : SENT_NOTE.mock}
    />
  );

  return (
    <div className="page page--check">
      <Hero
        compact={hasChecked}
        stats={stats}
        onSnippet={() => startWith('snippet')}
        onDiff={() => startWith('diff')}
      />

      <section className="panel check-panel" ref={panelRef} onKeyDown={onPanelKeyDown} aria-labelledby="new-check-title">
        <div className="check-head">
          <div className="check-head__title">
            <h1 id="new-check-title">New check</h1>
            <p className="page__subtitle">Paste code or a diff to see where it breaks this project’s written conventions.</p>
          </div>
          <div className="check-head__repo">
            <label className="field field--inline">
              <span className="field__label">Repository</span>
              {isLive ? (
                <select
                  className="select"
                  value={state.selectedRepo ?? ''}
                  onChange={(event) => state.selectRepo(event.target.value)}
                  disabled={backend.repos.length === 0}
                >
                  {backend.repos.length === 0 && <option value="">No repository (backend not connected)</option>}
                  {backend.repos.map((repo) => (
                    <option key={repo.name} value={repo.name}>{repo.label}</option>
                  ))}
                </select>
              ) : (
                <select className="select">
                  {REPOSITORIES.map((repo) => (
                    <option key={repo.id} value={repo.id}>{repo.label}</option>
                  ))}
                </select>
              )}
            </label>
            {liveInput ? (
              <LiveRepoBadge backend={backend} />
            ) : repoIndexed ? (
              <Badge tone="success">Repository indexed · {ruleCount} rules loaded</Badge>
            ) : (
              <Badge tone="warning">Repository not indexed · {ruleCount} rules loaded</Badge>
            )}
          </div>
        </div>

        <div className="tabs" role="tablist" aria-label="Input type">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={inputMode === tab.id}
              className={`tab ${inputMode === tab.id ? 'tab--active' : ''}`}
              onClick={() => changeTab(tab.id)}
            >
              {tab.label}
              {isLive && tab.id === 'pr' && <span className="tab__tag">Demo data</span>}
            </button>
          ))}
        </div>

        {isLive && inputMode === 'pr' && (
          <p className="notice notice--warning">{DEMO_TABS_NOTE}</p>
        )}

        {inputMode === 'pr' ? (
          <ul className="pr-list" aria-label="Open pull requests">
            {PULL_REQUESTS.map((pr) => (
              <li key={pr.number}>
                <button
                  type="button"
                  className={`pr ${selectedPr === pr.number ? 'pr--selected' : ''}`}
                  onClick={() => pickPr(pr)}
                >
                  <span className="pr__number">#{pr.number}</span>
                  <span className="pr__title">{pr.title}</span>
                  <span className="pr__meta">{pr.author} · updated {pr.updated}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <div className="editor">
            <div className="editor__toolbar">
              <span className="editor__kind">
                {inputMode === 'diff' ? 'Unified diff' : 'Python snippet'} · {pluralize(code ? code.split('\n').length : 0, 'line')}
              </span>
              <span className="editor__actions">
                {isLive ? (
                  <SampleMenu
                    key={inputMode}
                    label={sampleLabel}
                    samples={samples}
                    onPick={editDraft}
                  />
                ) : (
                  <button type="button" className="button button--text" onClick={() => editDraft(samples[0].code)}>
                    {sampleLabel}
                  </button>
                )}
                <button type="button" className="button button--text" onClick={() => editDraft('')}>
                  Clear
                </button>
              </span>
            </div>
            {loadedSample && (
              <p className="sample-label" data-testid="sample-label">
                <span className="sample-label__name">
                  Sample: {loadedSample.tag} · {loadedSample.title}
                </span>{' '}
                <span className="sample-label__note">
                  {isLive
                    ? '(prepared code; paste your own to check real code)'
                    : '(mock data; the results are prepared, nothing is sent)'}
                </span>
              </p>
            )}
            <CodeEditor
              inputRef={inputRef}
              label={inputMode === 'diff' ? 'Diff to check' : 'Code to check'}
              value={code}
              onChange={editDraft}
              rows={liveInput ? 12 : inputMode === 'diff' ? 12 : 8}
              placeholder={inputMode === 'diff' ? 'Paste a unified diff here' : 'Paste a code snippet here'}
            />
          </div>
        )}

        {message && (
          <div className={`notice notice--${message.tone}`} role="alert">
            <p>{message.text}</p>
            {message.action === 'index' && (
              <button type="button" className="button button--secondary" onClick={() => notify('Indexing a repository from the interface arrives in a later phase.')}>
                Index repository
              </button>
            )}
            {message.action === 'diff' && (
              <button type="button" className="button button--secondary" onClick={() => changeTab('diff')}>
                Switch to Paste diff
              </button>
            )}
            {message.action === 'rules' && (
              <button type="button" className="button button--secondary" onClick={() => navigate('/rules')}>
                Open Rules
              </button>
            )}
            {message.action === 'retry' && (
              <button
                type="button"
                className="button button--secondary"
                onClick={() => {
                  setMessage(null);
                  state.connectBackend();
                }}
              >
                Retry connection
              </button>
            )}
          </div>
        )}

        <div className="panel__footer">
          <span className="hint">
            {!liveInput
              ? `Checks ${ruleCount} project rules. Other issues are not covered.`
              : inputMode === 'diff'
                ? `Checks ${ruleCount} project rules on the added lines of Python files. The diff is sent to the Anthropic API for checking. Other issues are not covered.`
                : `Checks ${ruleCount} project rules. The snippet is sent to the Anthropic API for checking. Other issues are not covered.`}
          </span>
          <button
            type="button"
            className="button button--primary button--run"
            onClick={runCheck}
            disabled={running}
            aria-label="Run check"
            aria-keyshortcuts="Control+Enter Meta+Enter"
            title={`Run check (${SHORTCUT})`}
          >
            Run check <kbd className="kbd">{SHORTCUT}</kbd>
          </button>
        </div>
      </section>

      {!isLive && (
        <DemoControls>
          <label className="demo-toggle">
            <input
              type="checkbox"
              checked={!repoIndexed}
              onChange={(event) => {
                state.setRepoIndexed(!event.target.checked);
                setMessage(null);
              }}
            />
            Simulate: repository not indexed
          </label>
        </DemoControls>
      )}
    </div>
  );
}
