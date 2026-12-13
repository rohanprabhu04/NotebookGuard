import { NavLink } from 'react-router-dom';
import {
  Activity,
  CheckSquare,
  FileCode2,
  FileText,
  Search,
  ShieldCheck,
} from 'lucide-react';
import type { ID } from '../../types/api';

interface NotebookWorkflowBarProps {
  notebookId: ID;
}

export function NotebookWorkflowBar({ notebookId }: NotebookWorkflowBarProps) {
  const base = `/notebooks/${encodeURIComponent(notebookId)}`;

  const steps = [
    { label: '1. Workspace', to: base, icon: FileCode2, end: true },
    { label: '2. Analysis', to: `${base}/analysis`, icon: Activity },
    { label: '3. Issues', to: `${base}/findings`, icon: Search },
    { label: '4. Review Fixes', to: `${base}/review`, icon: CheckSquare },
    { label: '5. Execute & Verify', to: `${base}/verification`, icon: ShieldCheck },
    { label: '6. Audit Report', to: `${base}/reports`, icon: FileText },
  ];

  return (
    <nav
      aria-label="Notebook audit stages"
      className="flex items-center gap-1 overflow-x-auto rounded-xl border border-[#DED8C8] bg-[#FCFBF8] p-1.5"
    >
      {steps.map((step) => {
        const Icon = step.icon;
        return (
          <NavLink
            key={step.label}
            to={step.to}
            end={step.end}
            className={({ isActive }) =>
              `inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                isActive
                  ? 'bg-[#14181F] text-[#FCFBF8] shadow-xs'
                  : 'text-[#5D6675] hover:bg-[#ECE8DC] hover:text-[#14181F]'
              }`
            }
          >
            <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{step.label}</span>
          </NavLink>
        );
      })}
    </nav>
  );
}
