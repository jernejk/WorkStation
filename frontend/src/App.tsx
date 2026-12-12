import { lazy, Suspense } from "react";
import { Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import Layout from "./components/Layout";
import { PrepProvider } from "./components/MeetingPrep";
import { DrawerProvider } from "./components/ThreadDrawer";
import AboutMePage from "./pages/AboutMePage";
import AboutPage from "./pages/AboutPage";
import AskPage from "./pages/AskPage";
import CopilotPage from "./pages/CopilotPage";
import AsksPage from "./pages/AsksPage";
import ConversationsPage from "./pages/ConversationsPage";
import DoneForYouPage from "./pages/DoneForYouPage";
import FilesPage from "./pages/FilesPage";
import PeoplePage from "./pages/PeoplePage";
import ProjectPage from "./pages/ProjectPage";
import SearchPage from "./pages/SearchPage";
import SettingsPage from "./pages/SettingsPage";
import SetupPage from "./pages/SetupPage";
import HelpPage from "./components/Help";
import { useApi } from "./lib/useApi";
import TodayPage from "./pages/TodayPage";
import TokenBurnPage from "./pages/TokenBurnPage";
import TopicsPage from "./pages/TopicsPage";

function LegacyProject() {
  return <Navigate to={`/topics/${useParams().id}`} replace />;
}

// Lazy so recharts only loads when someone visits the page.
const NameCrimesPage = lazy(() => import("./pages/NameCrimesPage"));
const PatternsPage = lazy(() => import("./pages/PatternsPage"));

export default function App() {
  const { pathname } = useLocation();
  // Leaving setup remounts the guard so it reads the completed profile.
  return pathname === "/setup" ? <SetupPage /> : <ConfiguredApp />;
}

function ConfiguredApp() {
  const { data: setup } = useApi<{ needed: boolean }>("/api/setup");
  // A new install has nothing to collect from until it's set up.
  if (setup?.needed) return <Navigate to="/setup" replace />;
  return (
    <DrawerProvider>
      <PrepProvider>
      <Layout>
        <Routes>
          <Route path="/" element={<TodayPage />} />
          <Route path="/asks" element={<AsksPage />} />
          <Route path="/topics" element={<TopicsPage />} />
          <Route path="/topics/:id" element={<ProjectPage key="topic" />} />
          <Route path="/clients/:id" element={<ProjectPage key="client" client />} />
          {/* Old links */}
          <Route path="/projects" element={<Navigate to="/topics" replace />} />
          <Route path="/projects/:id" element={<LegacyProject />} />
          <Route path="/conversations" element={<ConversationsPage />} />
          <Route path="/people" element={<PeoplePage />} />
          <Route path="/files" element={<FilesPage />} />
          <Route
            path="/patterns"
            element={
              <Suspense fallback={<p className="text-sm text-slate-500 dark:text-slate-400">Loading…</p>}>
                <PatternsPage />
              </Suspense>
            }
          />
          <Route
            path="/name-crimes"
            element={
              <Suspense fallback={<p className="text-sm text-slate-500 dark:text-slate-400">Loading…</p>}>
                <NameCrimesPage />
              </Suspense>
            }
          />
          <Route path="/ask" element={<AskPage />} />
          <Route path="/copilot" element={<CopilotPage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="/me" element={<AboutMePage />} />
          <Route path="/done-for-you" element={<DoneForYouPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/token-burn" element={<TokenBurnPage />} />
          <Route path="/help" element={<HelpPage />} />
          <Route path="/about" element={<AboutPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Layout>
      </PrepProvider>
    </DrawerProvider>
  );
}
