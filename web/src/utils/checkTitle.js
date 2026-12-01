// Names for a check in History and the sidebar: "Snippet · GiftCardService.get_by_code",
// "Diff · src/gift_card/service.py", "Pull request · #12 Add a refund endpoint", a
// saved demo check by its sample's name, plus its verdict ("1 finding · R1", "Clean").
import { DEMO_SAMPLES } from '../api/demoBackend.js';

const INPUT_NAMES = { snippet: 'Snippet', diff: 'Diff', pr: 'Pull request' };
const SAMPLE_TITLES = new Map(DEMO_SAMPLES.map((sample) => [sample.caseId, sample.title]));

// "Class.method" for the first class and its first method, else the first
// function, else the first non-empty line. Several snippets often share a class,
// so the method tells them apart.
export function codeName(code) {
  const text = code ?? '';
  const cls = /^\s*class\s+(\w+)/m.exec(text);
  if (cls) {
    const method = /^\s+(?:async\s+)?def\s+(\w+)/m.exec(text.slice(cls.index));
    return method ? `${cls[1]}.${method[1]}` : cls[1];
  }
  const fn = /^\s*(?:async\s+)?def\s+(\w+)/m.exec(text);
  if (fn) return fn[1];
  const first = text.split('\n').find((line) => line.trim()) ?? '';
  return first.trim().length > 60 ? `${first.trim().slice(0, 57)}…` : first.trim();
}

// New paths of the files a unified diff changes ("+++ b/path" lines).
export function diffPaths(code) {
  return [...(code ?? '').matchAll(/^\+\+\+ (?:b\/)?(\S+)/gm)]
    .map((match) => match[1])
    .filter((path) => path !== '/dev/null');
}

function checkedPaths(entry) {
  const live = entry.check?.result?.files?.map((file) => file.path);
  return live?.length ? live : diffPaths(entry.check?.code);
}

// What was checked, without the input type: a demo sample's name, "#12 title",
// the changed files, or the code's name. `short` keeps the last two parts of each
// path, for the narrow sidebar.
export function checkSubject(entry, { short = false } = {}) {
  // A saved demo snippet goes by its sample's name (the samples share one class);
  // a diff keeps its file names, which already tell it apart.
  const sample = SAMPLE_TITLES.get(entry.check?.result?.demo?.case_id);
  if (sample && entry.inputType === 'snippet') return sample;
  if (entry.inputType === 'pr') {
    const pr = entry.check?.pr;
    return pr ? `#${pr.number} ${pr.title}` : entry.summary;
  }
  if (entry.inputType === 'diff') {
    const paths = checkedPaths(entry);
    if (!paths.length) return entry.summary;
    if (!short) return paths.join(', ');
    const first = paths[0].split('/').slice(-2).join('/');
    return paths.length > 1 ? `${first} +${paths.length - 1}` : first;
  }
  return codeName(entry.check?.code ?? entry.summary) || entry.summary;
}

export function checkTitle(entry) {
  return `${INPUT_NAMES[entry.inputType] ?? 'Check'} · ${checkSubject(entry)}`;
}

// { tone: 'violation' | 'clean', label: "1 finding · R1" | "Clean" }. History only
// keeps finished checks, so there is no error verdict here.
export function checkVerdict(entry) {
  const rules = findingRules(entry);
  const count = rules === null ? (entry.findings ?? 0) : rules.length;
  if (count === 0) return { tone: 'clean', label: 'Clean' };
  const ids = rules === null ? '' : ` · ${[...new Set(rules)].join(', ')}`;
  return { tone: 'violation', label: `${count} finding${count === 1 ? '' : 's'}${ids}` };
}

// Rule ids of the findings of a History entry, or null when they are not known.
function findingRules(entry) {
  if (entry.check?.result) return entry.check.result.findings?.map((finding) => finding.rule_id) ?? [];
  return null;
}

// ["R1 ×1", "R3 ×2"], or ["No confident finding"], or ["2 findings"] when only a count is known.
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
