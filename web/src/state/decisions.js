// A decision on one finding, as kept in the app state and the saved History.
// Mock mode (and checks saved before reasons were kept) store a plain string,
// 'accepted' or 'dismissed'; live mode stores { decision, reason }. Read every
// value through decisionOf, which accepts both.

export function decisionOf(value) {
  if (value === 'accepted' || value === 'dismissed') return { decision: value, reason: null };
  if (value && (value.decision === 'accepted' || value.decision === 'dismissed')) {
    return { decision: value.decision, reason: typeof value.reason === 'string' ? value.reason : null };
  }
  return null;
}

// Every decision of one check, as { decision, reason } (undone ones left out).
export function decisionsOfCheck(decisions, checkId) {
  return Object.values(decisions[checkId] ?? {})
    .map(decisionOf)
    .filter(Boolean);
}
