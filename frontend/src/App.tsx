import { lazy, Suspense } from "react";
import { BrowserRouter, HashRouter, Route, Routes } from "react-router-dom";
import { PreferencesProvider } from "./context/PreferencesContext";
import AppLayout from "./layouts/AppLayout";
import ComparePage from "./pages/ComparePage";
import HistoryPage from "./pages/HistoryPage";
import HomePage from "./pages/HomePage";
import KnowledgePage from "./pages/KnowledgePage";
import NotFoundPage from "./pages/NotFoundPage";
import RunPage from "./pages/RunPage";
import SettingsPage from "./pages/SettingsPage";
import { embedded } from "./services/transport";

const AnalyticsPage = lazy(() => import("./pages/AnalyticsPage"));

const Router = embedded ? HashRouter : BrowserRouter;

export default function App() {
  return (
    <PreferencesProvider>
      <Router>
        <Routes>
          <Route element={<AppLayout />}>
            <Route index element={<HomePage />} />
            <Route path="runs/:id" element={<RunPage />} />
            <Route path="history" element={<HistoryPage />} />
            <Route path="knowledge" element={<KnowledgePage />} />
            <Route path="compare" element={<ComparePage />} />
            <Route path="analytics" element={<Suspense fallback={<p className="text-sm text-muted">Loading charts</p>}><AnalyticsPage /></Suspense>} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </Router>
    </PreferencesProvider>
  );
}
