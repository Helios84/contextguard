// Top bar: where you are (project › page), the connection state in live mode,
// the theme switch, and in mock mode an honest "Demo · saved results" badge.
import { ChevronRight, Moon, Sun } from 'lucide-react';
import { useLocation } from 'react-router';
import { useAppState } from '../state/AppState.jsx';
import { useProjectInfo } from '../state/projectInfo.js';
import { useTheme } from '../state/useTheme.js';

const PAGE_NAMES = {
  '/': 'New check',
  '/results': 'Results',
  '/rules': 'Rules',
  '/history': 'History',
  '/evaluation': 'Evaluation',
};

// Short labels here; the sidebar status block has the full wording.
const CONNECTION = {
  connecting: { tone: 'waiting', label: 'Connecting…' },
  connected: { tone: 'ok', label: 'Live checks' },
  unreachable: { tone: 'down', label: 'Offline' },
};

export default function Topbar() {
  const { pathname } = useLocation();
  const { backend } = useAppState();
  const project = useProjectInfo();
  const { theme, toggleTheme } = useTheme();
  const connection = CONNECTION[backend.status];
  const nextTheme = theme === 'dark' ? 'light' : 'dark';
  const page = PAGE_NAMES[pathname] ?? (pathname.startsWith('/results/') ? 'Results' : 'Page not found');

  return (
    <header className="topbar">
      <nav className="breadcrumb" aria-label="Breadcrumb">
        <span className="breadcrumb__project">{project.label}</span>
        <ChevronRight size={13} aria-hidden="true" className="breadcrumb__chevron" />
        <span className="breadcrumb__page" aria-current="page">
          {page}
        </span>
      </nav>

      <div className="topbar__actions">
        {connection && (
          <span className={`connection connection--${connection.tone}`}>
            <i className="connection__dot" aria-hidden="true" />
            <span className="connection__label">{connection.label}</span>
          </span>
        )}
        <button
          type="button"
          className="icon-button"
          onClick={toggleTheme}
          aria-label={`Switch to ${nextTheme} theme`}
          title={`Switch to ${nextTheme} theme`}
        >
          {theme === 'dark' ? <Sun size={17} aria-hidden="true" /> : <Moon size={17} aria-hidden="true" />}
        </button>
        {backend.status === 'mock' && (
          <>
            <span className="topbar__divider" aria-hidden="true" />
            <span className="badge badge--demo">Demo · saved results</span>
          </>
        )}
      </div>
    </header>
  );
}
