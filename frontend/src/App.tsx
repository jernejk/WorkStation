import { Component, createElement, lazy, Suspense, useEffect, type ComponentProps, type ComponentType, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import HelpPage from "./components/Help";
import Layout from "./components/Layout";
import LoadProblem from "./components/LoadProblem";
import { PrepProvider } from "./components/MeetingPrep";
import { DrawerProvider } from "./components/ThreadDrawer";
import { useApi } from "./lib/useApi";

// Today uses TopicDetail, and the layout already includes help and credit meters.
import TodayPage from "./pages/TodayPage";
import TokenBurnPage from "./pages/TokenBurnPage";
import TopicsPage from "./pages/TopicsPage";

const loading = <p className="text-sm text-slate-500 dark:text-slate-400">Loading…</p>;
let unanswered = false; // a page's code couldn't load because WorkStation wasn't answering

/**
 * A page's own code couldn't load. When WorkStation isn't answering, wait for it and then load the window again: if it
 * stopped to update, this window needs the new files anyway. An open panel can hold an unsaved email, so then the person
 * chooses when. Otherwise an update replaced the file while the window was open.
 */
function PageProblem() {
  const { data, error, reload } = useApi("/api/status");
  const again = !!data && !error && unanswered && !document.querySelector('[role="dialog"]');
  useEffect(() => {
    if (error) unanswered = true;
    if (again) window.location.reload();
  }, [again, error]);
  if (error) return <LoadProblem error={error} reload={reload} />;
  if (!data || again) return loading;
  return (
    <div role="alert" className="card space-y-3 p-5">
      <p>This page couldn’t load. Reload WorkStation to try again.</p>
      <button type="button" className="btn-primary px-3 py-1.5" onClick={() => window.location.reload()}>
        Reload WorkStation
      </button>
    </div>
  );
}

class PageBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    return this.state.failed ? <PageProblem /> : this.props.children;
  }
}

function lazyPage<T extends ComponentType>(load: () => Promise<{ default: T }>) {
  const Page = lazy(load);
  return function LazyPage(props: ComponentProps<typeof Page>) {
    return (
      <PageBoundary>
        <Suspense fallback={loading}>{createElement(Page, props)}</Suspense>
      </PageBoundary>
    );
  };
}

const AboutMePage = lazyPage(() => import("./pages/AboutMePage"));
const AboutPage = lazyPage(() => import("./pages/AboutPage"));
const AskPage = lazyPage(() => import("./pages/AskPage"));
const AsksPage = lazyPage(() => import("./pages/AsksPage"));
const ConversationsPage = lazyPage(() => import("./pages/ConversationsPage"));
const CopilotPage = lazyPage(() => import("./pages/CopilotPage"));
const DoneForYouPage = lazyPage(() => import("./pages/DoneForYouPage"));
const FilesPage = lazyPage(() => import("./pages/FilesPage"));
const NameCrimesPage = lazyPage(() => import("./pages/NameCrimesPage"));
const PatternsPage = lazyPage(() => import("./pages/PatternsPage"));
const PeoplePage = lazyPage(() => import("./pages/PeoplePage"));
const ProjectPage = lazyPage(() => import("./pages/ProjectPage"));
const SearchPage = lazyPage(() => import("./pages/SearchPage"));
const SettingsPage = lazyPage(() => import("./pages/SettingsPage"));
const SetupPage = lazyPage(() => import("./pages/SetupPage"));

function LegacyProject() {
  return <Navigate to={`/topics/${useParams().id}`} replace />;
}

export default function App() {
  const { pathname } = useLocation();
  const { data: setup } = useApi<{ needed: boolean }>("/api/setup");
  if (pathname === "/setup") return <SetupPage />;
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
          <Route path="/patterns" element={<PatternsPage />} />
          <Route path="/name-crimes" element={<NameCrimesPage />} />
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
