// Live mode (VITE_BACKEND_MODE=live, set by the "live" test project in
// vite.config.js). fetch is replaced by a fake backend with fictional data,
// so no request leaves the test.
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { IS_LIVE } from '../api/backend.js';
import { LIVE_SAMPLE_DIFF, LIVE_SAMPLE_SNIPPET } from '../data/liveSample.js';
import { LIVE_DIFF_SAMPLES, LIVE_SNIPPET_SAMPLES } from '../data/liveSamples.js';
import { STALE_MESSAGE } from '../components/LiveFindingCard.jsx';
import { STORAGE_KEY } from '../state/liveHistoryStore.js';
import { formatTime } from '../utils/format.js';
import { goTo, renderApp } from './renderApp.jsx';

const COMMIT = 'abc1234def5678abc1234def5678abc1234def56';
const SESSION = 'a'.repeat(32);
const REPO_URL = 'https://github.com/example/shop';

const HEALTH = {
  status: 'ok',
  repo: 'shop',
  repo_label: 'example/shop — main',
  repo_url: REPO_URL,
  rules_checked: 5,
  index_ready: true,
  index_chunks: 1200,
  pinned_commit: COMMIT,
  model: 'claude-test-model',
  limits: { snippet_bytes: 20000, snippet_lines: 400 },
  session: SESSION,
};

const TIMINGS = { input: 31, retrieval: 48, filter: 1, references: 3, prompt: 2, model: 8200, validation: 0, total: 8290 };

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
    backend_session: SESSION,
    header: 'Checked against 5 project rules (R1, R2, R3, R4, R5) of example/shop — main',
    message: findings.length ? `${findings.length} finding.` : 'No confident finding.',
    repo: 'shop',
    repo_label: 'example/shop — main',
    repo_url: REPO_URL,
    pinned_commit: COMMIT,
    model: 'claude-test-model',
    retrieval: true,
    rules_checked: 5,
    rule_ids: ['R1', 'R2', 'R3', 'R4', 'R5'],
    snippet_lines: 16,
    findings,
    dropped: [],
    evidence: [
      { evidence_id: 'E1', source: 'reference', path: 'shop/coupon/service.py', start_line: 70, end_line: 90, lines: BLOCK_LINES, rule_ids: ['R1'] },
      {
        evidence_id: 'E2', source: 'retrieved', path: 'shop/order/service.py', start_line: 40, end_line: 42,
        lines: ['a', 'b', 'c'], rule_ids: [], name: 'list_orders', kind: 'method', rank: 2, score: 0.81,
      },
    ],
    evidence_filtered: [
      {
        path: 'shop/legacy/service.py', start_line: 4, end_line: 9, name: 'find_coupon', kind: 'method',
        rank: 1, score: 0.9, matches: [{ rule_id: 'R1', line: 5 }],
      },
    ],
    retrieval_candidates: 30,
    prompt_sha256: '0'.repeat(64),
    latency_ms: 8200,
    usage: { input_tokens: 9000, output_tokens: 400 },
    timings_ms: TIMINGS,
  };
}

const ONE_FINDING = checkResult([finding('R1', 'Queries only in repository files', 9, 12)]);

