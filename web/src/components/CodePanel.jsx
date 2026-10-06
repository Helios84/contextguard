// Shows the checked input with line numbers and marks the lines that have findings.
// `marks` maps a line number to { kind, ruleIds }.
export default function CodePanel({ code, title, marks = {}, isDiff = false }) {
  const lines = code.split('\n');
  return (
    <figure className="code-panel">
      <figcaption className="code-panel__title">{title}</figcaption>
      <pre className="code-panel__body">
        {lines.map((text, index) => {
          const number = index + 1;
          const mark = marks[number];
          const classes = ['code-line'];
          if (isDiff && text.startsWith('+') && !text.startsWith('+++')) classes.push('code-line--added');
          if (isDiff && text.startsWith('-') && !text.startsWith('---')) classes.push('code-line--removed');
          if (mark) classes.push(`code-line--${mark.kind}`);
          return (
            <div className={classes.join(' ')} key={number}>
              <span className="code-line__number" aria-hidden="true">{number}</span>
              <code className="code-line__text">{text || ' '}</code>
              {mark && <span className="code-line__mark">{mark.ruleIds.join(', ')}</span>}
            </div>
          );
        })}
      </pre>
    </figure>
  );
}
