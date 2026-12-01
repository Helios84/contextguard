// Mock mode: the default build, and the Vercel site. It replays the saved
// results of a real run (data/demo.json) and never calls the network.
import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { backend, IS_LIVE } from '../api/backend.js';
import { DEMO_PULL_REQUESTS, DEMO_UNKNOWN_INPUT, demoBackend } from '../api/demoBackend.js';
import DEMO from '../data/demo.json';
import { renderApp, runSampleCheck } from './renderApp.jsx';

const SNIPPETS = DEMO.samples.filter((sample) => sample.input_type === 'snippet');
const DIFFS = DEMO.samples.filter((sample) => sample.input_type === 'diff');

// Sidebar links only (the Results page also links to Rules).
function openScreen(label) {
  fireEvent.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: label }));
}

function pickSample(menu, label) {
  fireEvent.click(screen.getByRole('button', { name: menu }));
  fireEvent.click(within(screen.getByRole('menu', { name: menu })).getByRole('menuitem', { name: label }));
}

describe('mock mode (the default, and the Vercel site)', () => {
  let fetchSpy;

  beforeEach(() => {
    fetchSpy = vi.fn(() => Promise.reject(new Error('no network in mock mode')));
    vi.stubGlobal('fetch', fetchSpy);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('is the default when VITE_BACKEND_MODE is not set', () => {
    expect(IS_LIVE).toBe(false);
  });

  it('never calls the network while using every screen, the pull request tab included', async () => {
    renderApp('/');
    // The honest badge in the top bar (the sidebar status says the same).
    // Every demo label uses the same wording; "mock data" is gone.
    expect(within(screen.getByRole('banner')).getByText('Demo · saved results')).toBeTruthy();
    expect(within(screen.getByRole('complementary')).getByText('Demo · saved results')).toBeTruthy();
    expect(screen.getByText(/Saved results of a real run on Nov 30, 2026\. Nothing is sent\./)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/mock data/i);

    await runSampleCheck();
    const card = screen.getAllByRole('article')[0];
    fireEvent.click(within(card).getByRole('button', { name: 'Accept' }));
    expect(await within(card).findByText('Kept in this browser (demo)')).toBeTruthy();

    openScreen('New check');
    fireEvent.click(screen.getByRole('tab', { name: /Paste diff/ }));
    await runSampleCheck();

    openScreen('New check');
    fireEvent.click(screen.getByRole('tab', { name: /Pick pull request/ }));
    expect(screen.getByTestId('pr-demo').textContent).toContain('Available in live mode');
    expect(screen.queryByTestId('pr-row')).toBeNull();

    for (const label of ['Rules', 'History', 'Evaluation', 'New check']) openScreen(label);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('offers the saved evaluation cases as samples, named by their case', () => {
    renderApp('/');
    const editor = screen.getByLabelText('Code to check');
    expect(editor.value).toBe(SNIPPETS[0].code);
    fireEvent.click(screen.getByRole('button', { name: 'Load sample' }));
    const items = within(screen.getByRole('menu', { name: 'Load sample' })).getAllByRole('menuitem');
    expect(items.map((item) => item.textContent)).toEqual(SNIPPETS.map((s) => `${s.tag} · ${s.title}`));
    fireEvent.click(items[1]);
    expect(editor.value).toBe(SNIPPETS[1].code);
    expect(screen.getByTestId('sample-label').textContent).toBe(
      `Sample: ${SNIPPETS[1].tag} · ${SNIPPETS[1].title} (evaluation case ${SNIPPETS[1].case_id}; its result was saved from a real run on Nov 30, 2026, nothing is sent)`,
    );

    fireEvent.click(screen.getByRole('tab', { name: /Paste diff/ }));
    expect(screen.getByLabelText('Diff to check').value).toBe(DIFFS[0].code);
    pickSample('Load sample diff', `${DIFFS[0].tag} · ${DIFFS[0].title}`);
    expect(screen.getByLabelText('Diff to check').value).toBe(DIFFS[0].code);
  });

  it('never invents a result: other input gets an honest answer and no check', () => {
    renderApp('/');
    fireEvent.change(screen.getByLabelText('Code to check'), { target: { value: 'def my_own_code():\n    return 1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(screen.getByRole('alert').textContent).toBe(DEMO_UNKNOWN_INPUT);
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
    openScreen('History');
    expect(screen.getAllByTestId('history-row')).toHaveLength(DEMO.samples.length);
  });

  it('keeps everything in memory and never uses browser storage', async () => {
    const getItem = vi.spyOn(Storage.prototype, 'getItem');
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    renderApp('/');
    await runSampleCheck();
    fireEvent.click(within(screen.getAllByRole('article')[0]).getByRole('button', { name: 'Accept' }));
    openScreen('History');
    fireEvent.click(screen.getByRole('button', { name: 'Clear history' }));
    expect(getItem).not.toHaveBeenCalled();
    expect(setItem).not.toHaveBeenCalled();
    getItem.mockRestore();
    setItem.mockRestore();
  });

  it('the backend client refuses to call fetch, and the demo answers only its samples', async () => {
    await expect(backend.health()).rejects.toThrow('Mock mode never calls the backend.');
    await expect(backend.check({ repo: 'x', snippet: 'x' })).rejects.toThrow();
    await expect(demoBackend.check({ snippet: 'x' })).rejects.toThrow(DEMO_UNKNOWN_INPUT);
    await expect(demoBackend.check({ prNumber: 1 })).rejects.toThrow(DEMO_PULL_REQUESTS);
    await expect(demoBackend.githubPulls('polar')).rejects.toThrow(DEMO_PULL_REQUESTS);
    const saved = await demoBackend.check({ snippet: SNIPPETS[0].code });
    expect(saved.findings).toEqual(SNIPPETS[0].result.findings);
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
