// Sidebar status: mock mode, or whether the local backend answers.
import { START_COMMAND } from '../api/backend.js';
import { useAppState } from '../state/AppState.jsx';

export default function BackendStatus() {
  const { backend, connectBackend } = useAppState();

  if (backend.status === 'mock') {
    return <p className="sidebar__footer">Demo · mock data</p>;
  }
  if (backend.status === 'connecting') {
    return <p className="sidebar__footer status-dot">Connecting to backend…</p>;
  }
  if (backend.status === 'connected') {
    return <p className="sidebar__footer status-dot status--ok">Backend connected</p>;
  }
  return (
    <div className="sidebar__footer status status--down">
      <p className="status__title status-dot">Backend not reachable</p>
      <p className="status__hint">
        Start it with <code>{START_COMMAND}</code>
      </p>
      <button type="button" className="button button--text" onClick={connectBackend}>
        Retry
      </button>
    </div>
  );
}
