// Welcome card at the top of New check: a short pitch on the left and, on
// the right, a CSS-only picture of project rules linked to a code card.
import { ArrowRight, FileDiff, ScanLine, ScrollText, SquarePen } from 'lucide-react';

function Illustration({ repository, ruleCount }) {
  const rules = ruleCount == null ? 'Conventions' : `${ruleCount} conventions`;
  return (
    <div className="hero__art" aria-hidden="true">
      <div className="hero__grid" />
      <div className="art-card art-card--context">
        <span className="art-card__icon">
          <ScrollText size={17} />
        </span>
        <span className="art-card__text">
          <strong>Project rules</strong>
          <span>
            {rules} from {repository}
          </span>
        </span>
        <span className="art-card__lines">
          <i />
          <i />
          <i />
        </span>
      </div>
      <div className="art-connector" />
      <div className="art-card art-card--code">
        <div className="art-card__bar">
          <i />
          <i />
          <i />
          <span>pasted snippet</span>
        </div>
        <div className="art-code">
          <p>
            <span>01</span>
            <i className="art-code--purple" />
            <i />
          </p>
          <p className="art-code__cited">
            <span>02</span>
            <i className="art-code--green" />
            <i className="art-code--short" />
          </p>
          <p>
            <span>03</span>
            <i />
            <i className="art-code--short art-code--orange" />
          </p>
          <p>
            <span>04</span>
            <i className="art-code--short" />
          </p>
        </div>
      </div>
      <p className="hero__caption">
        <ScanLine size={16} />
        <span>Evidence starts with context.</span>
      </p>
    </div>
  );
}

export default function Hero({ repository, ruleCount, onSnippet, onDiff }) {
  return (
    <section className="hero" aria-label="About ContextGuard">
      <div className="hero__copy">
        <p className="eyebrow">
          <span aria-hidden="true" /> CONTEXT BEFORE CONCLUSIONS
        </p>
        <p className="hero__title">
          Good code belongs
          <br />
          in context.
        </p>
        <p className="hero__subtitle">
          Paste a snippet and see where it breaks this project&rsquo;s written rules, with evidence from the
          project&rsquo;s own files.
        </p>
        <div className="button-row">
          <button type="button" className="button button--primary" onClick={onSnippet}>
            <SquarePen size={16} aria-hidden="true" /> Check a snippet
          </button>
          <button type="button" className="button button--secondary" onClick={onDiff}>
            <FileDiff size={16} aria-hidden="true" /> Paste a diff
            <ArrowRight size={14} aria-hidden="true" />
          </button>
        </div>
      </div>
      <Illustration repository={repository} ruleCount={ruleCount} />
    </section>
  );
}
