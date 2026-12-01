// Formats a Date as "Today, 14:05", "Yesterday, 09:12" or "Oct 3, 16:40".
export function formatTime(date, now = new Date()) {
  const time = date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const dayMs = 24 * 60 * 60 * 1000;
  if (date >= startOfToday) return `Today, ${time}`;
  if (date >= new Date(startOfToday - dayMs)) return `Yesterday, ${time}`;
  const day = date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  return `${day}, ${time}`;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

// "2026-11-30T21:47:31-05:00" → "Nov 30, 2026": the date as written, without
// time-zone surprises.
export function formatDay(iso) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? '');
  return match ? `${MONTHS[Number(match[2]) - 1]} ${Number(match[3])}, ${match[1]}` : 'an unknown date';
}

// "just now", "5 min ago", "3 h ago", "Yesterday", or "Nov 30" for older dates.
export function formatRelative(date, now = new Date()) {
  const minutes = Math.floor((now - date) / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (date >= startOfToday) return `${Math.floor(minutes / 60)} h ago`;
  if (date >= new Date(startOfToday - 24 * 60 * 60 * 1000)) return 'Yesterday';
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

export function pluralize(count, word) {
  return `${count} ${word}${count === 1 ? '' : 's'}`;
}

// Milliseconds as "<1 ms", "48 ms" or "5.2 s"; "—" when not recorded.
export function formatMs(ms) {
  if (ms == null) return '—';
  if (ms < 1) return '<1 ms';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function formatCount(n) {
  return (n ?? 0).toLocaleString('en-US');
}

// "Line 9" or "Lines 9–13".
export function lineRange(start, end) {
  return start === end ? `Line ${start}` : `Lines ${start}–${end}`;
}

// "path:9" or "path:9–13".
export function pathLines(path, start, end) {
  return start === end ? `${path}:${start}` : `${path}:${start}–${end}`;
}
