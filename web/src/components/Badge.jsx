// Small colored label. Tones: violation (red), verify and warning (amber),
// success (green), neutral (grey). Colors carry meaning, so use them only for status.
export default function Badge({ tone = 'neutral', children }) {
  return <span className={`badge badge--${tone}`}>{children}</span>;
}
