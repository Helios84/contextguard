import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import EVALUATION from '../data/evaluation.json';
import { goTo, renderApp } from './renderApp.jsx';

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
  it('shows the indexed badge with the rule count', () => {
    renderApp('/');
    expect(screen.getByText('Repository indexed · 5 rules loaded')).toBeTruthy();
    expect(screen.getByRole('option', { name: 'demo-org/invoice-service — main' })).toBeTruthy();
  });

  it('asks for code when the input is empty', () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(screen.getByRole('alert').textContent).toContain('Paste a code snippet to check');
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
  });

  it('explains that pull request selection comes later', () => {
    renderApp('/');
    fireEvent.click(screen.getByRole('tab', { name: 'Pick pull request' }));
    fireEvent.click(screen.getByRole('button', { name: /#418/ }));
    expect(screen.getByRole('alert').textContent).toContain('arrives in a later phase');
  });

  it('blocks the check and explains indexing when the repository is not indexed', () => {
    renderApp('/');
    fireEvent.click(screen.getByLabelText('Simulate: repository not indexed'));
    expect(screen.getByText('Repository not indexed · 5 rules loaded')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    expect(screen.getByRole('alert').textContent).toContain('not indexed yet');
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
  });
});

describe('Results without a check', () => {
  it('invites the user to run a check', () => {
    renderApp('/results');
    expect(screen.getByText('No check yet')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Go to New check' }));
    expect(screen.getByRole('heading', { level: 1, name: 'New check' })).toBeTruthy();
  });
});

describe('History', () => {
  it('shows the mock entries and the empty state after clearing', () => {
    renderApp('/history');
    expect(screen.getAllByTestId('history-row')).toHaveLength(3);
    fireEvent.click(screen.getByRole('button', { name: 'Clear history' }));
    expect(screen.getByText('Run your first check to see it here')).toBeTruthy();
    expect(screen.queryAllByTestId('history-row')).toHaveLength(0);
  });
});

describe('Evaluation', () => {
  it('shows the exported evaluation run from evaluation.json, not mock metrics', () => {
    renderApp('/evaluation');
    const app = EVALUATION.modes.find((mode) => mode.used_by_app);
    expect(screen.getByRole('region', { name: 'Violations proven' }).textContent).toContain(
      `${app.proven} / ${app.violation_cases}`,
    );
    expect(screen.getByRole('region', { name: 'False alarms' }).textContent).toContain(
      `${app.clean_with_findings} / ${app.clean_cases}`,
    );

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
    expect(screen.getByRole('region', { name: 'Limitations' }).querySelectorAll('li')).toHaveLength(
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
    expect(rows[rows.length - 1].textContent).toContain('All rules');
    const f1 = full.finding_scores.overall.f1.mean;
    expect(rows[rows.length - 1].textContent).toContain(`${Math.round(f1 * 100)}%`);
  });
});
