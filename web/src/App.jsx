// Layout: a sidebar that is always visible, the current screen, and the toast.
import { Navigate, NavLink, Route, Routes } from 'react-router';
import BackendStatus from './components/BackendStatus.jsx';
import Toast from './components/Toast.jsx';
import Evaluation from './pages/Evaluation.jsx';
import History from './pages/History.jsx';
import NewCheck from './pages/NewCheck.jsx';
import Results from './pages/Results.jsx';
import Rules from './pages/Rules.jsx';

const NAV_ITEMS = [
  { to: '/', label: 'New check', end: true },
  { to: '/results', label: 'Results' },
  { to: '/rules', label: 'Rules' },
  { to: '/history', label: 'History' },
  { to: '/evaluation', label: 'Evaluation' },
];

export default function App() {
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="sidebar__brand">
          <span className="sidebar__logo" aria-hidden="true">CG</span>
          <span className="sidebar__name">ContextGuard</span>
        </div>
        <nav aria-label="Main">
          <ul className="nav">
            {NAV_ITEMS.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) => `nav__link ${isActive ? 'nav__link--active' : ''}`}
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <BackendStatus />
      </aside>

      <main className="main">
        <Routes>
          <Route path="/" element={<NewCheck />} />
          <Route path="/results" element={<Results />} />
          <Route path="/rules" element={<Rules />} />
          <Route path="/history" element={<History />} />
          <Route path="/evaluation" element={<Evaluation />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>

      <Toast />
    </div>
  );
}
