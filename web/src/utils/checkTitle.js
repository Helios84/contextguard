// Short names for a check in History and the sidebar: "Snippet · GiftCardService",
// "Diff · src/gift_card/service.py", plus result tags such as "R1 ×1".
import { FINDINGS } from '../data/mockData.js';

const INPUT_NAMES = { snippet: 'Snippet', diff: 'Diff', pr: 'Pull request' };

// The first class, else the first function, else the first non-empty line.
export function codeName(code) {
  const text = code ?? '';
  const named = /^\s*class\s+(\w+)/m.exec(text) ?? /^\s*(?:async\s+)?def\s+(\w+)/m.exec(text);
  if (named) return named[1];
  const first = text.split('\n').find((line) => line.trim()) ?? '';
  return first.trim().length > 60 ? `${first.trim().slice(0, 57)}…` : first.trim();
}

// New paths of the files a unified diff changes ("+++ b/path" lines).
export function diffPaths(code) {
  return [...(code ?? '').matchAll(/^\+\+\+ (?:b\/)?(\S+)/gm)]
    .map((match) => match[1])
    .filter((path) => path !== '/dev/null');
}

export function checkTitle(entry) {
  const kind = INPUT_NAMES[entry.inputType] ?? 'Check';
  if (entry.inputType === 'pr') return `${kind} · ${entry.summary}`;
  if (entry.inputType === 'diff') {
    const live = entry.check?.result?.files?.map((file) => file.path);
    const paths = live?.length ? live : diffPaths(entry.check?.code);
    return `${kind} · ${paths.length ? paths.join(', ') : entry.summary}`;
  }
  return `${kind} · ${codeName(entry.check?.code ?? entry.summary) || entry.summary}`;
}

// Rule ids of the findings of a History entry, or null when they are not known.
function findingRules(entry) {
  if (entry.check?.live) return entry.check.result?.findings?.map((finding) => finding.rule_id) ?? [];
  if (entry.check?.findingIds) {
    return entry.check.findingIds.map((id) => FINDINGS.find((finding) => finding.id === id)?.ruleId ?? '?');
  }
  return null;
}

// ["R1 ×1", "R3 ×2"], or ["No confident finding"], or ["2 findings"] for old demo entries.
export function resultTags(entry) {
  const rules = findingRules(entry);
  if (rules === null) {
    if (!entry.findings) return ['No confident finding'];
    return [`${entry.findings} finding${entry.findings === 1 ? '' : 's'}`];
  }
  if (rules.length === 0) return ['No confident finding'];
  const counts = new Map();
  for (const rule of rules) counts.set(rule, (counts.get(rule) ?? 0) + 1);
  return [...counts].map(([rule, count]) => `${rule} ×${count}`);
}