function reply(data, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

// A fake backend. `check` and `decisions` answer the two POSTs, `pulls` and `pull`
// the two pull request reads (each a value or a function).
function fakeBackend({
  check = ONE_FINDING,
  decisions = { status: 'saved' },
  health = HEALTH,
  pulls = () => reply(PULLS),
  pull = (number) => reply(prPreview(number)),
} = {}) {
  const fetchMock = vi.fn((url, options) => {
    if (url.startsWith('/api/health')) return reply(health);
    if (url === '/api/repos') return reply({ repos: [{ name: 'shop', label: 'example/shop — main' }] });
    if (url.startsWith('/api/rules')) return reply(RULES);
    if (url === '/api/github/pulls?repo=shop') return typeof pulls === 'function' ? pulls() : reply(pulls);
    const picked = /^\/api\/github\/pulls\/(\d+)\?repo=shop$/.exec(url);
    if (picked) return pull(Number(picked[1]));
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
    expect(await screen.findByText('1 violation · R1')).toBeTruthy();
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
    expect(within(card).getByText('shop/coupon/service.py:76')).toBeTruthy();
    expect(within(card).getByText('Reference example (rules.json) · cited line 76')).toBeTruthy();
    const evidencePanel = within(card).getByText(/shop\/coupon\/service\.py · lines 74–78/).closest('figure');
    const cited = [...evidencePanel.querySelectorAll('.code-line--cited')].map((el) => el.dataset.line);
    expect(cited).toEqual(['76']);
    expect(evidencePanel.textContent).toContain('repository = CouponRepository.from_session(session)');

    // Model time is never shown as the total.
    const summary = screen.getByRole('region', { name: 'Check summary' });
    expect(summary.textContent).toContain('Total time8.3 s');
    expect(summary.textContent).toContain('Model time8.2 s');
    expect(screen.queryByText(/Latency/)).toBeNull();
    goTo('New check');
    expect(screen.getByRole('button', { name: 'Run check' }).disabled).toBe(false);
  });

  it('says "No confident finding" when nothing survived validation', async () => {
    fakeBackend({ check: checkResult([]) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(await screen.findByText('No confident finding.')).toBeTruthy();
    const summary = screen.getByRole('region', { name: 'Check summary' });
    expect(within(summary).getByText('No confident finding')).toBeTruthy();
    expect(summary.textContent).toContain('5 of 5 rules checked');
    expect(screen.getByText('Checked against 5 project rules. Other issues are not covered.')).toBeTruthy();
    expect(screen.queryAllByRole('article')).toHaveLength(0);

    // The verdict comes first; the checked code is below it, collapsed.
    const full = screen.getByText(/^Show full snippet/).closest('details');
    expect(full.open).toBe(false);
    expect(summary.compareDocumentPosition(full) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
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

    // Dismiss offers preset reasons; "Other" opens a text field.
    fireEvent.click(within(second).getByRole('button', { name: 'Dismiss' }));
    const reasons = within(second).getByRole('group', { name: 'Why dismiss this finding?' });
    expect(within(reasons).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'Known exception', 'Legacy code', 'Wrong rule', 'Other', 'Cancel',
    ]);
    fireEvent.click(within(reasons).getByRole('button', { name: 'Other' }));
    const confirm = within(second).getByRole('button', { name: 'Confirm dismiss' });
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(second).getByLabelText('Why dismiss this finding?'), {
      target: { value: 'Legacy module, known exception' },
    });
    fireEvent.click(confirm);
    expect(await within(second).findByText('Dismissed: Legacy module, known exception')).toBeTruthy();
    expect(second.className).toContain('finding--dismissed');

    expect(calls(fetchMock, '/api/decisions')).toEqual([
      { check_id: 'f'.repeat(32), finding_index: 0, decision: 'accept' },
      { check_id: 'f'.repeat(32), finding_index: 1, decision: 'dismiss', reason: 'Legacy module, known exception' },
    ]);

    goTo('History');
    const [row] = screen.getAllByTestId('history-row');
    expect(row.textContent).toContain('Snippet · GiftCardService');
    expect(row.textContent).toContain('R1 ×1');
    expect(row.textContent).toContain('R3 ×1');
    expect(within(row).getByTestId('accepted-count').textContent).toBe('1');
    expect(within(row).getByTestId('dismissed-count').textContent).toBe('1');

    goTo('Evaluation');
    expect(screen.getByTestId('session-accepted').textContent).toBe('1');
    expect(screen.getByTestId('session-dismissed').textContent).toBe('1');
    expect(screen.getByText('R3', { selector: '.rule__id' }).closest('li').textContent).toContain('0 accepted · 1 dismissed');
  });

  it('keeps a finding open when the decision cannot be saved', async () => {
    fakeBackend({ decisions: () => reply({ detail: 'The decision log is not writable.', code: 'unavailable' }, 503) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const card = await screen.findByRole('article');
    fireEvent.click(within(card).getByRole('button', { name: 'Accept' }));
    expect(await within(card).findByRole('alert')).toBeTruthy();
    expect(within(card).getByRole('alert').textContent).toContain('The decision log is not writable.');
    expect(within(card).getByRole('button', { name: 'Accept' })).toBeTruthy();
  });

  it('says the check is from an earlier backend session instead of failing with 404', async () => {
    fakeBackend({ decisions: () => reply({ detail: 'Unknown check id.', code: 'unknown_check' }, 404) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const card = await screen.findByRole('article');
    fireEvent.click(within(card).getByRole('button', { name: 'Accept' }));
    expect(await within(card).findByText(STALE_MESSAGE)).toBeTruthy();
    expect(within(card).queryByRole('alert')).toBeNull();
    expect(within(card).queryByRole('button', { name: 'Accept' })).toBeNull();
    expect(within(card).queryByRole('button', { name: 'Dismiss' })).toBeNull();
  });

  it('can undo a decision; the undo is sent to the decision log too', async () => {
    const fetchMock = fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const card = await screen.findByRole('article');
    fireEvent.click(within(card).getByRole('button', { name: 'Dismiss' }));
    fireEvent.click(within(card).getByRole('button', { name: 'Known exception' }));
    expect(await within(card).findByText('Dismissed: Known exception')).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: 'Undo' }));
    expect(await within(card).findByRole('button', { name: 'Accept' })).toBeTruthy();
    expect(card.className).not.toContain('finding--dismissed');
    expect(calls(fetchMock, '/api/decisions')).toEqual([
      { check_id: 'f'.repeat(32), finding_index: 0, decision: 'dismiss', reason: 'Known exception' },
      { check_id: 'f'.repeat(32), finding_index: 0, decision: 'undo' },
    ]);
  });

  it('no tab is labelled as demo data any more', async () => {
    fakeBackend();
    await renderConnected();
    for (const name of [/Paste snippet/, /Paste diff/, /Pick pull request/]) {
      expect(screen.getByRole('tab', { name }).textContent).not.toMatch(/Demo|Live mode/);
    }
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
    expect(await screen.findByText('1 violation · R1')).toBeTruthy();
    expect(calls(fetchMock, '/api/check')).toEqual([{ repo: 'shop', diff: LIVE_SAMPLE_DIFF, retrieval: true }]);
    expect(screen.getByText(/^Diff · 2 files checked · example\/shop — main/)).toBeTruthy();
    expect(screen.queryByText('These results are mock data, not a real check.')).toBeNull();

    // The first file: its new path; the hunk with the finding is shown whole in the
    // card, with a neutral "+" on added lines; the hunk without findings is collapsed.
    const service = screen.getByRole('region', { name: `File ${SERVICE_PATH}` });
    expect(within(service).getByRole('heading', { name: SERVICE_PATH })).toBeTruthy();
    expect(within(service).getByText('Modified · 9 added lines · 1 finding')).toBeTruthy();
    const card = within(service).getByRole('article', { name: `Finding at ${SERVICE_PATH} · Lines 16–19` });
    expect(within(card).getByText(`Your diff · ${SERVICE_PATH} · lines 16–19`)).toBeTruthy();
    const hunkPanel = within(card).getByText(`${SERVICE_PATH} · lines 11–23 of the new file`).closest('figure');
    expect(markedLines(hunkPanel, 'added')).toEqual([14, 15, 16, 17, 18, 19, 20]);
    expect(markedLines(hunkPanel, 'violation')).toEqual([16, 17, 18, 19]);
    expect(hunkPanel.querySelector('[data-line="14"] .code-line__sign').textContent).toBe('+');
    expect(hunkPanel.textContent).toContain('statement = select(GiftCard).where(');
    const importHunk = within(service).getByText(/^Lines 1–7 of the new file · no findings/).closest('details');
    expect(importHunk.open).toBe(false);
    const importPanel = within(importHunk).getByText(`${SERVICE_PATH} · lines 1–7 of the new file`).closest('figure');
    expect(markedLines(importPanel, 'added')).toEqual([3, 4]);
    expect(within(card).getByText('shop/coupon/service.py:76')).toBeTruthy();
    expect(within(card).getByText('Reference example (rules.json) · cited line 76')).toBeTruthy();
    expect(screen.getByRole('list', { name: 'Colour key' }).textContent).toContain('Line added by the diff');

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
    expect(within(screen.getByRole('region', { name: 'Check summary' })).getByText('No confident finding')).toBeTruthy();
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
    await screen.findByText('1 violation · R1');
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

async function runAndDismiss(reason = 'Legacy code') {
  fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
  const card = await screen.findByRole('article');
  fireEvent.click(within(card).getByRole('button', { name: 'Dismiss' }));
  fireEvent.click(within(card).getByRole('button', { name: reason }));
  await within(card).findByText(`Dismissed: ${reason}`);
}

// [accepted, dismissed] per History row; a tag is shown only when its count is not 0.
function historyCounts() {
  return screen.getAllByTestId('history-row').map((row) => [
    within(row).queryByTestId('accepted-count')?.textContent ?? '0',
    within(row).queryByTestId('dismissed-count')?.textContent ?? '0',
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
    expect(row.textContent).toContain('Snippet · GiftCardService');

    fireEvent.click(within(row).getByRole('button', { name: 'View' }));
    const card = screen.getByRole('article', { name: 'Finding at Lines 9–12' });
    expect(within(card).getByText('Dismissed: Legacy code')).toBeTruthy();
    expect(screen.getByText('1 violation · R1')).toBeTruthy();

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

// ---- Stage 8: results page, progress, history and the editor -------------------

function stubClipboard() {
  const writeText = vi.fn(() => Promise.resolve());
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  return writeText;
}

afterEach(() => {
  delete navigator.clipboard;
});

describe('live mode: results page', () => {
  it('puts a summary bar first: verdict, rules checked, both times, tokens, estimated cost, dropped', async () => {
    fakeBackend({ check: { ...ONE_FINDING, model: 'claude-sonnet-5-5' } });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const summary = await screen.findByRole('region', { name: 'Check summary' });
    expect(within(summary).getByText('1 violation · R1')).toBeTruthy();
    for (const text of [
      '5 of 5 rules checked',
      'Total time8.3 s',
      'Model time8.2 s',
      'Tokens in / out9,000 / 400',
      // 9,000 × $2 + 400 × $10 per million tokens (the claude-sonnet-5-5 price in prices.json)
      'Cost≈ $0.0220 est.',
      'Dropped by validation0',
    ]) {
      expect(summary.textContent).toContain(text);
    }
    // The summary bar comes before any finding; the old details footer is gone.
    const card = screen.getByRole('article');
    expect(summary.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole('contentinfo', { name: 'Check details' })).toBeNull();
  });

  it('shows no cost when no price is known for the model', async () => {
    fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const summary = await screen.findByRole('region', { name: 'Check summary' });
    expect(summary.textContent).toContain('Cost—');
  });

  it('offers Copy link and Re-run in the summary bar; Re-run sends nothing by itself', async () => {
    const writeText = stubClipboard();
    const fetchMock = fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const summary = await screen.findByRole('region', { name: 'Check summary' });

    fireEvent.click(within(summary).getByRole('button', { name: 'Copy link' }));
    await screen.findByRole('status');
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/results/check-1`);

    fireEvent.click(within(summary).getByRole('button', { name: 'Re-run' }));
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
    expect(screen.getByLabelText('Code to check').value).toBe(LIVE_SAMPLE_SNIPPET);
    expect(calls(fetchMock, '/api/check')).toHaveLength(1);
  });

  it('shows a finding as the rule, why, then your code next to how the project does it', async () => {
    const writeText = stubClipboard();
    fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const card = await screen.findByRole('article', { name: 'Finding at Lines 9–12' });

    expect(within(card).getByRole('heading', { level: 3 }).textContent).toBe('R1·Queries only in repository files');
    expect(within(card).getByText('Why:')).toBeTruthy();
    const yours = within(card).getByRole('region', { name: 'Your code' });
    const theirs = within(card).getByRole('region', { name: 'How Shop does it' });
    expect(within(yours).getByText('Your code · lines 9–12')).toBeTruthy();
    expect(within(theirs).getByText('How Shop does it · shop/coupon/service.py:76')).toBeTruthy();
    expect(markedLines(yours, 'violation')).toEqual([9, 10, 11, 12]);
    expect(markedLines(theirs, 'cited')).toEqual([76]);
    // The two sides sit in one grid: two columns from 1100 px (styles.css), one below.
    expect(yours.parentElement).toBe(theirs.parentElement);
    expect(yours.parentElement.className).toBe('finding__compare');

    // The evidence path links to the file at the pinned commit; the app never fetches it.
    const link = within(theirs).getByRole('link', { name: 'shop/coupon/service.py:76' });
    expect(link.getAttribute('href')).toBe(`${REPO_URL}/blob/${COMMIT}/shop/coupon/service.py#L76`);
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toContain('noopener');
    fireEvent.click(within(theirs).getByRole('button', { name: 'Copy path shop/coupon/service.py' }));
    expect(writeText).toHaveBeenCalledWith('shop/coupon/service.py');

    // The full snippet is not repeated above the finding: it is collapsed below it.
    const full = screen.getByText(/^Show full snippet \(\d+ lines\)$/).closest('details');
    expect(full.open).toBe(false);
    expect(card.compareDocumentPosition(full) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('"What Claude saw" lists every block sent, cited or not, and what the quality filter left out', async () => {
    fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const saw = await screen.findByRole('group', { name: 'What Claude saw' });
    expect(saw.open).toBe(false);
    expect(saw.textContent).toContain('2 code blocks · 1 cited · 1 left out by the quality filter');

    const references = within(saw).getByRole('region', { name: 'Reference examples' });
    const reference = within(references).getByTestId('saw-block');
    expect(reference.textContent).toContain('E1');
    expect(reference.textContent).toContain('example for R1');
    expect(within(reference).getByText('cited')).toBeTruthy();
    expect(within(reference).getByRole('link', { name: 'shop/coupon/service.py:70–90' }).getAttribute('href')).toBe(
      `${REPO_URL}/blob/${COMMIT}/shop/coupon/service.py#L70-L90`,
    );

    const retrieved = within(saw).getByRole('region', { name: 'Retrieved by search' });
    expect(retrieved.textContent).toContain('Retrieved by search (top 1 after quality filter) · from 30 candidates');
    const block = within(retrieved).getByTestId('saw-block');
    expect(block.textContent).toContain('method list_orders · rank 2 · similarity 0.81');
    expect(within(block).getByText('not cited')).toBeTruthy();

    const filtered = within(saw).getByRole('region', { name: 'Filtered out by quality filter' });
    expect(filtered.textContent).toContain('Filtered out by quality filter: 1 chunk');
    expect(within(filtered).getByTestId('saw-filtered').textContent).toContain('shop/legacy/service.py:4–9');
    expect(within(filtered).getByText('breaks R1 (line 5)')).toBeTruthy();
  });

  it('gives every step its real time after the answer', async () => {
    fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const timeline = await screen.findByRole('region', { name: 'How this check ran' });
    expect(within(timeline).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Check input31 mssize, encoding, pinned commit',
      'Find similar Shop code48 ms30 candidates from the index',
      'Filter evidence1 ms1 left out',
      'Add reference examples3 ms1 block from rules.json',
      'Build prompt2 ms2 code blocks for Claude',
      'Ask Claude (1 call)8.2 s9,000 in / 400 out tokens',
      'Validate evidence<1 ms1 kept, 0 dropped',
    ]);
  });

  it('while a check runs, lists the steps without pretending to know the current one', async () => {
    fakeBackend({ check: () => new Promise(() => {}) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    const progress = screen.getByRole('region', { name: 'Check in progress' });
    const items = within(progress).getAllByRole('listitem');
    expect(items.map((item) => item.textContent)).toEqual([
      '1Check input',
      '2Find similar Shop code',
      '3Filter evidence',
      '4Add reference examples',
      '5Build prompt',
      '6Ask Claude (1 call)',
      '7Validate evidence',
    ]);
    expect(new Set(items.map((item) => item.className)).size).toBe(1); // no step marked as current
    expect(progress.querySelector('[aria-current]')).toBeNull();
    expect(within(progress).getByText(/^\d+\.\d s$/)).toBeTruthy();
    expect(within(progress).getByText(/^Submitted snippet \(\d+ lines\)$/)).toBeTruthy();
  });

  it('opens a check by its own link after a reload, and says when a link is unknown', async () => {
    fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    await screen.findByRole('article');
    await reload('/results/check-1');
    expect(screen.getByText('1 violation · R1')).toBeTruthy();
    await reload('/results/check-99');
    expect(screen.getByText('This check is not in this browser')).toBeTruthy();
    await reload('/results');
    fireEvent.click(screen.getByRole('button', { name: 'Open latest check' }));
    expect(screen.getByText('1 violation · R1')).toBeTruthy();
  });

  it('hides Accept and Dismiss on a check from an earlier backend session', async () => {
    const before = fakeBackend();
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    await screen.findByRole('article');

    // The backend restarts: /api/health now reports another session id.
    cleanup();
    vi.unstubAllGlobals();
    const after = fakeBackend({ health: { ...HEALTH, session: 'b'.repeat(32) } });
    await renderConnected('/history');
    fireEvent.click(within(screen.getAllByTestId('history-row')[0]).getByRole('button', { name: 'View' }));
    const card = screen.getByRole('article');
    expect(within(card).getByText(STALE_MESSAGE)).toBeTruthy();
    expect(within(card).queryByRole('button', { name: 'Accept' })).toBeNull();
    expect(within(card).queryByRole('button', { name: 'Dismiss' })).toBeNull();
    fireEvent.click(within(card).getByRole('button', { name: 'Re-run' }));
    expect(screen.getByLabelText('Code to check').value).toBe(LIVE_SAMPLE_SNIPPET);
    expect(calls(before, '/api/decisions')).toEqual([]);
    expect(calls(after, '/api/decisions')).toEqual([]);
  });
});

describe('live mode: history and New check', () => {
  it('names each check, tags its result, and re-runs it on the right tab', async () => {
    fakeBackend({ check: (options) => reply(JSON.parse(options.body).diff ? DIFF_ONE_FINDING : checkResult([])) });
    await renderConnected();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    await screen.findByText('No confident finding.');
    goTo('New check');
    await runSampleDiff();
    await screen.findByText('1 violation · R1');

    goTo('History');
    const [diffRow, snippetRow] = screen.getAllByTestId('history-row');
    expect(within(diffRow).getByText(`Diff · ${SERVICE_PATH}, ${UTILS_PATH}`)).toBeTruthy();
    expect(within(diffRow).getByText('R1 ×1')).toBeTruthy();
    // Class and method, so several snippets of one class are told apart.
    expect(within(snippetRow).getByText('Snippet · GiftCardService.get_by_code')).toBeTruthy();
    expect(within(snippetRow).getByText('No confident finding')).toBeTruthy();
    expect(document.body.textContent).not.toContain('No finding');

    // Change the drafts, then re-run the diff check from History.
    goTo('New check');
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    fireEvent.click(screen.getByRole('tab', { name: /Paste snippet/ }));
    goTo('History');
    fireEvent.click(within(screen.getAllByTestId('history-row')[0]).getByRole('button', { name: 'Re-run' }));
    expect(screen.getByRole('tab', { name: /Paste diff/ }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByLabelText('Diff to check').value).toBe(LIVE_SAMPLE_DIFF);
  });

  it('runs the check with Ctrl+Enter or Cmd+Enter, not with Enter alone', async () => {
    const fetchMock = fakeBackend();
    await renderConnected();
    expect(screen.getByRole('button', { name: 'Run check' }).getAttribute('aria-keyshortcuts')).toContain('Control+Enter');
    fireEvent.keyDown(screen.getByLabelText('Code to check'), { key: 'Enter' });
    expect(calls(fetchMock, '/api/check')).toHaveLength(0);
    fireEvent.keyDown(screen.getByLabelText('Code to check'), { key: 'Enter', ctrlKey: true });
    await screen.findByText('1 violation · R1');
    expect(calls(fetchMock, '/api/check')).toHaveLength(1);

    goTo('New check');
    fireEvent.keyDown(screen.getByLabelText('Code to check'), { key: 'Enter', metaKey: true });
    await screen.findByText('1 violation · R1');
    expect(calls(fetchMock, '/api/check')).toHaveLength(2);
  });

  it('labels a loaded sample, numbers the lines and does not wrap them', async () => {
    fakeBackend();
    await renderConnected();
    expect(screen.getByTestId('sample-label').textContent).toBe(
      'Sample: R1 · Query inside a service (prepared code; paste your own to check real code)',
    );
    const editor = screen.getByLabelText('Code to check');
    expect(editor.getAttribute('wrap')).toBe('off');
    const gutter = editor.parentElement.querySelector('.code-editor__gutter');
    expect(gutter.textContent.split('\n')).toHaveLength(LIVE_SAMPLE_SNIPPET.split('\n').length);

    fireEvent.change(editor, { target: { value: `${LIVE_SAMPLE_SNIPPET}\n# my change` } });
    expect(screen.queryByTestId('sample-label')).toBeNull();
    pickSample('Load sample', 'Clean · Follows all 5 rules');
    expect(screen.getByTestId('sample-label').textContent).toContain('Sample: Clean · Follows all 5 rules');
  });

  it('New check is one card: the counters sit in it, with no separate hero and no demo badge', async () => {
    fakeBackend();
    await renderConnected();
    expect(screen.queryByRole('region', { name: 'About ContextGuard' })).toBeNull();
    const card = screen.getByRole('region', { name: 'New check' });
    const overview = within(card).getByRole('region', { name: 'Overview' });
    expect(overview.textContent).toContain('5project rules');
    expect(overview.textContent).toContain('sent to the Anthropic API');
    expect(screen.queryByText('Prototype')).toBeNull();
    expect(screen.queryByText(/Demo · /)).toBeNull();
  });

  it('the hint does not claim a rule count before the backend answers', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new Error('down'))));
    renderApp('/');
    await screen.findByText('Backend not reachable', { selector: '.status__title' });
    expect(screen.getByTestId('run-hint').textContent).toBe(
      'The rules load from the backend once it is connected. Nothing is sent until then.',
    );
  });
});

// ---- Pick pull request in live mode -------------------------------------------

const PR_TITLES = { 12: 'Add gift card lookup', 13: 'Fix refund rounding' };
const BASE_NOTE =
  'The index and the reference examples are example/shop — main, at the pinned commit abc1234. This pull request targets main as it is today, so the project code shown as evidence can be older than the code the pull request changes.';

function pr(number, extra = {}) {
  return {
    number,
    title: PR_TITLES[number] ?? `Change ${number}`,
    author: 'example-dev',
    state: 'open',
    draft: false,
    updated_at: '2026-11-30T10:00:00Z',
    html_url: `https://github.com/example/shop/pull/${number}`,
    base_ref: 'main',
    head_sha: 'f'.repeat(40),
    changed_files: 3,
    additions: 40,
    deletions: 2,
    ...extra,
  };
}

const PULLS = {
  repo: 'shop',
  github_repo: 'example/shop',
  counts_included: true,
  scope: ['src/'],
  pulls: [pr(12), pr(13, { changed_files: 1, additions: 3, deletions: 1 })],
};

function prPreview(number, extra = {}) {
  return {
    repo: 'shop',
    github_repo: 'example/shop',
    pull: pr(number),
    scope: ['src/'],
    files: [{ path: SERVICE_PATH, status: 'modified', added_lines: 4, removed_lines: 0 }],
    out_of_scope: [{ path: 'README.md', reason: 'not a Python file' }],
    sizes: { files: 1, lines: 20, bytes: 700, added_lines: 4, limit_lines: 400, limit_bytes: 20000 },
    empty: false,
    too_large: false,
    base_mismatch_note: BASE_NOTE,
    ...extra,
  };
}

function prResult() {
  return {
    ...DIFF_ONE_FINDING,
    pull_request: { ...pr(12), github_repo: 'example/shop' },
    out_of_scope: [{ path: 'README.md', reason: 'not a Python file' }],
    base_mismatch_note: BASE_NOTE,
  };
}

async function openPullRequests() {
  await renderConnected();
  fireEvent.click(screen.getByRole('tab', { name: 'Pick pull request' }));
}

const runCheckButton = () => screen.getByRole('button', { name: 'Run check' });

// Picks a pull request from the list and waits for its preview, and, for one that
// can be checked, until Run check is on (the preview reports it right after it renders).
async function pickPull(index, number, { checkable = true } = {}) {
  fireEvent.click(within((await screen.findAllByTestId('pr-row'))[index]).getByRole('button'));
  const preview = await screen.findByRole('region', { name: `Pull request #${number}` });
  if (checkable) await waitFor(() => expect(runCheckButton().disabled).toBe(false));
  return preview;
}

describe('live mode: Pick pull request', () => {
  it('lists pull requests, searches by number or title, and checks the picked one', async () => {
    const fetchMock = fakeBackend({ check: () => reply(prResult()) });
    await openPullRequests();
    const rows = await screen.findAllByTestId('pr-row');
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('#12');
    expect(rows[0].textContent).toContain('Add gift card lookup');
    expect(rows[0].textContent).toContain('example-dev');
    expect(rows[0].textContent).toContain('3 files · +40 −2');
    expect(rows[0].textContent).toContain(`updated ${formatTime(new Date('2026-11-30T10:00:00Z'))}`);
    const link = within(rows[0]).getByRole('link', { name: 'Open #12 on GitHub' });
    expect(link.getAttribute('href')).toBe('https://github.com/example/shop/pull/12');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');

    const search = screen.getByLabelText('Search');
    fireEvent.change(search, { target: { value: '#13' } });
    expect(screen.getAllByTestId('pr-row').map((row) => row.textContent)).toEqual([expect.stringContaining('#13')]);
    fireEvent.change(search, { target: { value: 'GIFT' } });
    expect(screen.getAllByTestId('pr-row')[0].textContent).toContain('#12');
    fireEvent.change(search, { target: { value: 'nothing like this' } });
    expect(screen.getByText('No pull request matches “nothing like this”.')).toBeTruthy();
    fireEvent.change(search, { target: { value: '' } });

    // One button for the tab: Run check. With nothing picked it says what to do.
    expect(screen.getByTestId('run-hint').textContent).toContain(
      'One model call. The checked files are sent to the Anthropic API.',
    );
    fireEvent.click(runCheckButton());
    expect(screen.getByRole('alert').textContent).toBe('Pick a pull request from the list, then press Run check.');

    const preview = await pickPull(0, 12);
    expect(screen.queryByText('Pick a pull request from the list, then press Run check.')).toBeNull();
    expect(within(preview).queryByRole('button')).toBeNull(); // no second check button in the card
    expect(within(preview).getByTestId('pr-files').textContent).toContain(SERVICE_PATH);
    expect(within(preview).getByTestId('pr-sizes').textContent).toBe(
      '20 of 400 lines · 700 of 20,000 bytes · 4 added lines',
    );
    expect(within(preview).getByText('Not checked: 1 file')).toBeTruthy();
    expect(within(preview).getByTestId('base-mismatch').textContent).toBe(BASE_NOTE);
    expect(calls(fetchMock, '/api/check')).toEqual([]);

    expect(runCheckButton().disabled).toBe(false);
    fireEvent.click(runCheckButton());
    expect(calls(fetchMock, '/api/check')).toEqual([{ repo: 'shop', pr_number: 12, retrieval: true }]);
    const title = await screen.findByTestId('pr-title');
    expect(title.textContent).toContain('PR #12: Add gift card lookup');
    expect(within(title).getByRole('link').getAttribute('href')).toBe('https://github.com/example/shop/pull/12');
    expect(screen.getByTestId('base-mismatch').textContent).toBe(BASE_NOTE);
    const file = screen.getByRole('region', { name: `File ${SERVICE_PATH}` });
    expect(within(file).getAllByRole('article')).toHaveLength(1);
    expect(screen.getByRole('region', { name: 'Skipped files' }).textContent).toContain('README.md');

    goTo('History');
    const [row] = screen.getAllByTestId('history-row');
    expect(row.textContent).toContain('Pull request · #12 Add gift card lookup');
    fireEvent.click(within(row).getByRole('button', { name: 'Re-run' }));
    expect(screen.getByRole('tab', { name: 'Pick pull request' }).getAttribute('aria-selected')).toBe('true');
    expect(await screen.findByRole('region', { name: 'Pull request #12' })).toBeTruthy();
    expect(calls(fetchMock, '/api/check')).toHaveLength(1); // nothing is sent until Check
  });

  it('shows a loading state, then says when the list is empty', async () => {
    let answer;
    fakeBackend({ pulls: () => new Promise((resolve) => (answer = resolve)) });
    await openPullRequests();
    expect(screen.getByText('Loading pull requests from GitHub…')).toBeTruthy();
    await act(async () => answer({ ok: true, status: 200, json: () => Promise.resolve({ ...PULLS, pulls: [] }) }));
    expect(await screen.findByText('No open or recently closed pull requests.')).toBeTruthy();
  });

  it('shows the rate limit with its reset time, and Try again reloads', async () => {
    const reset = '2026-12-01T16:00:00+00:00';
    let first = true;
    fakeBackend({
      pulls: () => {
        if (!first) return reply(PULLS);
        first = false;
        return reply(
          {
            detail: 'The GitHub rate limit is used up. Adding a GITHUB_TOKEN to .env raises the limit.',
            code: 'github_rate_limited',
            reset_at: reset,
          },
          429,
        );
      },
    });
    await openPullRequests();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('The GitHub rate limit is used up.');
    expect(alert.textContent).toContain(`It resets at ${formatTime(new Date(reset))}.`);
    fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }));
    expect(await screen.findAllByTestId('pr-row')).toHaveLength(2);
  });

  it('says when GitHub cannot be reached', async () => {
    fakeBackend({
      pulls: () => reply({ detail: 'GitHub could not be reached from the backend.', code: 'github_network' }, 502),
    });
    await openPullRequests();
    expect((await screen.findByRole('alert')).textContent).toContain('GitHub is not reachable from the backend right now.');
  });

  it('keeps Run check off for an empty in-scope diff or one that is too large', async () => {
    const tooLarge = { files: 3, lines: 900, bytes: 41000, added_lines: 700, limit_lines: 400, limit_bytes: 20000 };
    const fetchMock = fakeBackend({
      pull: (number) =>
        reply(
          number === 12
            ? prPreview(12, { files: [], empty: true, out_of_scope: [{ path: 'docs/a.md', reason: 'not a Python file' }] })
            : prPreview(13, { too_large: true, sizes: tooLarge }),
        ),
    });
    await openPullRequests();
    const empty = await pickPull(0, 12, { checkable: false });
    expect(within(empty).getByRole('alert').textContent).toContain('Nothing to check');
    expect(runCheckButton().disabled).toBe(true);
    fireEvent.keyDown(screen.getByLabelText('Search'), { key: 'Enter', ctrlKey: true });

    const large = await pickPull(1, 13, { checkable: false });
    expect(within(large).getByRole('alert').textContent).toContain(
      'Too large to check in one call: the checked part has 900 lines and 41,000 bytes; the limit is 400 lines and 20,000 bytes.',
    );
    expect(runCheckButton().disabled).toBe(true);
    expect(calls(fetchMock, '/api/check')).toEqual([]);
  });

  it('Ctrl+Enter runs the check of the picked pull request', async () => {
    const fetchMock = fakeBackend({ check: () => reply(prResult()) });
    await openPullRequests();
    await pickPull(0, 12);
    fireEvent.keyDown(screen.getByLabelText('Search'), { key: 'Enter', ctrlKey: true });
    expect(calls(fetchMock, '/api/check')).toEqual([{ repo: 'shop', pr_number: 12, retrieval: true }]);
    expect((await screen.findByTestId('pr-title')).textContent).toContain('PR #12: Add gift card lookup');
  });

  it('a pull request check stopped by the GitHub rate limit says when it resets', async () => {
    const reset = '2026-12-01T16:00:00+00:00';
    fakeBackend({
      check: () => reply({ detail: 'The GitHub rate limit is used up.', code: 'github_rate_limited', reset_at: reset }, 429),
    });
    await openPullRequests();
    await pickPull(0, 12);
    fireEvent.click(runCheckButton());
    expect((await screen.findByRole('alert')).textContent).toBe('The GitHub rate limit is used up.');
    expect(screen.getByTestId('rate-limit-reset').textContent).toBe(
      `The GitHub rate limit resets at ${formatTime(new Date(reset))}.`,
    );
    expect(screen.getByTestId('pr-title').textContent).toContain('PR #12: Add gift card lookup');
  });
});
