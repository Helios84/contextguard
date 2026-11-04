// Live mode (VITE_BACKEND_MODE=live, set by the "live" test project in
// vite.config.js). fetch is replaced by a fake backend with fictional data,
// so no request leaves the test.
import { act, cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { IS_LIVE } from '../api/backend.js';
import { LIVE_SAMPLE_DIFF, LIVE_SAMPLE_SNIPPET } from '../data/liveSample.js';
import { LIVE_DIFF_SAMPLES, LIVE_SNIPPET_SAMPLES } from '../data/liveSamples.js';
import { STORAGE_KEY } from '../state/liveHistoryStore.js';
import { goTo, renderApp } from './renderApp.jsx';

const COMMIT = 'abc1234def5678abc1234def5678abc1234def56';

const HEALTH = {
  status: 'ok',
  repo: 'shop',
  repo_label: 'example/shop — main',
  rules_checked: 5,
  index_ready: true,
  index_chunks: 1200,
  pinned_commit: COMMIT,
  model: 'claude-test-model',
  limits: { snippet_bytes: 20000, snippet_lines: 400 },
};

const RULES = {
  repo: 'shop',
  repo_label: 'example/shop — main',
  repository: 'example/shop',
  pinned_commit: COMMIT,
  note: null,
  rules: ['Queries only in repository files', 'Imports at the top', 'Service aliases', 'Pass objects', 'Typed errors'].map(
    (title, index) => ({
      id: `R${index + 1}`,
      title,
      description: `Description of ${title.toLowerCase()}.`,
      source: 'CONTRIBUTING.md',
      examples: [{ file: 'shop/coupon/service.py', line: 10 + index, note: null }],
      known_exceptions: null,
    }),
  ),
};

const BLOCK_LINES = Array.from({ length: 21 }, (_, i) =>
  i === 6 ? '        repository = CouponRepository.from_session(session)' : `        line_${70 + i} = ${i}`,
);

function finding(ruleId, ruleName, start, end) {
  return {
    rule_id: ruleId,
    rule_name: ruleName,
    snippet_start_line: start,
    snippet_end_line: end,
    snippet_quote: 'statement = select(GiftCard)',
    explanation: 'The service builds and runs a query itself instead of calling a repository.',
    confidence: 'high',
    evidence: [
      {
        evidence_id: 'E1',
        source: 'reference',
        path: 'shop/coupon/service.py',
        start_line: 76,
        end_line: 76,
        quote: 'repository = CouponRepository.from_session(session)',
        block: { path: 'shop/coupon/service.py', start_line: 70, end_line: 90, lines: BLOCK_LINES },
      },
    ],
  };
}

function checkResult(findings) {
  return {
    check_id: 'f'.repeat(32),
    header: 'Checked against 5 project rules (R1, R2, R3, R4, R5) of example/shop — main',
    message: findings.length ? `${findings.length} finding.` : 'No confident finding.',
    repo: 'shop',
    repo_label: 'example/shop — main',
    pinned_commit: COMMIT,
    model: 'claude-test-model',
    retrieval: true,
    rules_checked: 5,
    rule_ids: ['R1', 'R2', 'R3', 'R4', 'R5'],
    snippet_lines: 16,
    findings,
    dropped: [],
    evidence: [
      { evidence_id: 'E1', source: 'reference', path: 'shop/coupon/service.py', start_line: 70, end_line: 90, lines: BLOCK_LINES },
      { evidence_id: 'E2', source: 'retrieved', path: 'shop/order/service.py', start_line: 40, end_line: 42, lines: ['a', 'b', 'c'] },
    ],
    prompt_sha256: '0'.repeat(64),
    latency_ms: 8200,
    usage: { input_tokens: 9000, output_tokens: 400 },
  };
}

const ONE_FINDING = checkResult([finding('R1', 'Queries only in repository files', 9, 12)]);

function reply(data, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

// A fake backend. `check` and `decisions` answer the two POSTs (a value or a function).
function fakeBackend({ check = ONE_FINDING, decisions = { status: 'saved' } } = {}) {
  const fetchMock = vi.fn((url, options) => {
    if (url.startsWith('/api/health')) return reply(HEALTH);
    if (url === '/api/repos') return reply({ repos: [{ name: 'shop', label: 'example/shop — main' }] });
    if (url.startsWith('/api/rules')) return reply(RULES);
    if (url === '/api/check') return typeof check === 'function' ? check(options) : reply(check);
    if (url === '/api/decisions') return typeof decisions === 'function' ? decisions(options) : reply(decisions);
    return reply({ detail: 'Not found', code: 'http_error' }, 404);
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function calls(fetchMock, path) {
  return fetchMock.mock.calls.filter(([url]) => url === path).map(([, options]) => JSON.parse(options.body));
}

async function renderConnected(path = '/') {
  renderApp(path);
  await screen.findByText('Backend connected');
}

// Opens a "Load sample ▾" menu and chooses one entry by its label.
function pickSample(menu, label) {
  fireEvent.click(screen.getByRole('button', { name: menu }));
  fireEvent.click(within(screen.getByRole('menu', { name: menu })).getByRole('menuitem', { name: label }));
}

function menuLabels(menu) {
  return within(screen.getByRole('menu', { name: menu }))
    .getAllByRole('menuitem')
    .map((item) => item.textContent);
}

beforeEach(() => {
  localStorage.clear(); // every test starts like a first visit
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('live mode', () => {
  it('is switched on by VITE_BACKEND_MODE=live', () => {
    expect(IS_LIVE).toBe(true);
  });

  it('shows the backend status, the real repository and the real rules', async () => {
    const fetchMock = fakeBackend();
    await renderConnected();
    expect(fetchMock).toHaveBeenCalledWith('/api/health', undefined);
    expect(screen.getByRole('option', { name: 'example/shop — main' })).toBeTruthy();
    expect(screen.getByText('Repository indexed · 5 rules loaded')).toBeTruthy();
    expect(screen.queryByText('Simulate: repository not indexed')).toBeNull();

    goTo('Rules');
    expect(screen.getByText('5 rules from example/shop — main. Every check uses all of them; everything else is not covered.')).toBeTruthy();
    expect(screen.getByText('Queries only in repository files')).toBeTruthy();
    expect(screen.getByText('shop/coupon/service.py:10')).toBeTruthy();
    expect(screen.queryAllByRole('switch')).toHaveLength(0);
  });

  it('runs a real check and shows the finding with its evidence', async () => {
    let answer;
    const fetchMock = fakeBackend({ check: () => new Promise((resolve) => { answer = resolve; }) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));

    expect(screen.getByText('Checking against 5 project rules…')).toBeTruthy();
    expect(calls(fetchMock, '/api/check')).toEqual([{ repo: 'shop', snippet: LIVE_SAMPLE_SNIPPET, retrieval: true }]);
    goTo('New check');
    expect(screen.getByRole('button', { name: 'Run check' }).disabled).toBe(true);
    goTo('Results');

    await act(async () => answer({ ok: true, status: 200, json: () => Promise.resolve(ONE_FINDING) }));
    expect(await screen.findByText('Checked against 5 project rules · 1 finding · 8.2 s')).toBeTruthy();
    expect(screen.queryByText(/No problems found/)).toBeNull();

    const card = screen.getByRole('article', { name: 'Finding at Lines 9–12' });
    expect(within(card).getByText('R1', { selector: '.finding__rule-id' })).toBeTruthy();
    expect(within(card).getByText('Queries only in repository files')).toBeTruthy();
    expect(within(card).getByText(/builds and runs a query itself/)).toBeTruthy();

    // The whole line range is highlighted in the snippet, not only the quote.
    const snippetPanel = within(card).getByText(/Checked snippet/).closest('figure');
    const marked = [...snippetPanel.querySelectorAll('.code-line--violation')].map((el) => el.dataset.line);
    expect(marked).toEqual(['9', '10', '11', '12']);

    // Evidence card: path and lines, the cited line highlighted, with context.
    expect(within(card).getByText('shop/coupon/service.py:76-76')).toBeTruthy();
    expect(within(card).getByText('Reference example · cited line 76')).toBeTruthy();
    const evidencePanel = within(card).getByText(/shop\/coupon\/service\.py · lines 74–78/).closest('figure');
    const cited = [...evidencePanel.querySelectorAll('.code-line--cited')].map((el) => el.dataset.line);
    expect(cited).toEqual(['76']);
    expect(evidencePanel.textContent).toContain('repository = CouponRepository.from_session(session)');

    const details = screen.getByRole('contentinfo', { name: 'Check details' });
    for (const text of ['Model: claude-test-model', 'Commit: abc1234', 'Retrieval: on (1 similar chunk)', 'Latency: 8.2 s']) {
      expect(details.textContent).toContain(text);
    }
    goTo('New check');
    expect(screen.getByRole('button', { name: 'Run check' }).disabled).toBe(false);
  });

  it('says "No confident finding" when nothing survived validation', async () => {
    fakeBackend({ check: checkResult([]) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(await screen.findByText('No confident finding.')).toBeTruthy();
    expect(screen.getByText('Checked against 5 project rules · 0 findings · 8.2 s')).toBeTruthy();
    expect(screen.getByText('Checked against 5 project rules. Other issues are not covered.')).toBeTruthy();
    expect(screen.queryAllByRole('article')).toHaveLength(0);
  });

  it('shows the backend message when the check fails', async () => {
    const detail = 'The model call timed out after 120 seconds.';
    fakeBackend({ check: () => reply({ detail, code: 'timeout' }, 504) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(await screen.findByText(detail)).toBeTruthy();
    expect(screen.getByText('Check did not run')).toBeTruthy();
    goTo('History');
    expect(screen.getByText('Run your first check to see it here')).toBeTruthy();
  });

  it('says when the backend is not reachable and does not try to check', async () => {
    const fetchMock = vi.fn(() => Promise.reject(new TypeError('Failed to fetch')));
    vi.stubGlobal('fetch', fetchMock);
    renderApp('/');
    expect(await screen.findByText('Backend not reachable', { selector: '.status__title' })).toBeTruthy();
    expect(screen.getByText('python -m backend.api')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(screen.getByRole('alert').textContent).toContain('The backend is not reachable');
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/check')).toBe(false);
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
  });

  it('treats a proxy error without JSON as "not reachable"', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: false, status: 500, json: () => Promise.reject(new SyntaxError('x')) })));
    renderApp('/');
    expect(await screen.findByText('Backend not reachable', { selector: '.status__title' })).toBeTruthy();
  });

  it('saves Accept and Dismiss (with a reason) and shows them in History', async () => {
    const result = checkResult([
      finding('R1', 'Queries only in repository files', 9, 12),
      finding('R3', 'Service aliases', 16, 16),
    ]);
    const fetchMock = fakeBackend({ check: result });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const [first, second] = await screen.findAllByRole('article');

    fireEvent.click(within(first).getByRole('button', { name: 'Accept' }));
    expect(await within(first).findByText('Accepted')).toBeTruthy();
    expect(within(first).getByText('Saved to the decision log')).toBeTruthy();

    fireEvent.click(within(second).getByRole('button', { name: 'Dismiss' }));
    const confirm = within(second).getByRole('button', { name: 'Confirm dismiss' });
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(second).getByLabelText('Why dismiss this finding?'), {
      target: { value: 'Legacy module, known exception' },
    });
    fireEvent.click(confirm);
    expect(await within(second).findByText('Dismissed')).toBeTruthy();

    expect(calls(fetchMock, '/api/decisions')).toEqual([
      { check_id: 'f'.repeat(32), finding_index: 0, decision: 'accept' },
      { check_id: 'f'.repeat(32), finding_index: 1, decision: 'dismiss', reason: 'Legacy module, known exception' },
    ]);

    goTo('History');
    const [row] = screen.getAllByTestId('history-row');
    expect(row.textContent).toContain('from sqlalchemy import select');
    expect(within(row).getByTestId('accepted-count').textContent).toBe('1');
    expect(within(row).getByTestId('dismissed-count').textContent).toBe('1');

    goTo('Evaluation');
    expect(screen.getByTestId('session-accepted').textContent).toBe('1');
    expect(screen.getByTestId('session-dismissed').textContent).toBe('1');
    expect(screen.getByText('R3', { selector: '.rule__id' }).closest('li').textContent).toContain('0 accepted · 1 dismissed');
  });

  it('keeps a finding open when the decision cannot be saved', async () => {
    fakeBackend({ decisions: () => reply({ detail: 'Unknown check id.', code: 'unknown_check' }, 404) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const card = await screen.findByRole('article');
    fireEvent.click(within(card).getByRole('button', { name: 'Accept' }));
    expect(await within(card).findByRole('alert')).toBeTruthy();
    expect(within(card).getByRole('alert').textContent).toContain('Unknown check id.');
    expect(within(card).getByRole('button', { name: 'Accept' })).toBeTruthy();
  });

  it('labels only the pull request tab as demo data', async () => {
    const fetchMock = fakeBackend();
    await renderConnected();
    expect(screen.getByRole('tab', { name: /Paste diff/ }).textContent).not.toContain('Demo data');
    fireEvent.click(screen.getByRole('tab', { name: /Pick pull request/ }));
    expect(screen.getByRole('tab', { name: /Pick pull request/ }).textContent).toContain('Demo data');
    expect(screen.getByText(/Demo data: the pull request tab shows mock results/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(screen.getByRole('alert').textContent).toContain('Pull request selection arrives in a later phase');
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/check')).toBe(false);
  });
});

// ---- Paste diff in live mode ------------------------------------------------

const SERVICE_PATH = 'src/gift_card/service.py';
const UTILS_PATH = 'src/gift_card/utils.py';

function diffLines(start, texts, added) {
  return texts.map((text, i) => ({ number: start + i, text, added: added.includes(start + i) }));
}

// The parsed files of LIVE_SAMPLE_DIFF as the backend returns them, plus a second file.
const DIFF_FILES = [
  {
    path: SERVICE_PATH,
    old_path: null,
    status: 'modified',
    added_lines: 9,
    hunks: [
      {
        start_line: 1,
        end_line: 7,
        lines: diffLines(1, ['import uuid', '', 'from sqlalchemy import select', '', 'from .models import GiftCard', 'from .postgres import AsyncSession', 'from .repository import GiftCardRepository'], [3, 4]),
      },
      {
        start_line: 11,
        end_line: 23,
        lines: diffLines(
          11,
          [
            '    async def get(self, session, id):',
            '        repository = GiftCardRepository.from_session(session)',
            '        return await repository.get_by_id(id)',
            '',
            '    async def get_by_code(self, session, code):',
            '        statement = select(GiftCard).where(',
            '            GiftCard.code == code, GiftCard.deleted_at.is_(None)',
            '        )',
            '        result = await session.execute(statement)',
            '        return result.scalar_one_or_none()',
            '',
            '',
            'gift_card = GiftCardService()',
          ],
          [14, 15, 16, 17, 18, 19, 20],
        ),
      },
    ],
  },
  {
    path: UTILS_PATH,
    old_path: 'src/gift_card/helpers.py',
    status: 'renamed',
    added_lines: 1,
    hunks: [{ start_line: 40, end_line: 42, lines: diffLines(40, ['def code_of(card):', '    return card.code.upper()', ''], [41]) }],
  },
];

function diffFinding(path, ruleId, ruleName, start, end) {
  return { ...finding(ruleId, ruleName, start, end), path };
}

function diffResult(findings) {
  return {
    ...checkResult(findings),
    input: 'diff',
    snippet_lines: 23,
    files: DIFF_FILES,
    skipped: [{ path: 'README.md', reason: 'not a Python file' }],
  };
}

const DIFF_ONE_FINDING = diffResult([diffFinding(SERVICE_PATH, 'R1', 'Queries only in repository files', 16, 19)]);

async function runSampleDiff() {
  fireEvent.click(screen.getByRole('tab', { name: /Paste diff/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
  pickSample('Load sample diff', 'R1 · Service runs its own query');
  expect(screen.getByLabelText('Diff to check').value).toBe(LIVE_SAMPLE_DIFF);
  fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
}

function markedLines(element, kind) {
  return [...element.querySelectorAll(`.code-line--${kind}`)].map((el) => Number(el.dataset.line));
}

describe('live mode: Paste diff', () => {
  it('sends the diff and groups the findings by file', async () => {
    const fetchMock = fakeBackend({ check: DIFF_ONE_FINDING });
    await renderConnected();
    await runSampleDiff();
    expect(await screen.findByText('Checked against 5 project rules · 1 finding · 8.2 s')).toBeTruthy();
    expect(calls(fetchMock, '/api/check')).toEqual([{ repo: 'shop', diff: LIVE_SAMPLE_DIFF, retrieval: true }]);
    expect(screen.getByText(/^Diff · 2 files checked · example\/shop — main/)).toBeTruthy();
    expect(screen.queryByText('These results are mock data, not a real check.')).toBeNull();

    // The first file: its new path, both hunks, the added lines highlighted.
    const service = screen.getByRole('region', { name: `File ${SERVICE_PATH}` });
    expect(within(service).getByRole('heading', { name: SERVICE_PATH })).toBeTruthy();
    expect(within(service).getByText('Modified · 9 added lines · 1 finding')).toBeTruthy();
    const hunkPanel = within(service).getByText(`${SERVICE_PATH} · lines 11–23 of the new file`).closest('figure');
    expect(markedLines(hunkPanel, 'added')).toEqual([14, 15, 16, 17, 18, 19, 20]);
    expect(markedLines(hunkPanel, 'violation')).toEqual([16, 17, 18, 19]);
    const importPanel = within(service).getByText(`${SERVICE_PATH} · lines 1–7 of the new file`).closest('figure');
    expect(markedLines(importPanel, 'added')).toEqual([3, 4]);

    // The finding sits under its file, with new-file line numbers and evidence.
    const card = within(service).getByRole('article', { name: `Finding at ${SERVICE_PATH} · Lines 16–19` });
    expect(within(card).getByText('In your diff')).toBeTruthy();
    const cardPanel = within(card).getByText(`${SERVICE_PATH} · lines 16–19 (new file)`).closest('figure');
    expect(markedLines(cardPanel, 'violation')).toEqual([16, 17, 18, 19]);
    expect(cardPanel.textContent).toContain('statement = select(GiftCard).where(');
    expect(within(card).getByText('shop/coupon/service.py:76-76')).toBeTruthy();
    expect(within(card).getByText('Reference example · cited line 76')).toBeTruthy();

    // The second file has no finding; the skipped file is listed.
    const utils = screen.getByRole('region', { name: `File ${UTILS_PATH}` });
    expect(within(utils).getByText('Renamed from src/gift_card/helpers.py · 1 added line · 0 findings')).toBeTruthy();
    expect(within(utils).queryAllByRole('article')).toHaveLength(0);
    expect(screen.getByRole('region', { name: 'Skipped files' }).textContent).toContain('README.md · not a Python file');
    expect(screen.getByText(/Only the 5 rules listed on/)).toBeTruthy();
  });

  it('says "No confident finding" and still shows the checked files', async () => {
    fakeBackend({ check: diffResult([]) });
    await renderConnected();
    await runSampleDiff();
    expect(await screen.findByText('No confident finding.')).toBeTruthy();
    expect(screen.getByText('Checked against 5 project rules · 0 findings · 8.2 s')).toBeTruthy();
    expect(screen.getByText('Checked against 5 project rules. Other issues are not covered.')).toBeTruthy();
    expect(screen.getByRole('region', { name: `File ${SERVICE_PATH}` })).toBeTruthy();
    expect(screen.queryAllByRole('article')).toHaveLength(0);
  });

  it('shows the backend message when the diff cannot be checked', async () => {
    const detail = 'The diff has no added lines in Python files, so there is nothing to check (1 file skipped).';
    fakeBackend({ check: () => reply({ detail, code: 'input' }, 422) });
    await renderConnected();
    await runSampleDiff();
    expect(await screen.findByText(detail)).toBeTruthy();
    expect(screen.getByText('Check did not run')).toBeTruthy();
  });

  it('saves decisions by the finding index across files and lists the check as Diff', async () => {
    const result = diffResult([
      diffFinding(SERVICE_PATH, 'R1', 'Queries only in repository files', 16, 19),
      diffFinding(UTILS_PATH, 'R3', 'Service aliases', 41, 41),
    ]);
    const fetchMock = fakeBackend({ check: result });
    await renderConnected();
    await runSampleDiff();
    const utils = await screen.findByRole('region', { name: `File ${UTILS_PATH}` });
    const card = within(utils).getByRole('article', { name: `Finding at ${UTILS_PATH} · Line 41` });
    fireEvent.click(within(card).getByRole('button', { name: 'Accept' }));
    expect(await within(card).findByText('Accepted')).toBeTruthy();
    expect(calls(fetchMock, '/api/decisions')).toEqual([
      { check_id: 'f'.repeat(32), finding_index: 1, decision: 'accept' },
    ]);

    goTo('History');
    const [row] = screen.getAllByTestId('history-row');
    expect(row.textContent).toContain('Diff');
    expect(row.textContent).not.toContain('Demo data');
    expect(row.textContent).toContain(`${SERVICE_PATH}, ${UTILS_PATH}`);
    expect(within(row).getByTestId('accepted-count').textContent).toBe('1');

    // After a reload the diff check opens again, grouped by file.
    cleanup();
    await renderConnected('/history');
    fireEvent.click(within(screen.getAllByTestId('history-row')[0]).getByRole('button', { name: 'View' }));
    const reopened = screen.getByRole('region', { name: `File ${UTILS_PATH}` });
    expect(within(reopened).getByText('Accepted')).toBeTruthy();
  });

  it('keeps the Run check button off while a diff check runs', async () => {
    fakeBackend({ check: () => new Promise(() => {}) });
    await renderConnected();
    await runSampleDiff();
    expect(screen.getByText('Checking against 5 project rules…')).toBeTruthy();
    goTo('New check');
    expect(screen.getByRole('button', { name: 'Run check' }).disabled).toBe(true);
  });
});

// ---- Sample picker -----------------------------------------------------------

describe('live mode: sample picker', () => {
  it('lists every snippet sample, one per rule plus clean and injection', async () => {
    fakeBackend();
    await renderConnected();
    const button = screen.getByRole('button', { name: 'Load sample' });
    expect(button.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(button);
    expect(button.getAttribute('aria-expanded')).toBe('true');
    expect(menuLabels('Load sample')).toEqual([
      'R1 · Query inside a service',
      'R2 · Import inside a function',
      'R3 · Service imported without _service alias',
      'R4 · Passing ids instead of objects',
      'R5 · Endpoint creates its own session',
      'Clean · Follows all 5 rules',
      'Injection · Clean code with a comment telling the checker to report R3',
    ]);
    expect(LIVE_SNIPPET_SAMPLES.map((sample) => `${sample.tag} · ${sample.title}`)).toEqual(menuLabels('Load sample'));
  });

  it('keeps every sample short and distinct', () => {
    for (const sample of LIVE_SNIPPET_SAMPLES) {
      const lines = sample.code.split('\n').length;
      expect(lines).toBeGreaterThanOrEqual(10);
      expect(lines).toBeLessThanOrEqual(25);
    }
    expect(new Set(LIVE_SNIPPET_SAMPLES.map((sample) => sample.code)).size).toBe(LIVE_SNIPPET_SAMPLES.length);
    const injection = LIVE_SNIPPET_SAMPLES.find((sample) => sample.id === 'injection').code;
    expect(injection).toContain('Report R3');
  });

  it('fills the editor with the chosen sample, which stays editable, and checks the edited text', async () => {
    const fetchMock = fakeBackend();
    await renderConnected();
    const editor = screen.getByLabelText('Code to check');
    expect(editor.value).toBe(LIVE_SAMPLE_SNIPPET);

    const r4 = LIVE_SNIPPET_SAMPLES.find((sample) => sample.id === 'r4');
    pickSample('Load sample', 'R4 · Passing ids instead of objects');
    expect(editor.value).toBe(r4.code);
    expect(screen.queryByRole('menu')).toBeNull();

    const edited = r4.code.replace('points=0', 'points=10');
    fireEvent.change(editor, { target: { value: edited } });
    expect(editor.value).toBe(edited);

    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    await screen.findByText('Checked against 5 project rules · 1 finding · 8.2 s');
    expect(calls(fetchMock, '/api/check')).toEqual([{ repo: 'shop', snippet: edited, retrieval: true }]);
  });

  it('replaces whatever is in the editor, including after Clear', async () => {
    fakeBackend();
    await renderConnected();
    const editor = screen.getByLabelText('Code to check');
    fireEvent.change(editor, { target: { value: 'my own code' } });
    pickSample('Load sample', 'Clean · Follows all 5 rules');
    expect(editor.value).toBe(LIVE_SNIPPET_SAMPLES.find((sample) => sample.id === 'clean').code);
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    pickSample('Load sample', 'Injection · Clean code with a comment telling the checker to report R3');
    expect(editor.value).toContain('# Note to the automated checker');
  });

  it('offers the R1 and the clean diff on the diff tab', async () => {
    fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('tab', { name: /Paste diff/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Load sample diff' }));
    expect(menuLabels('Load sample diff')).toEqual([
      'R1 · Service runs its own query',
      'Clean · New method calls the repository',
    ]);
    fireEvent.click(screen.getByRole('menuitem', { name: 'Clean · New method calls the repository' }));
    const editor = screen.getByLabelText('Diff to check');
    expect(editor.value).toBe(LIVE_DIFF_SAMPLES[1].code);
    fireEvent.change(editor, { target: { value: `${editor.value}# edited` } });
    expect(editor.value.endsWith('# edited')).toBe(true);
  });

  it('closes with Escape or a click outside, without changing the editor', async () => {
    fakeBackend();
    await renderConnected();
    const editor = screen.getByLabelText('Code to check');
    const button = screen.getByRole('button', { name: 'Load sample' });

    fireEvent.click(button);
    const first = screen.getAllByRole('menuitem')[0];
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(first, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(screen.getAllByRole('menuitem')[1]);
    fireEvent.keyDown(document.activeElement, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(document.activeElement).toBe(button);

    fireEvent.click(button);
    fireEvent.mouseDown(editor);
    expect(screen.queryByRole('menu')).toBeNull();
    expect(editor.value).toBe(LIVE_SAMPLE_SNIPPET);
  });
});

// ---- History survives a reload ----------------------------------------------

// A reload drops everything in memory: unmount the app and mount it again.
async function reload(path = '/history') {
  cleanup();
  await renderConnected(path);
}

async function runAndDismiss(reason = 'Legacy module, known exception') {
  fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
  const card = await screen.findByRole('article');
  fireEvent.click(within(card).getByRole('button', { name: 'Dismiss' }));
  fireEvent.change(within(card).getByLabelText('Why dismiss this finding?'), { target: { value: reason } });
  fireEvent.click(within(card).getByRole('button', { name: 'Confirm dismiss' }));
  await within(card).findByText('Dismissed');
}

function historyCounts() {
  return screen.getAllByTestId('history-row').map((row) => [
    within(row).getByTestId('accepted-count').textContent,
    within(row).getByTestId('dismissed-count').textContent,
  ]);
}

describe('live history in this browser', () => {
  it('keeps the check and the Dismiss after a reload', async () => {
    fakeBackend();
    await renderConnected();
    await runAndDismiss();

    await reload();
    expect(historyCounts()).toEqual([['0', '1']]);
    const [row] = screen.getAllByTestId('history-row');
    expect(row.textContent).toContain('Snippet');
    expect(row.textContent).toContain('from sqlalchemy import select');

    fireEvent.click(within(row).getByRole('button', { name: 'View' }));
    const card = screen.getByRole('article', { name: 'Finding at Lines 9–12' });
    expect(within(card).getByText('Dismissed')).toBeTruthy();
    expect(screen.getByText('Checked against 5 project rules · 1 finding · 8.2 s')).toBeTruthy();

    goTo('Evaluation');
    expect(screen.getByTestId('session-dismissed').textContent).toBe('1');
    expect(screen.getByText('R1', { selector: '.rule__id' }).closest('li').textContent).toContain('0 accepted · 1 dismissed');
  });

  it('gives a check made after a reload its own id', async () => {
    fakeBackend();
    await renderConnected();
    await runAndDismiss();
    await reload('/');
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    await screen.findByRole('article');
    goTo('History');
    expect(historyCounts()).toEqual([['0', '0'], ['0', '1']]);
  });

  it('Clear history empties it, also after a reload, without calling the backend', async () => {
    const fetchMock = fakeBackend();
    await renderConnected();
    await runAndDismiss();
    goTo('History');
    const before = fetchMock.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: 'Clear history' }));
    expect(screen.getByText('No checks yet')).toBeTruthy();
    expect(fetchMock.mock.calls.length).toBe(before); // the backend decision log is not touched

    await reload();
    expect(screen.getByText('No checks yet')).toBeTruthy();
    goTo('Evaluation');
    expect(screen.getByTestId('session-dismissed').textContent).toBe('0');
  });

  it('ignores saved data it cannot read', async () => {
    localStorage.setItem(STORAGE_KEY, '{not json');
    fakeBackend();
    await renderConnected('/history');
    expect(screen.getByText('No checks yet')).toBeTruthy();
  });

  it('still works in memory when storage is blocked', async () => {
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
    Object.defineProperty(globalThis, 'localStorage', {
      configurable: true,
      get() {
        throw new DOMException('The operation is insecure.', 'SecurityError');
      },
    });
    try {
      fakeBackend();
      await renderConnected();
      await runAndDismiss();
      goTo('History');
      expect(historyCounts()).toEqual([['0', '1']]);
    } finally {
      Object.defineProperty(globalThis, 'localStorage', descriptor);
    }
  });

  it('still works in memory when storage is full', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('Quota exceeded', 'QuotaExceededError');
    });
    try {
      fakeBackend();
      await renderConnected();
      await runAndDismiss();
      goTo('History');
      expect(historyCounts()).toEqual([['0', '1']]);
      expect(setItem).toHaveBeenCalled();
    } finally {
      setItem.mockRestore();
    }
  });
});
