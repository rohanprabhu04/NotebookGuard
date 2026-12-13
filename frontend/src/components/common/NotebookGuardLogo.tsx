export function NotebookGuardLogo({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <div className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[#14181F]/15 bg-[#14181F] text-[#FCFBF8] shadow-xs">
        <svg
          viewBox="0 0 24 24"
          className="h-5 w-5"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.9"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <rect x="4" y="3" width="13" height="18" rx="2" />
          <path d="M8 7h5" />
          <path d="M8 11h3" />
          <circle cx="17.5" cy="16.5" r="4" fill="#B83B1D" stroke="#FCFBF8" strokeWidth="1.6" />
          <path d="m16 16.5 1 1 2-2" stroke="#FCFBF8" strokeWidth="1.5" />
        </svg>
      </div>
      {!compact ? (
        <div className="leading-none">
          <div className="font-editorial text-lg font-semibold tracking-tight text-[#14181F]">
            Notebook<span className="text-[#163E72]">Guard</span>
          </div>
          <div className="mt-0.5 font-mono text-[10px] font-medium tracking-[0.14em] text-[#5D6675] uppercase">
            Reproducibility Audit
          </div>
        </div>
      ) : null}
    </div>
  );
}
