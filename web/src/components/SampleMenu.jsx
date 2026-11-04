// "Load sample ▾": a small menu of sample inputs for the editor toolbar.
// Choosing one hands its code to onPick; the editor stays freely editable.
import { useEffect, useRef, useState } from 'react';

export default function SampleMenu({ label, samples, onPick }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const triggerRef = useRef(null);
  const itemRefs = useRef([]);

  // Close on a click outside the menu.
  useEffect(() => {
    if (!open) return undefined;
    function onPointerDown(event) {
      if (!rootRef.current?.contains(event.target)) setOpen(false);
    }
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [open]);

  // Opening moves focus to the first sample, for keyboard users.
  useEffect(() => {
    if (open) itemRefs.current[0]?.focus();
  }, [open]);

  function close() {
    setOpen(false);
    triggerRef.current?.focus();
  }

  function pick(sample) {
    onPick(sample.code);
    close();
  }

  function onMenuKeyDown(event) {
    const items = itemRefs.current.filter(Boolean);
    const index = items.indexOf(document.activeElement);
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      items[(index + step + items.length) % items.length]?.focus();
    } else if (event.key === 'Tab') {
      setOpen(false);
    }
  }

  return (
    <span className="sample-menu" ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        className="button button--text"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {label} <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="sample-menu__list" role="menu" aria-label={label} onKeyDown={onMenuKeyDown}>
          {samples.map((sample, index) => (
            <button
              key={sample.id}
              ref={(element) => {
                itemRefs.current[index] = element;
              }}
              type="button"
              role="menuitem"
              className="sample-menu__item"
              onClick={() => pick(sample)}
            >
              <span className="sample-menu__tag">{sample.tag}</span>
              {' · '}
              {sample.title}
            </button>
          ))}
        </div>
      )}
    </span>
  );
}
