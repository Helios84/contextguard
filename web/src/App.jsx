// Layout: the sidebar, the top bar, the current screen, and the toast.
import { Route, Routes } from 'react-router';
import OfflineBanner from './components/OfflineBanner.jsx';
import Sidebar from './components/Sidebar.jsx';
import Toast from './components/Toast.jsx';
import Topbar from './components/Topbar.jsx';
import Evaluation from './pages/Evaluation.jsx';
import History from './pages/History.jsx';
import NewCheck from './pages/NewCheck.jsx';
import NotFound from './pages/NotFound.jsx';
import Results from './pages/Results.jsx';
import Rules from './pages/Rules.jsx';

export default function App() {
  return (
    <div className="app">
      <Sidebar />

      <div className="app__content">
        <Topbar />
        <OfflineBanner />
        <main className="main">
          <Routes>
            <Route path="/" element={<NewCheck />} />
            <Route path="/results" element={<Results />} />
            <Route path="/results/:checkId" element={<Results />} />
            <Route path="/rules" element={<Rules />} />
            <Route path="/history" element={<History />} />
            <Route path="/evaluation" element={<Evaluation />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </main>
      </div>

      <Toast />
    </div>
  );
}
