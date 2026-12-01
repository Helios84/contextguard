// Left sidebar: brand, main navigation with counters, the latest checks,
// and the status block. Under 1020px it narrows to an icon rail.
import {
  Braces,
  ChartColumn,
  FileCode,
  FileDiff,
  GitPullRequest,
  History,
  ListChecks,
  ScrollText,
  ShieldCheck,
  SquarePen,
} from 'lucide-react';
import { NavLink } from 'react-router';
import { useAppState } from '../state/AppState.jsx';
import { useOpenEntry } from '../state/historyEntries.js';
import { useProjectInfo } from '../state/projectInfo.js';
import { checkTitle } from '../utils/checkTitle.js';
import BackendStatus from './BackendStatus.jsx';

const RECENT_COUNT = 4;
const INPUT_ICONS = { snippet: FileCode, diff: FileDiff, pr: GitPullRequest };

export default function Sidebar() {
  const { history } = useAppState();
  const project = useProjectInfo();
  const openEntry = useOpenEntry();

  const items = [
    { to: '/', label: 'New check', icon: SquarePen, end: true },
    { to: '/results', label: 'Results', icon: ListChecks },
    { to: '/rules', label: 'Rules', icon: ScrollText, count: project.ruleCount },
    { to: '/history', label: 'History', icon: History, count: history.length },
    { to: '/evaluation', label: 'Evaluation', icon: ChartColumn },
  ];

  return (
    <aside className="sidebar">
      <div className="sidebar__brand">
        <ShieldCheck size={24} className="sidebar__logo" aria-hidden="true" />
        <span className="sidebar__brand-text">
          <span className="sidebar__name">ContextGuard</span>
          <span className="sidebar__tagline">CODE IN CONTEXT</span>
        </span>
      </div>

      <p className="sidebar__label">WORKSPACE</p>
      <nav aria-label="Main">
        <ul className="nav">
          {items.map(({ to, label, icon: Icon, end, count }) => (
            <li key={to}>
              <NavLink
                to={to}
                end={end}
                title={label}
                className={({ isActive }) => `nav__link ${isActive ? 'nav__link--active' : ''}`}
              >
                <Icon size={18} aria-hidden="true" className="nav__icon" />
                <span className="nav__label">{label}</span>
                {count != null && (
                  <span className="nav__count" aria-hidden="true">
                    {count}
                  </span>
                )}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>

      <section className="recent" aria-label="Recent checks">
        <p className="sidebar__label recent__label">RECENT CHECKS</p>
        {history.length === 0 ? (
          <p className="recent__empty">Your checks will appear here.</p>
        ) : (
          <ul className="recent__list">
            {history.slice(0, RECENT_COUNT).map((entry) => {
              const Icon = INPUT_ICONS[entry.inputType] ?? FileCode;
              const title = checkTitle(entry);
              return (
                <li key={entry.id}>
                  <button type="button" className="recent__item" onClick={() => openEntry(entry)} title={title}>
                    <Icon size={14} aria-hidden="true" className="recent__icon" />
                    <span className="recent__text">{title.replace(/^(Snippet|Diff|Pull request) · /, '')}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <div className="sidebar__bottom">
        <div className="scope-status">
          <Braces size={18} aria-hidden="true" className="scope-status__icon" />
          <div className="scope-status__text">
            <strong>Rule check</strong>
            <small>{project.rulesLine}</small>
          </div>
        </div>
        <BackendStatus />
      </div>
    </aside>
  );
}
