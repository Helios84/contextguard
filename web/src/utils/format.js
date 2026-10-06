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

export function pluralize(count, word) {
  return `${count} ${word}${count === 1 ? '' : 's'}`;
}
