// Start screen: choose the input, then run a check against the project rules.
// Live mode runs a real check for every tab: a pasted snippet, a pasted diff,
// or a pull request the backend reads from GitHub. Mock mode replays the saved
// results of a real run for its samples and sends nothing. The welcome band is
// short, so the editor and Run check fit on the first screen; Ctrl/Cmd+Enter
// runs the check.
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { START_COMMAND } from '../api/backend.js';
import { DEMO_SOURCE, DEMO_UNKNOWN_INPUT, demoSampleFor, demoSamples } from '../api/demoBackend.js';
import Badge from '../components/Badge.jsx';
import CodeEditor from '../components/CodeEditor.jsx';
import Hero from '../components/Hero.jsx';
import PullRequestPicker from '../components/PullRequestPicker.jsx';
import SampleMenu from '../components/SampleMenu.jsx';
import StatsRow from '../components/StatsRow.jsx';
import { LIVE_DIFF_SAMPLES, LIVE_SNIPPET_SAMPLES } from '../data/liveSamples.js';
import { useAppState } from '../state/AppState.jsx';
import { checkPath, totalDecisions } from '../state/historyEntries.js';
import { useProjectInfo } from '../state/projectInfo.js';
import { formatDay, pluralize } from '../utils/format.js';

const TABS = [
  { id: 'snippet', label: 'Paste snippet' },
  { id: 'diff', label: 'Paste diff' },
  { id: 'pr', label: 'Pick pull request' },
];

