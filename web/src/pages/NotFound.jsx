// An address the app does not know: say so instead of quietly showing another page.
import { Compass } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router';
import EmptyState from '../components/EmptyState.jsx';

export default function NotFound() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  return (
    <div className="page">
      <header className="page__header">
        <h1>Page not found</h1>
      </header>
      <EmptyState
        title="There is no page at this address"
        icon={<Compass size={28} aria-hidden="true" />}
        action={
          <button type="button" className="button button--primary" onClick={() => navigate('/')}>
            Go to New check
          </button>
        }
      >
        <p>
          <code>{pathname}</code> is not a page of ContextGuard. Use the menu on the left, or start a new check.
        </p>
      </EmptyState>
    </div>
  );
}
