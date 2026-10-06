// Short message at the bottom of the screen, used for "coming later" notices.
import { useEffect } from 'react';
import { useAppState } from '../state/AppState.jsx';

const VISIBLE_MS = 5000;

export default function Toast() {
  const { toast, closeToast } = useAppState();

  useEffect(() => {
    if (!toast) return undefined;
    const timer = setTimeout(closeToast, VISIBLE_MS);
    return () => clearTimeout(timer);
  }, [toast, closeToast]);

  return (
    <div className="toast-region" role="status" aria-live="polite">
      {toast && (
        <div className="toast" key={toast.id}>
          <span>{toast.message}</span>
          <button type="button" className="toast__close" onClick={closeToast} aria-label="Close message">
            ×
          </button>
        </div>
      )}
    </div>
  );
}