const PICK_FIRST = 'Pick a pull request from the list, then press Run check.';
const PR_NOTE = 'One model call. The checked files are sent to the Anthropic API.';
const SENT_NOTE = {
  live: 'Snippets, diffs and pull request diffs are sent to the Anthropic API for checking.',
  mock: `Demo: nothing is sent. The results are saved from a real run on ${formatDay(DEMO_SOURCE.ran_at)}.`,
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
  const { inputMode, drafts, isLive, backend, liveRunning } = state;
  // message: { tone: 'warning' | 'info', text, action?, kind? }
  const [message, setMessage] = useState(null);
  // The picked pull request once its preview says it can be checked (see PullRequestPicker).
  const [readyPull, setReadyPull] = useState(null);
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

  const ruleCount = backend.health?.rules_checked ?? 0;
  const code = drafts[inputMode] ?? '';
  const samples =
    inputMode === 'pr' ? [] : isLive ? (inputMode === 'diff' ? LIVE_DIFF_SAMPLES : LIVE_SNIPPET_SAMPLES) : demoSamples(inputMode);
  const loadedSample = code.trim() ? samples.find((sample) => sameCode(sample.code, code)) : null;
  const sampleLabel = inputMode === 'diff' ? 'Load sample diff' : 'Load sample';
  // After the first check of this visitor (this session, or saved in this browser in
  // live mode) the hero is one line. The demo's saved checks do not count.
  const hasChecked = state.history.some((entry) => entry.check && !entry.saved);
  const running = liveRunning;
  // On the pull request tab, a picked pull request that cannot be checked (still
  // loading, nothing in scope, too large, or GitHub failed) disables Run check;
  // its preview says why.
  const prBlocked = isLive && inputMode === 'pr' && state.pickedPr != null && !readyPull;
  // "Pick a pull request first" only while nothing is picked.
  const shownMessage = message?.kind === 'pick' && state.pickedPr != null ? null : message;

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

  function runCheck() {
    if (running) return;
    if (isLive && backend.status !== 'connected') {
      setMessage({
        tone: 'warning',
        text: `The backend is not reachable, so the check cannot run. Start it with: ${START_COMMAND}`,
        action: 'retry',
      });
    } else if (inputMode === 'pr') {
      if (!isLive) {
        setMessage({ tone: 'info', text: 'Pull requests are available in live mode only.' });
      } else if (state.pickedPr == null) {
        setMessage({ tone: 'info', text: PICK_FIRST, kind: 'pick' });
      } else if (readyPull) {
        const check = state.runCheck({ inputType: 'pr', pull: readyPull });
        navigate(checkPath(check.id));
      }
      // Picked but not checkable: nothing to do, the preview explains why.
    } else if (!code.trim()) {
      const what = inputMode === 'diff' ? 'a unified diff' : 'a code snippet';
      setMessage({ tone: 'warning', text: `Paste ${what} to check, or load a sample.` });
    } else if (!isLive && !demoSampleFor(inputMode, code)) {
      // Mock mode never invents a result: only the samples have a saved one.
      setMessage({ tone: 'warning', text: DEMO_UNKNOWN_INPUT });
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
            <p className="page__subtitle">
              Paste code or a diff, or pick a pull request, to see where it breaks this project’s written conventions.
            </p>
          </div>
          <div className="check-head__repo">
            <label className="field field--inline">
              <span className="field__label">Repository</span>
              <select
                className="select"
                value={state.selectedRepo ?? ''}
                onChange={(event) => state.selectRepo(event.target.value)}
                disabled={backend.repos.length < 2}
              >
                {backend.repos.length === 0 && <option value="">No repository (backend not connected)</option>}
                {backend.repos.map((repo) => (
                  <option key={repo.name} value={repo.name}>{repo.label}</option>
                ))}
              </select>
            </label>
            {isLive ? (
              <LiveRepoBadge backend={backend} />
            ) : (
              <Badge tone="warning">Demo · saved results · {ruleCount} rules</Badge>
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
              {!isLive && tab.id === 'pr' && <span className="tab__tag">Live mode</span>}
            </button>
          ))}
        </div>

        {inputMode === 'pr' ? (
          <PullRequestPicker onReady={setReadyPull} />
        ) : (
          <div className="editor">
            <div className="editor__toolbar">
              <span className="editor__kind">
                {inputMode === 'diff' ? 'Unified diff' : 'Python snippet'} · {pluralize(code ? code.split('\n').length : 0, 'line')}
              </span>
              <span className="editor__actions">
                <SampleMenu key={inputMode} label={sampleLabel} samples={samples} onPick={editDraft} />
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
                    : `(evaluation case ${loadedSample.caseId}; its result was saved from a real run on ${formatDay(DEMO_SOURCE.ran_at)}, nothing is sent)`}
                </span>
              </p>
            )}
            <CodeEditor
              inputRef={inputRef}
              label={inputMode === 'diff' ? 'Diff to check' : 'Code to check'}
              value={code}
              onChange={editDraft}
              rows={12}
              placeholder={inputMode === 'diff' ? 'Paste a unified diff here' : 'Paste a code snippet here'}
            />
          </div>
        )}

        {shownMessage && (
          <div className={`notice notice--${shownMessage.tone}`} role="alert">
            <p>{shownMessage.text}</p>
            {shownMessage.action === 'retry' && (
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
          <span className="hint" data-testid="run-hint">
            {!isLive
              ? `Checks ${ruleCount} project rules. Demo: shows the saved result of a sample; nothing is sent. Other issues are not covered.`
              : inputMode === 'pr'
                ? `Checks ${ruleCount} project rules on the added lines of the pull request’s in-scope Python files. ${PR_NOTE} Other issues are not covered.`
                : inputMode === 'diff'
                  ? `Checks ${ruleCount} project rules on the added lines of Python files. The diff is sent to the Anthropic API for checking. Other issues are not covered.`
                  : `Checks ${ruleCount} project rules. The snippet is sent to the Anthropic API for checking. Other issues are not covered.`}
          </span>
          <button
            type="button"
            className="button button--primary button--run"
            onClick={runCheck}
            disabled={running || prBlocked}
            aria-label="Run check"
            aria-keyshortcuts="Control+Enter Meta+Enter"
            title={`Run check (${SHORTCUT})`}
          >
            Run check <kbd className="kbd">{SHORTCUT}</kbd>
          </button>
        </div>
      </section>
    </div>
  );
}
