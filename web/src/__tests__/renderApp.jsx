// Renders the whole app at a given path, with the shared state, for tests.
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App.jsx';
import { AppStateProvider } from '../state/AppState.jsx';

export function renderApp(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppStateProvider>
        <App />
      </AppStateProvider>
    </MemoryRouter>,
  );
}

export function goTo(label) {
  fireEvent.click(screen.getByRole('link', { name: label }));
}

// Runs the loaded sample from New check and waits for its findings (the first
// sample of each tab has one; in mock mode it is a saved result of a real run).
export async function runSampleCheck() {
  fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
  await screen.findAllByRole('article');
}
