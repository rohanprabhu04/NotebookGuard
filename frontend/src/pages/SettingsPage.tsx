import { RefreshCw, Server, ShieldAlert, Sliders } from 'lucide-react';
import toast from 'react-hot-toast';
import { API_BASE_URL } from '../api/client';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { useWorkspace } from '../context/WorkspaceContext';
import { useHealth } from '../hooks/useHealth';
import { mockService } from '../mocks/mockService';

export function SettingsPage() {
  const {
    mockMode,
    setMockMode,
    pollingIntervalMs,
    setPollingIntervalMs,
    resetSelection,
  } = useWorkspace();
  const { data: health, isFetching, isError, refetch } = useHealth();

  return (
    <div className="space-y-6">
      <div className="border-b border-[#DED8C8] pb-4">
        <div className="font-mono text-[11px] font-medium uppercase tracking-widest text-[#163E72]">
          Environment &amp; Integration
        </div>
        <h1 className="mt-1 font-editorial text-3xl font-medium text-[#14181F]">
          Client Diagnostics &amp; API Mode
        </h1>
        <p className="mt-1 text-xs text-[#5D6675]">
          Inspect backend connectivity and switch between simulated mock fixtures and the live
          Flask API. Credentials and sandbox policies remain strictly on the backend.
        </p>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[#14181F] flex items-center gap-2">
              <Server className="h-4 w-4 text-[#163E72]" />
              Backend API Connection
            </h2>
            <Button
              size="sm"
              variant="secondary"
              loading={isFetching}
              onClick={() => void refetch()}
              icon={<RefreshCw className="h-3.5 w-3.5" />}
            >
              Check /health
            </Button>
          </div>

          <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3 text-xs">
            <div className="text-[#5D6675]">Configured Base URL (VITE_API_BASE_URL)</div>
            <div className="mt-1 font-mono font-medium text-[#14181F]">{API_BASE_URL}</div>
          </div>

          <div className="grid grid-cols-3 gap-3 text-xs">
            <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
              <div className="text-[#5D6675]">API Status</div>
              <div className="mt-1.5">
                {mockMode ? (
                  <Badge tone="amber">Simulated</Badge>
                ) : isError ? (
                  <Badge tone="red">Unreachable</Badge>
                ) : (
                  <Badge tone="emerald">{health?.status ?? 'Checking'}</Badge>
                )}
              </div>
            </div>

            <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
              <div className="text-[#5D6675]">Docker Sandbox</div>
              <div className="mt-1.5">
                <Badge tone={health?.sandbox_available ? 'emerald' : 'amber'}>
                  {health?.sandbox_available ? 'Available' : 'Unavailable'}
                </Badge>
              </div>
            </div>

            <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
              <div className="text-[#5D6675]">Agnes AI</div>
              <div className="mt-1.5">
                <Badge tone={health?.ai_configured ? 'indigo' : 'neutral'}>
                  {health?.ai_configured ? 'Configured' : 'Not Configured'}
                </Badge>
              </div>
            </div>
          </div>
        </Card>

        <Card className="space-y-4">
          <h2 className="text-sm font-semibold text-[#14181F] flex items-center gap-2">
            <Sliders className="h-4 w-4 text-[#163E72]" />
            Data Source &amp; Polling
          </h2>

          <div className="flex items-start justify-between gap-4 rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-4">
            <div className="space-y-1 text-xs">
              <div className="font-semibold text-[#14181F] flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-[#B45309]" />
                Development Mock Mode
              </div>
              <p className="text-[#5D6675] leading-relaxed">
                Uses local simulated fixtures matching <code>BACKEND.md</code> DTOs when the Flask
                backend is not running. Disable for live integration testing.
              </p>
            </div>
            <label className="inline-flex items-center gap-2 text-xs font-medium cursor-pointer shrink-0">
              <input
                type="checkbox"
                checked={mockMode}
                onChange={(e) => {
                  setMockMode(e.target.checked);
                  toast.success(
                    e.target.checked ? 'Switched to Mock Mode' : 'Switched to Live Flask API',
                  );
                }}
                className="h-4 w-4 accent-[#163E72]"
              />
              <span>{mockMode ? 'Enabled' : 'Disabled'}</span>
            </label>
          </div>

          {mockMode ? (
            <div className="flex items-center justify-between rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3.5 text-xs">
              <span className="text-[#333B48]">Reset simulated mock notebooks &amp; runs</span>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  mockService.reset();
                  resetSelection();
                  toast.success('Mock fixtures reset');
                }}
              >
                Reset Mock Data
              </Button>
            </div>
          ) : null}

          <div className="space-y-2 rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3.5 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-[#333B48]">Job Polling Interval (BACKEND.md: 1–2s)</span>
              <span className="font-mono text-[#14181F]">{pollingIntervalMs} ms</span>
            </div>
            <input
              type="range"
              min={1000}
              max={3000}
              step={250}
              value={pollingIntervalMs}
              onChange={(e) => setPollingIntervalMs(Number(e.target.value))}
              aria-label="Job polling interval in milliseconds"
              className="w-full accent-[#163E72]"
            />
          </div>
        </Card>
      </div>
    </div>
  );
}
