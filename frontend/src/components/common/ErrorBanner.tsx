import { AlertTriangle, RefreshCw } from 'lucide-react';
import { NotebookGuardApiError } from '../../api/client';
import { Button } from './Button';

export interface ErrorBannerProps {
  error: unknown;
  title?: string;
  onRetry?: () => void;
}

export function ErrorBanner({ error, title = 'Operation failed', onRetry }: ErrorBannerProps) {
  const code = error instanceof NotebookGuardApiError ? error.code : null;
  const message =
    error instanceof Error
      ? error.message
      : typeof error === 'string'
        ? error
        : 'An unexpected error occurred.';

  return (
    <div
      role="alert"
      className="flex flex-col gap-3 rounded-xl border border-[#FCA5A5] bg-[#FEF2F2] p-4 text-sm text-[#7F1D1D] sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[#B91C1C]" aria-hidden="true" />
        <div>
          <div className="flex flex-wrap items-center gap-2 font-semibold text-[#7F1D1D]">
            <span>{title}</span>
            {code ? (
              <span className="rounded border border-[#FECACA] bg-white px-1.5 py-0.5 font-mono text-[11px] text-[#991B1B]">
                {code}
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 text-[#991B1B]">{message}</p>
        </div>
      </div>
      {onRetry ? (
        <Button
          variant="secondary"
          size="sm"
          onClick={onRetry}
          icon={<RefreshCw className="h-3.5 w-3.5" />}
        >
          Retry
        </Button>
      ) : null}
    </div>
  );
}
