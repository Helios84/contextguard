// Live mode only: a strip under the top bar while the backend is not
// reachable. Mock mode (the Vercel site) never has a backend, so never shows it.
import { Info, RefreshCw } from 'lucide-react';
import { useAppState } from '../state/AppState.jsx';

export default function OfflineBanner() {
  const { isLive, backend, connectBackend } = useAppState();
  if (!isLive || backend.status !== 'unreachable') return null;

  return (
    <div className="offline-banner">
      <Info size={17} aria-hidden="true" />
      <span>The backend is not running, so live checks are paused. Start it on this computer, then reconnect.</span>
      <button type="button" className="button button--text" onClick={connectBackend}>
        Reconnect <RefreshCw size={14} aria-hidden="true" />
      </button>
    </div>
  );
}
