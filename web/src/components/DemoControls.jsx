// Visually quiet box for presenter-only controls, so the audience can tell
// them apart from real product controls.
export default function DemoControls({ children }) {
  return (
    <aside className="demo-controls" aria-label="Demo controls">
      <span className="demo-controls__label">Demo controls</span>
      <div className="demo-controls__body">{children}</div>
    </aside>
  );
}
