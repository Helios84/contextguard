// Start screen: choose the input, then run a check against the project rules.
import { useState } from 'react';
import { useNavigate } from 'react-router';
import Badge from '../components/Badge.jsx';
import DemoControls from '../components/DemoControls.jsx';
import { PULL_REQUESTS, REPOSITORIES, SAMPLE_DIFF, SAMPLE_SNIPPET } from '../data/mockData.js';
import { useAppState } from '../state/AppState.jsx';

const TABS = [
  { id: 'snippet', label: 'Paste snippet' },
  { id: 'diff', label: 'Paste diff' },
  { id: 'pr', label: 'Pick pull request' },
];

const SAMPLES = { snippet: SAMPLE_SNIPPET, diff: SAMPLE_DIFF };
const PR_LATER = 'Pull request selection arrives in a later phase. For this demo, paste the diff instead.';

export default function NewCheck() {
  const navigate = useNavigate();
  const state = useAppState();
  const { enabledRules, repoIndexed, inputMode, drafts, notify } = state;
  // message: { tone: 'warning' | 'info', text, action? }
  const [message, setMessage] = useState(null);
  const [selectedPr, setSelectedPr] = useState(null);

  const ruleCount = enabledRules.length;
  const code = drafts[inputMode] ?? '';

  function changeTab(id) {
    state.setInputMode(id);
    setMessage(null);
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
    if (!repoIndexed) {
      setMessage({
        tone: 'warning',
        text: 'This repository is not indexed yet. ContextGuard needs the index to find examples from the project’s own files, so the check cannot run until indexing finishes.',
        action: 'index',
      });
    } else if (inputMode === 'pr') {
      setMessage({ tone: 'info', text: PR_LATER, action: 'diff' });
    } else if (ruleCount === 0) {
      setMessage({ tone: 'warning', text: 'All rules are turned off. Turn on at least one rule on the Rules screen.', action: 'rules' });
    } else if (!code.trim()) {
      const what = inputMode === 'diff' ? 'a unified diff' : 'a code snippet';
      setMessage({ tone: 'warning', text: `Paste ${what} to check, or load the sample.` });
    } else {
      state.runCheck({ inputType: inputMode, code });
      navigate('/results');
    }
  }

  return (
    <div className="page">
      <header className="page__header">
        <h1>New check</h1>
        <p className="page__subtitle">Paste code or a diff to see where it breaks this project’s written conventions.</p>
      </header>

      <div className="panel">
        <div className="repo-row">
          <label className="field">
            <span className="field__label">Repository</span>
            <select className="select">
              {REPOSITORIES.map((repo) => (
                <option key={repo.id} value={repo.id}>{repo.label}</option>
              ))}
            </select>
          </label>
          {repoIndexed ? (
            <Badge tone="success">Repository indexed · {ruleCount} rules loaded</Badge>
          ) : (
            <Badge tone="warning">Repository not indexed · {ruleCount} rules loaded</Badge>
          )}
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
            </button>
          ))}
        </div>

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
              <span>{inputMode === 'diff' ? 'Unified diff' : 'Python snippet'}</span>
              <span className="editor__actions">
                <button type="button" className="button button--text" onClick={() => editDraft(SAMPLES[inputMode])}>
                  Load sample
                </button>
                <button type="button" className="button button--text" onClick={() => editDraft('')}>
                  Clear
                </button>
              </span>
            </div>
            <textarea
              className="editor__input"
              aria-label={inputMode === 'diff' ? 'Diff to check' : 'Code to check'}
              value={code}
              onChange={(event) => editDraft(event.target.value)}
              spellCheck={false}
              rows={inputMode === 'diff' ? 13 : 8}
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
          </div>
        )}

        <div className="panel__footer">
          <span className="hint">Checks {ruleCount} project rules. Other issues are not covered.</span>
          <button type="button" className="button button--primary" onClick={runCheck}>
            Run check
          </button>
        </div>
      </div>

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
    </div>
  );
}
