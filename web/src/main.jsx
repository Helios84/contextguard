import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
// Inter, bundled with the app: the browser never loads fonts from another site.
import '@fontsource-variable/inter/wght.css';
import App from './App.jsx';
import { AppStateProvider } from './state/AppState.jsx';
import './styles.css';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <AppStateProvider>
        <App />
      </AppStateProvider>
    </BrowserRouter>
  </StrictMode>,
);
