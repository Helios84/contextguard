// Centered message used for empty, waiting and error states.
export default function EmptyState({ title, children, action, tone = 'neutral', icon }) {
  return (
    <section className={`empty-state empty-state--${tone}`}>
      {icon && <div className="empty-state__icon">{icon}</div>}
      <h2 className="empty-state__title">{title}</h2>
      {children && <div className="empty-state__body">{children}</div>}
      {action && <div className="empty-state__action">{action}</div>}
    </section>
  );
}
