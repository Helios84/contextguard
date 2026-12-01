// Checks in mock mode: each sample shows the result the live system really gave
// for it (data/demo.json, from the run of 2026-11-30), on the same Results
// screen as a live check. Nothing here is invented, so the tests compare the
// page with that file.
import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { NO_CODE_NOTE } from '../components/LiveFindingCard.jsx';
import DEMO from '../data/demo.json';
import { githubUrl } from '../utils/links.js';
import { formatCount } from '../utils/format.js';
import { goTo, renderApp, runSampleCheck } from './renderApp.jsx';

const sample = (id) => DEMO.samples.find((s) => s.id === id);
const R1 = sample('r1_obvious');
const CLEAN = sample('clean_service');
const DIFF = sample('diff_added_r1');
const COMMIT = DEMO.health.pinned_commit;

function pickSample(menu, label) {
  fireEvent.click(screen.getByRole('button', { name: menu }));
  fireEvent.click(within(screen.getByRole('menu', { name: menu })).getByRole('menuitem', { name: label }));
}

describe('a saved check in mock mode', () => {
  it('shows exactly the saved finding, its evidence linked to GitHub, and says where it comes from', async () => {
    renderApp('/');
    await runSampleCheck();
    const [finding] = R1.result.findings;
    const cards = screen.getAllByRole('article');
    expect(cards).toHaveLength(R1.result.findings.length);
    const card = cards[0];
    expect(card.textContent).toContain(`${finding.rule_id}·${finding.rule_name}`);
    expect(card.textContent).toContain(finding.explanation);
    expect(card.textContent).toContain(`Lines ${finding.snippet_start_line}–${finding.snippet_end_line} · Confidence: ${finding.confidence}`);

    const [evidence] = finding.evidence;
    const link = within(card).getByRole('link', { name: `${evidence.path}:${evidence.start_line}–${evidence.end_line}` });
    expect(link.getAttribute('href')).toBe(
      githubUrl(DEMO.health.repo_url, COMMIT, evidence.path, evidence.start_line, evidence.end_line),
    );
    expect(within(card).getByText(NO_CODE_NOTE)).toBeTruthy();

    expect(screen.getByTestId('demo-note').textContent).toContain(
      `Saved result of a real check on Nov 30, 2026 (${DEMO.source.results}). Nothing was sent`,
    );
    const summary = screen.getByRole('region', { name: 'Check summary' });
    const { input_tokens: input, output_tokens: output } = R1.result.usage;
    expect(summary.textContent).toContain(`Tokens in / out${formatCount(input)} / ${formatCount(output)}`);
    expect(document.querySelector('.page__meta').textContent).toContain(`Snippet · ${DEMO.health.repo_label}`);

    goTo('History');
    const [row] = screen.getAllByTestId('history-row');
    expect(row.textContent).toContain('Saved result');
    expect(row.textContent).toContain('R1 ×1');
  });

  it('a clean sample shows No confident finding, as the run did', async () => {
    renderApp('/');
    pickSample('Load sample', `${CLEAN.tag} · ${CLEAN.title}`);
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(await screen.findByText('No confident finding.')).toBeTruthy();
    expect(screen.queryAllByRole('article')).toHaveLength(0);
    expect(screen.getByText(`Checked against ${DEMO.health.rules_checked} project rules. Other issues are not covered.`)).toBeTruthy();
  });

  it('the diff sample shows its finding under the changed file', async () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('tab', { name: /Paste diff/ }));
    await runSampleCheck();
    const [finding] = DIFF.result.findings;
    const file = screen.getByRole('region', { name: `File ${finding.path}` });
    const card = within(file).getByRole('article', {
      name: `Finding at ${finding.path} · Lines ${finding.snippet_start_line}–${finding.snippet_end_line}`,
    });
    expect(card.textContent).toContain('Retrieved by search');
    expect(card.textContent).toContain(finding.evidence[0].path);
  });

  it('What Claude saw lists the blocks the model was shown, without their code', async () => {
    renderApp('/');
    await runSampleCheck();
    const saw = screen.getByRole('group', { name: 'What Claude saw' });
    expect(within(saw).getAllByTestId('saw-block')).toHaveLength(R1.result.evidence.length);
    expect(within(saw).getAllByText(/code not stored in the demo/)).toHaveLength(R1.result.evidence.length);
    expect(within(saw).getAllByTestId('saw-filtered')).toHaveLength(R1.result.evidence_filtered.length);
  });
});

describe('Accept and Dismiss in mock mode', () => {
  it('Accept changes the card and shows up in History and Evaluation', async () => {
    renderApp('/');
    await runSampleCheck();
    const card = screen.getAllByRole('article')[0];
    fireEvent.click(within(card).getByRole('button', { name: 'Accept' }));
    expect(await within(card).findByText('Accepted')).toBeTruthy();
    expect(card.className).toContain('finding--accepted');
    expect(within(card).getByText('Kept in this browser (demo)')).toBeTruthy();

    goTo('History');
    expect(screen.getAllByTestId('accepted-count')[0].textContent).toBe('1');

    goTo('Evaluation');
    expect(screen.getByTestId('session-accepted').textContent).toBe('1');
    expect(screen.getByTestId('session-dismissed').textContent).toBe('0');
  });

  it('Dismiss needs a reason and can be undone', async () => {
    renderApp('/');
    await runSampleCheck();
    const card = screen.getAllByRole('article')[0];
    fireEvent.click(within(card).getByRole('button', { name: 'Dismiss' }));
    fireEvent.click(within(card).getByRole('button', { name: 'Known exception' }));
    expect(await within(card).findByText('Dismissed: Known exception')).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: 'Undo' }));
    expect(await within(card).findByRole('button', { name: 'Dismiss' })).toBeTruthy();
  });
});

describe('History in mock mode', () => {
  it('starts with the saved checks, named by their input, and opens them', () => {
    renderApp('/history');
    const rows = screen.getAllByTestId('history-row');
    expect(rows).toHaveLength(DEMO.samples.length);
    expect(rows.every((row) => row.textContent.includes('Saved result'))).toBe(true);
    const diffRow = rows.find((row) => row.textContent.includes('Diff · '));
    expect(diffRow.textContent).toContain(`Diff · ${DIFF.result.files.map((f) => f.path).join(', ')}`);
    fireEvent.click(within(diffRow).getByRole('button', { name: 'View' }));
    expect(screen.getByRole('heading', { level: 1, name: 'Results' })).toBeTruthy();
    expect(screen.getByTestId('demo-note')).toBeTruthy();
  });

  it('re-runs a check on its tab with its input, and runs it with Ctrl+Enter', async () => {
    renderApp('/history');
    const diffRow = screen.getAllByTestId('history-row').find((row) => row.textContent.includes('Diff · '));
    fireEvent.click(within(diffRow).getByRole('button', { name: 'Re-run' }));
    expect(screen.getByRole('tab', { name: /Paste diff/ }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByLabelText('Diff to check').value).toBe(DIFF.code);
    fireEvent.keyDown(screen.getByLabelText('Diff to check'), { key: 'Enter', ctrlKey: true });
    expect(await screen.findAllByRole('article')).toHaveLength(DIFF.result.findings.length);
  });
});
