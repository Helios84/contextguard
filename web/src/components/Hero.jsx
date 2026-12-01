// The welcome band at the top of New check. Before the first check it is a
// short card (title, one sentence, the two start buttons and the counters),
// small enough that the editor and Run check stay on the first screen. After
// the first check it collapses to one line.
import { ArrowRight, FileDiff, SquarePen } from 'lucide-react';

export default function Hero({ compact = false, stats, onSnippet, onDiff }) {
  if (compact) {
    return (
      <section className="hero hero--line" aria-label="About ContextGuard">
        <p className="hero__line">
          <strong>Good code belongs in context.</strong>{' '}
          <span>Findings cite this project&rsquo;s written rules and its own files.</span>
        </p>
        {stats}
      </section>
    );
  }

  return (
    <section className="hero hero--short" aria-label="About ContextGuard">
      <div className="hero__copy">
        <p className="eyebrow">
          <span aria-hidden="true" /> CONTEXT BEFORE CONCLUSIONS
        </p>
        <p className="hero__title">Good code belongs in context.</p>
        <p className="hero__subtitle">
          Paste a snippet and see where it breaks this project&rsquo;s written rules, with evidence from the
          project&rsquo;s own files.
        </p>
      </div>
      <div className="hero__side">
        <div className="button-row">
          <button type="button" className="button button--primary" onClick={onSnippet}>
            <SquarePen size={16} aria-hidden="true" /> Check a snippet
          </button>
          <button type="button" className="button button--secondary" onClick={onDiff}>
            <FileDiff size={16} aria-hidden="true" /> Paste a diff
            <ArrowRight size={14} aria-hidden="true" />
          </button>
        </div>
        {stats}
      </div>
    </section>
  );
}
