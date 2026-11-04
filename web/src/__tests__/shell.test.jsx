// The app shell: theme switch, hero buttons, recent checks, and product texts.
import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { THEME_KEY } from '../state/useTheme.js';
import { goTo, renderApp, runSampleCheck } from './renderApp.jsx';

afterEach(() => {
  delete document.documentElement.dataset.theme;
  delete document.documentElement.dataset.themeSaved;
  localStorage.clear();
});

describe('theme switch', () => {
  it('starts from the theme set by index.html and saves a new choice', () => {
    document.documentElement.dataset.theme = 'dark';
    renderApp('/');
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light theme' }));
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(localStorage.getItem(THEME_KEY)).toBe('light');
    fireEvent.click(screen.getByRole('button', { name: 'Switch to dark theme' }));
    expect(document.documentElement.dataset.theme).toBe('dark');
  });
});

describe('New check hero', () => {
  it('"Paste a diff" switches to the diff tab', () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('button', { name: 'Paste a diff' }));
    expect(screen.getByRole('tab', { name: 'Paste diff' }).getAttribute('aria-selected')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Check a snippet' }));
    expect(screen.getByRole('tab', { name: 'Paste snippet' }).getAttribute('aria-selected')).toBe('true');
  });

  it('shows the rule count and an honest note about where code goes', () => {
    renderApp('/');
    const stats = screen.getByRole('region', { name: 'Overview' });
    expect(stats.textContent).toContain('5project rules');
    expect(stats.textContent).toContain('Demo: nothing is sent.');
  });
});

describe('sidebar', () => {
  it('lists a new check first under Recent checks and opens it', async () => {
    renderApp('/');
    await runSampleCheck();
    goTo('History');
    const recent = within(screen.getByRole('region', { name: 'Recent checks' }));
    fireEvent.click(recent.getAllByRole('button')[0]);
    expect(screen.getByRole('heading', { level: 1, name: 'Results' })).toBeTruthy();
  });

  it('shows the breadcrumb for the current page', () => {
    renderApp('/rules');
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' }).textContent).toContain('Rules');
  });
});

describe('product texts', () => {
  it.each(['/', '/results', '/rules', '/history', '/evaluation'])('%s has no misleading wording', (path) => {
    renderApp(path);
    const text = document.body.textContent;
    for (const banned of [
      'AI detection',
      'AI-generated',
      'plagiarism',
      'authorship',
      'Your work stays on this computer',
      'Local server connected',
      'Explicit model choice',
      'MVP',
    ]) {
      expect(text).not.toContain(banned);
    }
    expect(text).not.toMatch(/\bAI\b/);
  });
});
