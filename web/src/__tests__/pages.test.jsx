import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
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
  it('shows the three metrics as not yet measured', () => {
    renderApp('/evaluation');
    for (const name of ['Detection rate', 'False-alarm rate', 'Retrieval recall@5']) {
      expect(screen.getByRole('region', { name }).textContent).toContain('—');
    }
    expect(screen.getByText(/Sample data, not connected to the evaluation results yet/)).toBeTruthy();
  });
});
