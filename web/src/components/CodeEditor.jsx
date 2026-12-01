// The input editor: a plain textarea with line numbers beside it, no line
// wrapping (long lines scroll sideways, so Python indentation stays readable)
// and a monospace font. The numbers scroll with the text.
import { useRef } from 'react';

export default function CodeEditor({ value, onChange, label, placeholder, rows, inputRef }) {
  const gutterRef = useRef(null);
  const count = Math.max(value.split('\n').length, 1);
  const numbers = Array.from({ length: count }, (_, index) => index + 1).join('\n');

  return (
    <div className="code-editor">
      <pre className="code-editor__gutter" ref={gutterRef} aria-hidden="true">
        {numbers}
      </pre>
      <textarea
        ref={inputRef}
        className="editor__input code-editor__input"
        aria-label={label}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onScroll={(event) => {
          if (gutterRef.current) gutterRef.current.scrollTop = event.currentTarget.scrollTop;
        }}
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        wrap="off"
        rows={rows}
        placeholder={placeholder}
      />
    </div>
  );
}
