import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DEMO_PULL_REQUESTS } from '../api/demoBackend.js';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import DEMO from '../data/demo.json';
import EVALUATION from '../data/evaluation.json';
import { goTo, renderApp } from './renderApp.jsx';

// The evaluation write-up; the page must show its numbers exactly as written there.
// The tests run from web/, so the docs folder is one level up.
const DOCS = readFileSync(resolve(process.cwd(), '..', 'docs', 'evaluation.md'), 'utf8');

describe('every screen renders', () => {
  it.each([
    ['/', 'New check'],
    ['/results', 'Results'],
    ['/rules', 'Rules'],
    ['/history', 'History'],
    ['/evaluation', 'Evaluation'],
  ])('%s shows the %s heading', (path, heading) => {
    renderApp(path);
    expect(screen.getByRole('heading', { level: 1, name: heading })).toBeTruthy();
  });

  it('the sidebar opens every screen', () => {
    renderApp('/');
    for (const label of ['Results', 'Rules', 'History', 'Evaluation', 'New check']) {
      goTo(label);
      expect(screen.getByRole('heading', { level: 1, name: label })).toBeTruthy();
    }
  });
});

describe('New check', () => {
  it('shows the real repository of the saved run and its rule count', () => {
    renderApp('/');
    expect(screen.getByText(`Demo · saved results · ${DEMO.health.rules_checked} rules`)).toBeTruthy();
    expect(screen.getByRole('option', { name: DEMO.health.repo_label })).toBeTruthy();
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' }).textContent).toContain('polarsource/polar @ 6a6202a');
  });

  it('asks for code when the input is empty', () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(screen.getByRole('alert').textContent).toContain('Paste a code snippet to check');
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
  });

  it('the pull request tab says it is available in live mode, and shows nothing invented', () => {
    renderApp('/');
    const tab = screen.getByRole('tab', { name: /Pick pull request/ });
    expect(tab.textContent).toContain('Live mode');
    fireEvent.click(tab);
    expect(screen.getByTestId('pr-demo').textContent).toBe(DEMO_PULL_REQUESTS);
    expect(screen.queryAllByTestId('pr-row')).toHaveLength(0);
    // Nothing can run here in the demo, so Run check is off and the hint says why.
    expect(screen.getByRole('button', { name: 'Run check' }).disabled).toBe(true);
    expect(screen.getByTestId('run-hint').textContent).toBe(
      'Pull request checks run in live mode only. The demo sends nothing.',
    );
  });
});

describe('Rules', () => {
  it('lists the real rules of rules.json, all of them checked', () => {
    renderApp('/rules');
    const rules = DEMO.rules.rules;
    expect(screen.getByText(`${rules.length} rules from ${DEMO.rules.repo_label}`, { exact: false })).toBeTruthy();
    for (const rule of rules) expect(screen.getByText(rule.title)).toBeTruthy();
    expect(screen.queryByRole('switch')).toBeNull();
  });
});

