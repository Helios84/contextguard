import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { backend, IS_LIVE } from '../api/backend.js';
import { SAMPLE_DIFF, SAMPLE_SNIPPET } from '../data/mockData.js';
import { renderApp, runSampleCheck } from './renderApp.jsx';

// Sidebar links only (the Results page also links to Rules).
function openScreen(label) {
  fireEvent.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: label }));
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

  it('never calls the backend while using every screen', async () => {
    renderApp('/');
    // The honest badge in the top bar (the sidebar status says the same).
    expect(within(screen.getByRole('banner')).getByText('Demo · mock data')).toBeTruthy();
    expect(screen.queryByText('Prototype')).toBeNull();

    await runSampleCheck();
    const card = screen.getAllByRole('article')[0];
    fireEvent.click(within(card).getByRole('button', { name: 'Accept' }));

    openScreen('New check');
    fireEvent.click(screen.getByRole('tab', { name: 'Paste diff' }));
    await runSampleCheck();

    for (const label of ['Rules', 'History', 'Evaluation', 'New check']) openScreen(label);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('keeps the single Load sample button, with no sample menu', () => {
    renderApp('/');
    const editor = screen.getByLabelText('Code to check');
    fireEvent.change(editor, { target: { value: '' } });
    const button = screen.getByRole('button', { name: 'Load sample' });
    expect(button.getAttribute('aria-haspopup')).toBeNull();
    fireEvent.click(button);
    expect(screen.queryByRole('menu')).toBeNull();
    expect(editor.value).toBe(SAMPLE_SNIPPET);

    fireEvent.click(screen.getByRole('tab', { name: 'Paste diff' }));
    fireEvent.click(screen.getByRole('button', { name: 'Load sample' }));
    expect(screen.queryByRole('menu')).toBeNull();
    expect(screen.getByLabelText('Diff to check').value).toBe(SAMPLE_DIFF);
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

  it('the backend client refuses to call fetch', async () => {
    await expect(backend.health()).rejects.toThrow('Mock mode never calls the backend.');
    await expect(backend.check({ repo: 'x', snippet: 'x' })).rejects.toThrow();
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
