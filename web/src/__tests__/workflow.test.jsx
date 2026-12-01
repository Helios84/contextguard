import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SAMPLE_DIFF } from '../data/mockData.js';
import { goTo, renderApp, runSampleCheck } from './renderApp.jsx';

describe('running a check', () => {
  it('leads to the Findings state and adds a History entry', async () => {
    renderApp('/');
    await runSampleCheck();
    expect(screen.getByText('Checked against 5 project rules · 2 findings · 4.2 s')).toBeTruthy();
    expect(screen.getAllByRole('article')).toHaveLength(2);
    expect(screen.getByText('Line 2')).toBeTruthy();

    goTo('History');
    const rows = screen.getAllByTestId('history-row');
    expect(rows).toHaveLength(4);
    expect(rows[0].textContent).toContain('Snippet · get_invoice');
    expect(rows[0].textContent).toContain('R1 ×1');
  });

  it('shows the Analyzing state first', () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(screen.getByText('Retrieving similar code… then checking rules…')).toBeTruthy();
  });

  it('shows the error state for a diff it cannot read, without a History entry', async () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('tab', { name: 'Paste diff' }));
    fireEvent.change(screen.getByLabelText('Diff to check'), { target: { value: 'not a diff' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(await screen.findByText(/Paste a unified diff or a code snippet, then try again/)).toBeTruthy();
    goTo('History');
    expect(screen.getAllByTestId('history-row')).toHaveLength(3);
  });

  it('reports diff findings against the changed file', async () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('tab', { name: 'Paste diff' }));
    await runSampleCheck();
    expect(screen.getByText('handlers/invoices.py:5')).toBeTruthy();
  });
});

describe('Accept and Dismiss', () => {
  it('Accept changes the card and shows up in History and Evaluation', async () => {
    renderApp('/');
    await runSampleCheck();
    const card = screen.getAllByRole('article')[0];
    fireEvent.click(within(card).getByRole('button', { name: 'Accept' }));
    expect(card.className).toContain('finding--accepted');
    expect(within(card).getByText('Accepted')).toBeTruthy();
    expect(within(card).queryByRole('button', { name: 'Accept' })).toBeNull();

    goTo('History');
    expect(screen.getAllByTestId('accepted-count')[0].textContent).toBe('1');

    goTo('Evaluation');
    expect(screen.getByTestId('session-accepted').textContent).toBe('1');
    expect(screen.getByTestId('session-dismissed').textContent).toBe('0');
  });

  it('Dismiss can be undone', async () => {
    renderApp('/');
    await runSampleCheck();
    const card = screen.getAllByRole('article')[1];
    fireEvent.click(within(card).getByRole('button', { name: 'Dismiss' }));
    expect(card.className).toContain('finding--dismissed');
    fireEvent.click(within(card).getByRole('button', { name: 'Undo' }));
    expect(within(card).getByRole('button', { name: 'Dismiss' })).toBeTruthy();
  });
});

describe('rules', () => {
  it('turning a rule off changes the count on New check and in the Results header', async () => {
    renderApp('/rules');
    fireEvent.click(screen.getByRole('switch', { name: /^R1 / }));
    expect(screen.getByRole('switch', { name: /^R1 / }).getAttribute('aria-checked')).toBe('false');

    goTo('New check');
    expect(screen.getByText('Repository indexed · 4 rules loaded')).toBeTruthy();
    await runSampleCheck();
    expect(screen.getByText('Checked against 4 project rules · 1 finding · 4.2 s')).toBeTruthy();
  });
});

describe('Results states', () => {
  it('the preview control shows all four states', async () => {
    renderApp('/');
    await runSampleCheck();
    const preview = (name) => fireEvent.click(screen.getByRole('button', { name }));

    preview('No confident finding');
    expect(screen.getByText('No confident finding.')).toBeTruthy();
    expect(screen.getByText('Checked against 5 project rules. Other issues are not covered.')).toBeTruthy();
    expect(screen.queryAllByRole('article')).toHaveLength(0);

    preview('Analyzing');
    expect(screen.getByText('Retrieving similar code… then checking rules…')).toBeTruthy();

    preview('Error');
    expect(screen.getByText(/Couldn’t read that input/)).toBeTruthy();

    preview('Findings');
    expect(screen.getAllByRole('article')).toHaveLength(2);
  });

  it('an evidence path shows a coming-later message', async () => {
    renderApp('/');
    await runSampleCheck();
    fireEvent.click(screen.getAllByRole('button', { name: 'handlers/orders.py:12' })[0]);
    expect(screen.getByRole('status').textContent).toContain('Opening repository files arrives in a later phase');
  });
});

describe('Stage 8 in mock mode', () => {
  it('runs the mock check with Ctrl+Enter and labels the sample as mock data', async () => {
    renderApp('/');
    expect(screen.getByTestId('sample-label').textContent).toBe(
      'Sample: Demo · Raw SQL query in a handler (mock data; the results are prepared, nothing is sent)',
    );
    fireEvent.keyDown(screen.getByLabelText('Code to check'), { key: 'Enter', ctrlKey: true });
    await screen.findAllByRole('article');
    expect(screen.getByText('Checked against 5 project rules · 2 findings · 4.2 s')).toBeTruthy();
  });

  it('re-runs a check from History on its tab, and only offers Re-run where the code was kept', async () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('tab', { name: 'Paste diff' }));
    await runSampleCheck();
    goTo('New check');
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Paste snippet' }));

    goTo('History');
    const rows = screen.getAllByTestId('history-row');
    expect(rows[0].textContent).toContain('Diff · handlers/invoices.py');
    expect(rows.map((row) => within(row).queryByRole('button', { name: 'Re-run' }) !== null)).toEqual([
      true, false, false, false,
    ]);
    fireEvent.click(within(rows[0]).getByRole('button', { name: 'Re-run' }));
    expect(screen.getByRole('tab', { name: 'Paste diff' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByLabelText('Diff to check').value).toBe(SAMPLE_DIFF);
  });
});
