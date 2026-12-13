import { useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckSquare,
  Cpu,
  FileCode2,
  FileText,
  History,
  LayoutGrid,
  Menu,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  UploadCloud,
  X,
} from 'lucide-react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { Badge } from '../components/common/Badge';
import { NotebookGuardLogo } from '../components/common/NotebookGuardLogo';
import { useWorkspace } from '../context/WorkspaceContext';
import { useHealth } from '../hooks/useHealth';
import { useNotebook } from '../hooks/useNotebookWorkflow';
import { shortHash } from '../utils/formatters';

interface NavItem {
  label: string;
  to: string;
  icon: React.ComponentType<{ className?: string }>;
  requiresNotebook?: boolean;
}

export function AppLayout() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const { notebookId, versionId, mockMode, searchQuery, setSearchQuery } = useWorkspace();
  const { data: health, isError: healthError } = useHealth();
  const { data: activeNotebook } = useNotebook(notebookId);
  const location = useLocation();

  const nbBase = notebookId ? `/notebooks/${encodeURIComponent(notebookId)}` : null;

  const navItems: NavItem[] = [
    { label: 'Audit Overview', to: '/dashboard', icon: LayoutGrid },
    { label: 'Upload Notebook', to: '/upload', icon: UploadCloud },
    {
      label: 'Workspace',
      to: nbBase ?? '/workspace',
      icon: FileCode2,
      requiresNotebook: true,
    },
    {
      label: 'Analysis',
      to: nbBase ? `${nbBase}/analysis` : '/analysis',
      icon: Activity,
      requiresNotebook: true,
    },
    {
      label: 'Issues',
      to: nbBase ? `${nbBase}/findings` : '/findings',
      icon: Search,
      requiresNotebook: true,
    },
    {
      label: 'Review Repairs',
      to: nbBase ? `${nbBase}/review` : '/review',
      icon: CheckSquare,
      requiresNotebook: true,
    },
    {
      label: 'Verification',
      to: nbBase ? `${nbBase}/verification` : '/verification',
      icon: ShieldCheck,
      requiresNotebook: true,
    },
    {
      label: 'Audit Report',
      to: nbBase ? `${nbBase}/reports` : '/reports',
      icon: FileText,
      requiresNotebook: true,
    },
    { label: 'History', to: '/history', icon: History },
    { label: 'Diagnostics', to: '/settings', icon: Settings },
  ];

  const renderRailLinks = (expandedOnlyOnHover: boolean, onNavigate?: () => void) => (
    <nav aria-label="Workspace navigation" className="space-y-1 px-2.5 py-3">
      {navItems.map((item) => {
        const Icon = item.icon;
        const isWorkspaceRoot =
          item.label === 'Workspace' &&
          nbBase !== null &&
          location.pathname === nbBase;

        return (
          <NavLink
            key={item.label}
            to={item.to}
            end={item.label === 'Workspace'}
            onClick={onNavigate}
            title={item.label}
            className={({ isActive }) => {
              const active = isActive || isWorkspaceRoot;
              return `group/link flex h-10 items-center rounded-lg px-3 text-sm font-medium transition-colors whitespace-nowrap overflow-hidden ${
                active
                  ? 'bg-[#14181F] text-[#FCFBF8] shadow-xs'
                  : 'text-[#47505E] hover:bg-[#ECE8DC] hover:text-[#14181F]'
              }`;
            }}
          >
            <Icon className="h-[18px] w-[18px] shrink-0" aria-hidden="true" />
            <span
              className={`ml-3 flex-1 truncate transition-opacity duration-150 ${
                expandedOnlyOnHover
                  ? 'opacity-0 group-hover/rail:opacity-100 group-focus-within/rail:opacity-100'
                  : 'opacity-100'
              }`}
            >
              {item.label}
            </span>
            {item.requiresNotebook && !notebookId ? (
              <span
                className={`ml-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#B8AF99] transition-opacity duration-150 ${
                  expandedOnlyOnHover
                    ? 'opacity-0 group-hover/rail:opacity-100 group-focus-within/rail:opacity-100'
                    : 'opacity-100'
                }`}
                title="Select a notebook first"
              />
            ) : null}
          </NavLink>
        );
      })}
    </nav>
  );

  return (
    <div className="min-h-screen bg-[#F6F4EE] text-[#14181F]">
      {/* Desktop Hover-Expandable Icon Rail (icons visible by default; expands on hover/focus) */}
      <aside
        aria-label="Collapsible navigation rail"
        className="group/rail hidden lg:flex lg:fixed lg:inset-y-0 lg:left-0 lg:z-40 w-[68px] hover:w-64 focus-within:w-64 flex-col border-r border-[#DED8C8] bg-[#FCFBF8]/95 backdrop-blur-sm transition-[width] duration-200 ease-out overflow-hidden shadow-[4px_0_24px_-16px_rgba(20,24,31,0.18)]"
      >
        <div className="flex h-16 items-center px-3.5 border-b border-[#ECE8DC] shrink-0 overflow-hidden">
          <Link
            to="/"
            title="NotebookGuard Home"
            className="flex items-center gap-3 rounded-lg focus-visible:outline-2 focus-visible:outline-[#163E72]"
          >
            <NotebookGuardLogo compact />
            <div className="leading-none opacity-0 transition-opacity duration-150 group-hover/rail:opacity-100 group-focus-within/rail:opacity-100 whitespace-nowrap">
              <div className="font-editorial text-lg font-semibold tracking-tight text-[#14181F]">
                Notebook<span className="text-[#163E72]">Guard</span>
              </div>
              <div className="mt-0.5 font-mono text-[10px] font-medium tracking-[0.14em] text-[#5D6675] uppercase">
                Reproducibility Audit
              </div>
            </div>
          </Link>
        </div>

        <div className="flex-1 overflow-y-auto overflow-x-hidden">
          {renderRailLinks(true)}
        </div>

        <div className="border-t border-[#ECE8DC] p-3 shrink-0 overflow-hidden">
          <div className="flex items-center gap-3 px-1.5 py-1 text-[11px] font-mono text-[#5D6675] whitespace-nowrap">
            <span
              className={`h-2 w-2 shrink-0 rounded-full ${
                mockMode ? 'bg-[#B45309]' : healthError ? 'bg-[#B91C1C]' : 'bg-[#15803D]'
              }`}
            />
            <span className="opacity-0 transition-opacity duration-150 group-hover/rail:opacity-100 group-focus-within/rail:opacity-100">
              {mockMode ? 'MOCK FIXTURES' : 'FLASK API v1'}
            </span>
          </div>
        </div>
      </aside>

      {/* Mobile Sidebar Drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-[#14181F]/40 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 flex w-72 flex-col border-r border-[#DED8C8] bg-[#FCFBF8]">
            <div className="flex h-16 items-center justify-between px-5 border-b border-[#ECE8DC]">
              <NotebookGuardLogo />
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                className="rounded-lg p-1.5 text-[#5D6675] hover:bg-[#ECE8DC] hover:text-[#14181F]"
                aria-label="Close navigation menu"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto">
              {renderRailLinks(false, () => setMobileOpen(false))}
            </div>
          </aside>
        </div>
      ) : null}

      {/* Main Content Column offset cleanly by collapsed icon rail width on desktop */}
      <div className="flex min-h-screen min-w-0 flex-col lg:pl-[68px]">
        {mockMode ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E7C675] bg-[#FEF7E6] px-4 py-1.5 text-xs text-[#7C4706] sm:px-6">
            <span className="flex items-center gap-2 font-medium">
              <ShieldAlert className="h-3.5 w-3.5 text-[#B45309] shrink-0" aria-hidden="true" />
              MOCK MODE ACTIVE — Using simulated fixtures matching BACKEND.md DTOs (not live container execution).
            </span>
            <Link
              to="/settings"
              className="font-mono text-[11px] underline decoration-[#B45309]/60 hover:text-[#14181F] font-medium"
            >
              Switch to Live API
            </Link>
          </div>
        ) : null}

        <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-4 border-b border-[#DED8C8] bg-[#F6F4EE]/92 px-4 backdrop-blur-sm sm:px-6">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-[#D4CDBA] bg-white p-2 text-[#333B48] hover:bg-[#ECE8DC] lg:hidden"
              aria-label="Open navigation menu"
            >
              <Menu className="h-4 w-4" />
            </button>

            <div className="relative w-full max-w-md">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#7C8594]"
                aria-hidden="true"
              />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter notebooks, issues, cell IDs..."
                aria-label="Filter notebooks, issues, cell IDs"
                className="h-9 w-full rounded-lg border border-[#D4CDBA] bg-white pl-9 pr-3 text-sm text-[#14181F] placeholder:text-[#7C8594] focus:border-[#163E72] focus:outline-none"
              />
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            {activeNotebook ? (
              <Link
                to={`/notebooks/${encodeURIComponent(activeNotebook.notebook_id)}`}
                className="hidden items-center gap-2 rounded-lg border border-[#D4CDBA] bg-white px-3 py-1.5 text-xs text-[#14181F] hover:border-[#163E72] xl:flex"
                title={`Active notebook: ${activeNotebook.filename}`}
              >
                <FileCode2 className="h-3.5 w-3.5 text-[#163E72]" aria-hidden="true" />
                <span className="max-w-[170px] truncate font-medium">
                  {activeNotebook.filename}
                </span>
                <span className="font-mono text-[11px] text-[#5D6675]">
                  {shortHash(versionId ?? activeNotebook.current_version_id, 8)}
                </span>
              </Link>
            ) : null}

            {healthError && !mockMode ? (
              <Badge tone="red" title="Flask backend unreachable">
                <AlertCircle className="h-3 w-3" />
                API Offline
              </Badge>
            ) : (
              <div className="hidden items-center gap-2 sm:flex">
                <Badge
                  tone={health?.sandbox_available ? 'emerald' : 'amber'}
                  title="Docker execution sandbox availability"
                >
                  <Cpu className="h-3 w-3" />
                  {health?.sandbox_available ? 'Sandbox Ready' : 'Sandbox Unavailable'}
                </Badge>
                <Badge
                  tone={health?.ai_configured ? 'indigo' : 'neutral'}
                  title="Agnes AI configuration state"
                >
                  {health?.ai_configured ? 'Agnes Configured' : 'Agnes Unconfigured'}
                </Badge>
              </div>
            )}
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8">
          <div className="mx-auto max-w-7xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
