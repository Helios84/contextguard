// What the shell says about the project being checked: its label, how many
// rules a check uses, and a short line with the rule count and commit.
// Live mode takes everything from the backend (repos/<name>/config.json and
// rules.json); mock mode describes the fictional demo repository.
import { REPOSITORIES } from '../data/mockData.js';
import { useAppState } from './AppState.jsx';

// "polarsource/polar" → "Polar"
export function shortName(repository) {
  const last = repository.split('/').pop() ?? repository;
  return last.charAt(0).toUpperCase() + last.slice(1);
}

export function useProjectInfo() {
  const { isLive, backend, enabledRules } = useAppState();

  if (!isLive) {
    const label = REPOSITORIES[0].label;
    return {
      label,
      repository: label.split(' — ')[0],
      ruleCount: enabledRules.length,
      rulesLine: `${enabledRules.length} demo rules · mock data`,
    };
  }

  const health = backend.health;
  if (!health) {
    return { label: 'No repository', repository: 'the project', ruleCount: null, rulesLine: 'Rules load from the backend' };
  }
  const repository = backend.rules?.repository ?? health.repo_label.split(' — ')[0];
  return {
    label: health.repo_label,
    repository,
    ruleCount: health.rules_checked,
    rulesLine: `${health.rules_checked} ${shortName(repository)} rules · commit ${health.pinned_commit.slice(0, 7)}`,
  };
}
