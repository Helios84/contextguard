// Shows code with line numbers and marks the lines that have findings.
// `marks` maps a line number to { kind, ruleIds }; a mark with no ruleIds
// highlights the line without a label. `firstLine` is the number of the
// first line, for an excerpt taken from the middle of a file. `addedLines`
// (a Set of line numbers) highlights the lines a diff adds.
export default function CodePanel({ code, title, marks = {}, isDiff = false, firstLine = 1, addedLines = null }) {
  const lines = code.split('\n');
  return (
    <figure className="code-panel">
      <figcaption className="code-panel__title">{title}</figcaption>
      <pre className="code-panel__body">
        {lines.map((text, index) => {
          const number = firstLine + index;
          const mark = marks[number];
          const classes = ['code-line'];
          if (isDiff && text.startsWith('+') && !text.startsWith('+++')) classes.push('code-line--added');
          if (isDiff && text.startsWith('-') && !text.startsWith('---')) classes.push('code-line--removed');
          if (addedLines?.has(number)) classes.push('code-line--added');
          if (mark) classes.push(`code-line--${mark.kind}`);
          return (
            <div className={classes.join(' ')} key={number} data-line={number}>
              <span className="code-line__number" aria-hidden="true">{number}</span>
              <code className="code-line__text">{text || ' '}</code>
              {mark?.ruleIds?.length > 0 && <span className="code-line__mark">{mark.ruleIds.join(', ')}</span>}
            </div>
          );
        })}
      </pre>
    </figure>
  );
}