describe('Results without a check', () => {
  it('offers the latest saved check, or a new one', () => {
    renderApp('/results');
    expect(screen.getByText('No check open')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Go to New check' }));
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
  });
});

describe('History', () => {
  it('shows the saved demo checks and the empty state after clearing', () => {
    renderApp('/history');
    expect(screen.getAllByTestId('history-row')).toHaveLength(DEMO.samples.length);
    fireEvent.click(screen.getByRole('button', { name: 'Clear history' }));
    expect(screen.getByText('Run your first check to see it here')).toBeTruthy();
    expect(screen.queryAllByTestId('history-row')).toHaveLength(0);
  });
});

describe('Evaluation', () => {
  it('puts the headline numbers first, written exactly as in docs/evaluation.md', () => {
    renderApp('/evaluation');
    const headline = screen.getByTestId('eval-headline');
    const tile = (name) => within(headline).getByRole('region', { name }).textContent;
    expect(tile('Detection rate')).toContain('98.6% (98.0–100%)');
    expect(tile('False-alarm rate')).toContain('14.0% (10.5–15.8%)');
    expect(tile('False-alarm rate')).toContain('19 clean and tricky clean cases');
    expect(tile('F1, all rules')).toContain('95.7%');
    expect(tile('Time per check')).toContain('2.31 s / 3.99 s');
    expect(tile('Cost per check')).toContain('$0.0165');
    // The same strings are in the docs, so the site and the docs cannot drift apart.
    for (const value of ['98.6%', '98.0–100%', '14.0%', '10.5–15.8%', '95.7%', '2.31 s', '3.99 s', '$0.0165']) {
      expect(DOCS).toContain(value);
    }
  });

  it('folds the method and the limitations away, and keeps this browser’s decisions apart', () => {
    renderApp('/evaluation');
    const method = screen.getByRole('group', { name: 'How the numbers were measured' });
    const limits = screen.getByRole('group', { name: 'Limitations' });
    expect(method.open).toBe(false);
    expect(limits.open).toBe(false);
    expect(within(limits).getByText(`Limitations (${EVALUATION.limitations.length})`)).toBeTruthy();
    const session = screen.getByRole('region', { name: 'Your decisions in this browser' });
    expect(within(session).getByTestId('session-note').textContent).toContain('Not part of the evaluation above');
    expect(within(session).getByTestId('session-note').textContent).toContain('kept in this page’s memory only');
  });

  it('shows the exported evaluation run from evaluation.json, not mock metrics', () => {
    renderApp('/evaluation');
    const app = EVALUATION.modes.find((mode) => mode.used_by_app);

    // One table row per mode, with its numbers; the mode the app runs is marked.
    const rows = screen.getAllByTestId('eval-mode');
    expect(rows).toHaveLength(EVALUATION.modes.length);
    EVALUATION.modes.forEach((mode, index) => {
      expect(rows[index].textContent).toContain(mode.label);
      expect(rows[index].textContent).toContain(`${mode.proven} / ${mode.violation_cases}`);
    });
    expect(within(rows[EVALUATION.modes.indexOf(app)]).getByText('what the app runs')).toBeTruthy();

    const dataset = screen.getByRole('region', { name: 'Dataset' }).textContent;
    expect(dataset).toContain(`${EVALUATION.dataset.cases} cases`);
    expect(screen.getByRole('group', { name: 'Limitations' }).querySelectorAll('li')).toHaveLength(
      EVALUATION.limitations.length,
    );
    expect(screen.getByText(new RegExp(`Source: ${EVALUATION.source.results}`))).toBeTruthy();

    const text = document.body.textContent;
    for (const gone of ['Retrieval recall', 'untouched pull requests', 'Sample data', 'not connected']) {
      expect(text).not.toContain(gone);
    }
  });

  it('shows the full mode over its repeated runs: rates, stability and precision / recall / F1 per rule', () => {
    const full = EVALUATION.full_mode;
    expect(full.runs).toBeGreaterThan(1);
    renderApp('/evaluation');
    const section = screen.getByRole('region', { name: 'Full mode over repeated runs' });
    expect(section.textContent).toContain(`${full.runs} runs of every case`);
    expect(section.textContent).toContain(`${full.stability.same_verdict} / ${full.stability.cases}`);
    const rows = within(section).getAllByTestId('eval-rule');
    expect(rows).toHaveLength(EVALUATION.rule_ids.length + 1);
    // One decimal and "100%", as in the docs' per-rule table.
    expect(rows[0].textContent).toBe('R191.7%100%95.7%');
    expect(rows[rows.length - 1].textContent).toBe('All rules93.0%98.6%95.7%');
    expect(DOCS).toContain('91.7% / 100% / 95.7%');
    expect(DOCS).toContain('93.0% / 98.6% / 95.7%');
  });
});
