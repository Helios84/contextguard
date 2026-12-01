// What the shell says about the project being checked: its label, how many
// rules a check uses, and a short line with the rule count and commit.
// Live mode takes everything from the backend (repos/<name>/config.json and
// rules.json); mock mode from the same data saved with the demo run.
import { useAppState } from './AppState.jsx';

// "polarsource/polar" → "Polar"
export function shortName(repository) {
  const last = repository.split('/').pop() ?? repository;
  return last.charAt(0).toUpperCase() + last.slice(1);
}

export function useProjectInfo() {
  const { isLive, backend } = useAppState();
  const health = backend.health;
  if (!health) {
    return { label: 'No repository', repository: 'the project', ruleCount: null, rulesLine: 'Rules load from the backend' };
  }
  const repository = backend.rules?.repository ?? health.repo_label.split(/ [—@] /)[0];
  const saved = isLive ? '' : ' · saved results';
  return {
    label: health.repo_label,
    repository,
    ruleCount: health.rules_checked,
    rulesLine: `${health.rules_checked} ${shortName(repository)} rules · commit ${health.pinned_commit.slice(0, 7)}${saved}`,
  };
}
