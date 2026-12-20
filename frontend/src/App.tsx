import { useEffect, useState } from "react";
import {
  FlaskConical,
  History,
  Library,
  LayoutDashboard,
  Moon,
  Plus,
  Settings,
  Sun,
} from "lucide-react";
import { ThemeProvider, useTheme } from "./context/ThemeContext";
import ResearchPage from "./pages/ResearchPage";
import HistoryPage from "./pages/HistoryPage";
import KnowledgeBasePage from "./pages/KnowledgeBasePage";
import AnalyticsPage from "./pages/AnalyticsPage";
import SettingsPage from "./pages/SettingsPage";
import { api } from "./services/api";

type Page = "research" | "history" | "knowledge" | "analytics" | "settings";

const NAV: { id: Page; label: string; icon: typeof FlaskConical }[] = [
  { id: "research", label: "New Research", icon: Plus },
  { id: "history", label: "Research History", icon: History },
  { id: "knowledge", label: "Knowledge Base", icon: Library },
  { id: "analytics", label: "Analytics", icon: LayoutDashboard },
  { id: "settings", label: "Settings", icon: Settings },
];

const TITLES: Record<Page, string> = {
  research: "Research Workspace",
  history: "Research History",
  knowledge: "Knowledge Base",
  analytics: "Analytics",
  settings: "Settings",
};

function Sidebar({
  page,
  setPage,
  onNew,
}: {
  page: Page;
  setPage: (p: Page) => void;
  onNew: () => void;
}) {
  return (
    <aside className="flex w-56 shrink-0 flex-col border-r border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex items-center gap-2.5 border-b border-zinc-200 px-4 py-4 dark:border-zinc-800">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-sky-500 to-indigo-600 text-sm font-black text-white">
          R
        </div>
        <div className="leading-tight">
          <p className="text-sm font-bold">Agentic RAG</p>
          <p className="text-[10px] text-zinc-400">Research Assistant</p>
        </div>
      </div>
      <nav className="flex-1 space-y-1 p-3">
        {NAV.map((n) => (
          <button
            key={n.id}
            onClick={() => {
              if (n.id === "research") onNew();
              setPage(n.id);
            }}
            className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
              page === n.id
                ? "bg-sky-50 text-sky-700 dark:bg-sky-950/60 dark:text-sky-300"
                : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
            }`}
          >
            <n.icon size={16} />
            {n.label}
          </button>
        ))}
      </nav>
      <div className="border-t border-zinc-200 p-3 text-[10px] text-zinc-400 dark:border-zinc-800">
        LangGraph · multi-source · verifiable citations
      </div>
    </aside>
  );
}

function Header({ page, llmMode }: { page: Page; llmMode: string }) {
  const { theme, toggle } = useTheme();
  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-zinc-200 bg-white px-5 dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex items-center gap-3">
        <h1 className="text-sm font-semibold">{TITLES[page]}</h1>
        <span className="rounded-full border border-zinc-200 px-2 py-0.5 text-[10px] font-medium text-zinc-500 dark:border-zinc-700">
          {llmMode === "openai" ? "gpt model" : "extractive engine"}
        </span>
      </div>
      <button
        onClick={toggle}
        className="rounded-lg border border-zinc-200 p-2 text-zinc-500 transition hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
        title="Toggle theme"
      >
        {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
      </button>
    </header>
  );
}

function Shell() {
  const [page, setPage] = useState<Page>("research");
  const [newKey, setNewKey] = useState(0);
  const [llmMode, setLlmMode] = useState("extractive");

  useEffect(() => {
    api
      .health()
      .then((h) => setLlmMode(h.llm_mode))
      .catch(() => {});
  }, []);

  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar page={page} setPage={setPage} onNew={() => setNewKey((k) => k + 1)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <Header page={page} llmMode={llmMode} />
        <main className="flex-1 overflow-hidden p-5">
          {page === "research" && <ResearchPage key={newKey} />}
          {page === "history" && <HistoryPage />}
          {page === "knowledge" && <KnowledgeBasePage />}
          {page === "analytics" && <AnalyticsPage />}
          {page === "settings" && <SettingsPage />}
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <Shell />
    </ThemeProvider>
  );
}
