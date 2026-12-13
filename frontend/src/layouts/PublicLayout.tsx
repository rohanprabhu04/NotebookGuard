import { Link, Outlet } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { Button } from '../components/common/Button';
import { NotebookGuardLogo } from '../components/common/NotebookGuardLogo';
import { useWorkspace } from '../context/WorkspaceContext';

export function PublicLayout() {
  const { mockMode } = useWorkspace();

  return (
    <div className="min-h-screen bg-[#F6F4EE] text-[#14181F] flex flex-col">
      {mockMode ? (
        <div className="border-b border-[#E7C675] bg-[#FEF7E6] px-4 py-1.5 text-center font-mono text-[11px] font-medium text-[#7C4706]">
          MOCK MODE ACTIVE — Simulated fixtures matching BACKEND.md DTOs. Toggle to Live API in Diagnostics.
        </div>
      ) : null}

      <header className="sticky top-0 z-30 border-b border-[#DED8C8] bg-[#F6F4EE]/92 backdrop-blur-sm">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-4 sm:px-6 lg:px-8">
          <Link
            to="/"
            className="rounded-lg focus-visible:outline-2 focus-visible:outline-[#163E72]"
          >
            <NotebookGuardLogo />
          </Link>

          <nav
            aria-label="Landing navigation"
            className="hidden items-center gap-8 text-sm font-medium text-[#47505E] md:flex"
          >
            <a href="#home" className="hover:text-[#14181F] transition-colors">
              Home
            </a>
            <a href="#features" className="hover:text-[#14181F] transition-colors">
              Features
            </a>
            <a href="#workflow" className="hover:text-[#14181F] transition-colors">
              Workflow
            </a>
            <a href="#about" className="hover:text-[#14181F] transition-colors">
              About
            </a>
          </nav>

          <div className="flex items-center gap-3">
            <Link
              to="/dashboard"
              className="hidden text-sm font-medium text-[#47505E] hover:text-[#14181F] sm:inline-block"
            >
              Audit Ledger
            </Link>
            <Link to="/upload">
              <Button variant="signal" size="sm" icon={<ArrowRight className="h-3.5 w-3.5" />}>
                Begin Audit
              </Button>
            </Link>
          </div>
        </div>
      </header>

      <main className="flex-1">
        <Outlet />
      </main>

      <footer className="border-t border-[#DED8C8] bg-[#EFECE3] py-10">
        <div className="mx-auto flex max-w-7xl flex-col gap-6 px-4 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
          <div className="space-y-1">
            <div className="font-editorial text-base font-semibold text-[#14181F]">
              NotebookGuard
            </div>
            <p className="text-xs text-[#5D6675]">
              Scientific notebook auditing · Deterministic analysis · Human-approved repairs ·
              Isolated execution verification
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-6 text-xs font-medium text-[#47505E]">
            <Link to="/upload" className="hover:text-[#14181F]">
              Begin Audit
            </Link>
            <Link to="/dashboard" className="hover:text-[#14181F]">
              Audit Ledger
            </Link>
            <Link to="/history" className="hover:text-[#14181F]">
              History
            </Link>
            <Link to="/settings" className="hover:text-[#14181F]">
              Diagnostics
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
