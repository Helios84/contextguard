// Sidebar status: mock mode, or whether the local backend answers.
import { START_COMMAND } from '../api/backend.js';
import { DEMO_SOURCE } from '../api/demoBackend.js';
import { useAppState } from '../state/AppState.jsx';
import { formatDay } from '../utils/format.js';

function Line({ tone, children, titleClass = '' }) {
  return (
    <p className={`backend-status__line backend-status__line--${tone}`}>
      <i className="connection__dot" aria-hidden="true" />
      <span className={titleClass}>{children}</span>
    </p>
  );
}

export default function BackendStatus() {
  const { backend, connectBackend } = useAppState();

  if (backend.status === 'mock') {
    return (
      <div className="backend-status">
        <Line tone="demo">Demo · saved results</Line>
        <p className="status__hint">
          Saved results of a real run on {formatDay(DEMO_SOURCE.ran_at)}. Nothing is sent.
        </p>
      </div>
    );
  }
  if (backend.status === 'connecting') {
    return (
      <div className="backend-status">
        <Line tone="waiting">Connecting to backend…</Line>
      </div>
    );
  }
  if (backend.status === 'connected') {
    return (
      <div className="backend-status">
        <Line tone="ok">Backend connected</Line>
      </div>
    );
  }
  return (
    <div className="backend-status status">
      <Line tone="down" titleClass="status__title">
        Backend not reachable
      </Line>
      <p className="status__hint">
        Start it with <code>{START_COMMAND}</code>
      </p>
      <button type="button" className="button button--text" onClick={connectBackend}>
        Retry
      </button>
    </div>
  );
}
