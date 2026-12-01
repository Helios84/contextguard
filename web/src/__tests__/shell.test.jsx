// The app shell: theme switch, the New check card, recent checks, the not-found
// page, and product texts.
import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { RECENT_COUNT } from '../components/Sidebar.jsx';
import DEMO from '../data/demo.json';
import { THEME_KEY } from '../state/useTheme.js';
import { formatRelative } from '../utils/format.js';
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

describe('New check', () => {
  it('is one card: no separate hero repeating it, the counters inside the card', () => {
    renderApp('/');
    expect(screen.queryByRole('region', { name: 'About ContextGuard' })).toBeNull();
    expect(screen.queryByText('Good code belongs in context.')).toBeNull();
    expect(screen.getAllByRole('heading', { level: 1 }).map((h) => h.textContent)).toEqual(['New check']);
    const card = screen.getByRole('region', { name: 'New check' });
    expect(within(card).getByRole('button', { name: 'Run check' })).toBeTruthy();
  });

  it('shows the rule count and an honest note about where code goes', () => {
    renderApp('/');
    const stats = screen.getByRole('region', { name: 'Overview' });
    expect(stats.textContent).toContain('5project rules');
    expect(stats.textContent).toContain('Demo: nothing is sent.');
  });
});

describe('page not found', () => {
  it('says so instead of quietly showing New check', () => {
    renderApp('/no-such-page');
    expect(screen.getByRole('heading', { level: 1, name: 'Page not found' })).toBeTruthy();
    expect(screen.getByText('/no-such-page')).toBeTruthy();
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' }).textContent).toContain('Page not found');
    fireEvent.click(screen.getByRole('button', { name: 'Go to New check' }));
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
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

  it('names each recent check apart, with its verdict and when it ran, and caps the list', async () => {
    renderApp('/');
    const recent = () => within(screen.getByRole('region', { name: 'Recent checks' }));
    // The saved demo checks: told apart by name, with their real verdicts.
    const names = recent().getAllByRole('button').map((button) => button.getAttribute('aria-label'));
    expect(names).toHaveLength(DEMO.samples.length);
    expect(new Set(names.map((name) => name.split(' · ').slice(0, 2).join(' · '))).size).toBe(names.length);
    expect(names).toContain(`Snippet · Service that follows the rules · Clean · ${formatRelative(new Date(DEMO.source.ran_at))}`);
    expect(names).toContain(
      `Snippet · Service runs its own query · 1 finding · R1 · ${formatRelative(new Date(DEMO.source.ran_at))}`,
    );

    // Two more checks: only the newest RECENT_COUNT are listed, and a link leads to all.
    await runSampleCheck();
    goTo('New check');
    await runSampleCheck();
    const items = recent().getAllByRole('button');
    expect(items).toHaveLength(RECENT_COUNT);
    expect(items[0].getAttribute('aria-label')).toBe('Snippet · Service runs its own query · 1 finding · R1 · just now');
    const all = recent().getByRole('link', { name: `All ${DEMO.samples.length + 2} checks` });
    fireEvent.click(all);
    expect(screen.getByRole('heading', { level: 1, name: 'History' })).toBeTruthy();
  });
});

describe('relative time', () => {
  it('reads like a person would say it', () => {
    const now = new Date(2026, 11, 1, 15, 0);
    expect(formatRelative(new Date(2026, 11, 1, 14, 59, 40), now)).toBe('just now');
    expect(formatRelative(new Date(2026, 11, 1, 14, 52), now)).toBe('8 min ago');
    expect(formatRelative(new Date(2026, 11, 1, 9, 30), now)).toBe('5 h ago');
    expect(formatRelative(new Date(2026, 10, 30, 21, 47), now)).toBe('Yesterday');
    expect(formatRelative(new Date(2026, 10, 20, 10, 0), now)).toBe('Nov 20');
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
