import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQueries } from '@tanstack/react-query';
import {
  ArrowUpDown,
  Download,
  FileCode2,
  FolderOpen,
  UploadCloud,
} from 'lucide-react';
import { notebookGuardApi } from '../api/serviceAdapter';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { EmptyState } from '../components/common/EmptyState';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { Spinner } from '../components/common/Spinner';
import { useWorkspace } from '../context/WorkspaceContext';
import { useDownloadArtifact } from '../hooks/useDownloadArtifact';
import { useNotebooksList } from '../hooks/useNotebookWorkflow';
import { formatDateTime, shortHash } from '../utils/formatters';

export function DashboardPage() {
  const navigate = useNavigate();
  const { selectNotebook, searchQuery, mockMode } = useWorkspace();
  const { data, isLoading, isError, error, refetch } = useNotebooksList();
  const { download, downloadingArtifact } = useDownloadArtifact();
  const [sortBy, setSortBy] = useState<'recent' | 'name'>('recent');

  const notebooks = data?.notebooks ?? [];

  const historyQueries = useQueries({
    queries: notebooks.map((nb) => ({
      queryKey: ['history', mockMode, nb.notebook_id],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        notebookGuardApi.getHistory(nb.notebook_id, signal),
      staleTime: 10000,
    })),
  });

  const repairQueries = useQueries({
    queries: notebooks.map((nb, idx) => {
      const h = historyQueries[idx]?.data;
      const latestAnalysis = h?.analyses[h.analyses.length - 1];
      return {
        queryKey: ['repairs', mockMode, nb.notebook_id, latestAnalysis?.analysis_id ?? null],
        queryFn: ({ signal }: { signal: AbortSignal }) =>
          notebookGuardApi.getRepairs(nb.notebook_id, latestAnalysis!.analysis_id, signal),
        enabled: Boolean(latestAnalysis?.analysis_id),
        staleTime: 10000,
      };
    }),
  });

  const summary = useMemo(() => {
    let completedAnalyses = 0;
    let completedExecutions = 0;
    let pendingRepairs = 0;

    for (const hq of historyQueries) {
      if (!hq.data) continue;
      completedAnalyses += hq.data.analyses.length;
      completedExecutions += hq.data.executions.length;
    }
    for (const rq of repairQueries) {
      if (!rq.data) continue;
      pendingRepairs += rq.data.repairs.filter((r) => r.decision === 'pending').length;
    }

    return {
      totalNotebooks: notebooks.length,
      completedAnalyses,
      pendingRepairs,
      completedExecutions,
    };
  }, [notebooks.length, historyQueries, repairQueries]);

  const recentActivity = useMemo(() => {
    const items: Array<{
      id: string;
      notebookId: string;
      versionId: string;
      filename: string;
      kind: 'analysis' | 'execution';
      label: string;
      statusTone: 'emerald' | 'red' | 'amber' | 'indigo';
    }> = [];

    notebooks.forEach((nb, idx) => {
      const h = historyQueries[idx]?.data;
      if (!h) return;
      const lastExec = h.executions[h.executions.length - 1];
      if (lastExec) {
        items.push({
          id: lastExec.execution_id,
          notebookId: nb.notebook_id,
          versionId: lastExec.version_id,
          filename: nb.filename,
          kind: 'execution',
          label: `Execution ${lastExec.status} (${lastExec.completed_code_cells}/${lastExec.total_code_cells} cells)`,
          statusTone:
            lastExec.status === 'passed'
              ? 'emerald'
              : lastExec.status === 'failed'
                ? 'red'
                : 'amber',
        });
      }
      const lastAna = h.analyses[h.analyses.length - 1];
      if (lastAna) {
        items.push({
          id: lastAna.analysis_id,
          notebookId: nb.notebook_id,
          versionId: lastAna.version_id,
          filename: nb.filename,
          kind: 'analysis',
          label: `Analysis recorded (AI: ${lastAna.ai_status})`,
          statusTone: lastAna.ai_status === 'completed' ? 'indigo' : 'amber',
        });
      }
    });

    return items.slice(0, 6);
  }, [notebooks, historyQueries]);

  const filteredNotebooks = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = q
      ? notebooks.filter(
          (nb) =>
            nb.filename.toLowerCase().includes(q) ||
            nb.notebook_id.toLowerCase().includes(q),
        )
      : [...notebooks];

    if (sortBy === 'name') {
      list.sort((a, b) => a.filename.localeCompare(b.filename));
    } else {
      list.sort((a, b) => b.created_at.localeCompare(a.created_at));
    }
    return list;
  }, [notebooks, searchQuery, sortBy]);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 border-b border-[#DED8C8] pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="font-mono text-[11px] font-medium uppercase tracking-widest text-[#163E72]">
            Audit Management Ledger
          </div>
          <h1 className="mt-1 font-editorial text-3xl font-medium text-[#14181F]">
            Notebook Audits &amp; Verification Overview
          </h1>
          <p className="mt-1 text-sm text-[#5D6675]">
            Start a new reproducibility audit or reopen an existing notebook, version, or report.
          </p>
        </div>

        <Link to="/upload">
          <Button variant="signal" icon={<UploadCloud className="h-4 w-4" />}>
            New Notebook Audit
          </Button>
        </Link>
      </div>

      {isError ? (
        <ErrorBanner
          error={error}
          title="Unable to load notebooks"
          onRetry={() => refetch()}
        />
      ) : null}

      {isLoading ? (
        <Spinner label="Loading audit ledger..." />
      ) : notebooks.length === 0 ? (
        <EmptyState
          icon={<FileCode2 className="h-6 w-6 text-[#163E72]" />}
          title="No notebooks audited yet"
          description="Upload a Jupyter notebook (.ipynb) and optional dataset or requirements.txt to inspect cells, run static checks, review repair diffs, and verify clean execution."
          action={
            <Link to="/upload">
              <Button variant="signal" icon={<UploadCloud className="h-4 w-4" />}>
                Upload Your First Notebook
              </Button>
            </Link>
          }
        />
      ) : (
        <>
          {/* Factual Stored Summaries (No fabricated KPI deltas) */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card>
              <div className="font-mono text-[11px] uppercase tracking-wider text-[#5D6675]">
                Uploaded Notebooks
              </div>
              <div className="mt-2 font-editorial text-3xl font-semibold text-[#14181F]">
                {summary.totalNotebooks}
              </div>
            </Card>
            <Card>
              <div className="font-mono text-[11px] uppercase tracking-wider text-[#5D6675]">
                Completed Analyses
              </div>
              <div className="mt-2 font-editorial text-3xl font-semibold text-[#14181F]">
                {summary.completedAnalyses}
              </div>
            </Card>
            <Card>
              <div className="font-mono text-[11px] uppercase tracking-wider text-[#5D6675]">
                Repairs Awaiting Review
              </div>
              <div className="mt-2 font-editorial text-3xl font-semibold text-[#B83B1D]">
                {summary.pendingRepairs}
              </div>
            </Card>
            <Card>
              <div className="font-mono text-[11px] uppercase tracking-wider text-[#5D6675]">
                Sandbox Executions
              </div>
              <div className="mt-2 font-editorial text-3xl font-semibold text-[#163E72]">
                {summary.completedExecutions}
              </div>
            </Card>
          </div>

          <div className="grid gap-6 lg:grid-cols-12">
            {/* Recent Audits Table */}
            <Card className="lg:col-span-8" padding="none">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#ECE8DC] px-5 py-4">
                <h2 className="text-sm font-semibold text-[#14181F]">
                  Audited Notebooks ({filteredNotebooks.length})
                </h2>
                <button
                  type="button"
                  onClick={() => setSortBy((s) => (s === 'recent' ? 'name' : 'recent'))}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#D4CDBA] bg-[#FCFBF8] px-2.5 py-1 text-xs font-medium text-[#333B48] hover:bg-[#ECE8DC] cursor-pointer"
                >
                  <ArrowUpDown className="h-3.5 w-3.5" />
                  Sort: {sortBy === 'recent' ? 'Newest' : 'Filename'}
                </button>
              </div>

              {filteredNotebooks.length === 0 ? (
                <p className="p-8 text-center text-sm text-[#5D6675]">
                  No notebooks match &quot;{searchQuery}&quot;.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[#ECE8DC] bg-[#FCFBF8] text-[#5D6675]">
                        <th className="py-2.5 pl-5 pr-3 font-medium">Notebook &amp; Version</th>
                        <th className="py-2.5 px-3 font-medium">Analysis</th>
                        <th className="py-2.5 px-3 font-medium">Latest Execution</th>
                        <th className="py-2.5 px-3 font-medium">Uploaded</th>
                        <th className="py-2.5 pl-3 pr-5 text-right font-medium">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#ECE8DC]">
                      {filteredNotebooks.map((nb) => {
                        const idx = notebooks.findIndex(
                          (item) => item.notebook_id === nb.notebook_id,
                        );
                        const history = idx >= 0 ? historyQueries[idx]?.data : undefined;
                        const lastAna = history?.analyses[history.analyses.length - 1];
                        const lastExec = history?.executions[history.executions.length - 1];

                        return (
                          <tr key={nb.notebook_id} className="hover:bg-[#FAF8F3]">
                            <td className="py-3.5 pl-5 pr-3">
                              <div className="font-medium text-[#14181F]">{nb.filename}</div>
                              <div className="mt-0.5 font-mono text-[11px] text-[#5D6675]">
                                ver:{shortHash(nb.current_version_id, 10)} · {nb.total_cells} cells
                              </div>
                            </td>
                            <td className="py-3.5 px-3">
                              {lastAna ? (
                                <Badge
                                  tone={
                                    lastAna.ai_status === 'completed'
                                      ? 'indigo'
                                      : lastAna.ai_status === 'skipped'
                                        ? 'neutral'
                                        : 'amber'
                                  }
                                >
                                  AI: {lastAna.ai_status}
                                </Badge>
                              ) : (
                                <Badge tone="neutral">not_run</Badge>
                              )}
                            </td>
                            <td className="py-3.5 px-3">
                              {lastExec ? (
                                <Badge
                                  tone={
                                    lastExec.status === 'passed'
                                      ? 'emerald'
                                      : lastExec.status === 'failed'
                                        ? 'red'
                                        : 'amber'
                                  }
                                >
                                  {lastExec.status}
                                </Badge>
                              ) : (
                                <Badge tone="neutral">not_tested</Badge>
                              )}
                            </td>
                            <td className="py-3.5 px-3 text-[#5D6675]">
                              {formatDateTime(nb.created_at)}
                            </td>
                            <td className="py-3.5 pl-3 pr-5 text-right">
                              <div className="inline-flex items-center gap-1.5">
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  onClick={() => {
                                    selectNotebook(nb.notebook_id, nb.current_version_id);
                                    navigate(`/notebooks/${encodeURIComponent(nb.notebook_id)}`);
                                  }}
                                  icon={<FolderOpen className="h-3.5 w-3.5" />}
                                >
                                  Reopen
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  loading={downloadingArtifact === 'notebook'}
                                  onClick={() =>
                                    void download(nb.notebook_id, {
                                      artifact: 'notebook',
                                      version_id: nb.current_version_id,
                                    })
                                  }
                                  title="Download current version .ipynb"
                                  aria-label={`Download ${nb.filename}`}
                                  icon={<Download className="h-3.5 w-3.5" />}
                                >
                                  .ipynb
                                </Button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            {/* Recent Audit Activity */}
            <Card className="lg:col-span-4 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-[#14181F]">Recent Audit Activity</h2>
                <Link
                  to="/history"
                  className="font-mono text-[11px] font-medium text-[#163E72] hover:underline"
                >
                  Full History →
                </Link>
              </div>

              {recentActivity.length === 0 ? (
                <p className="py-6 text-center text-xs text-[#5D6675]">
                  No analysis or execution records yet.
                </p>
              ) : (
                <ul className="space-y-2.5">
                  {recentActivity.map((ev) => (
                    <li key={ev.id}>
                      <button
                        type="button"
                        onClick={() => {
                          selectNotebook(ev.notebookId, ev.versionId);
                          navigate(
                            `/notebooks/${encodeURIComponent(ev.notebookId)}/${
                              ev.kind === 'execution' ? 'verification' : 'findings'
                            }`,
                          );
                        }}
                        className="w-full text-left rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3 hover:border-[#C8C0AC] transition-colors cursor-pointer space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-xs font-semibold text-[#14181F]">
                            {ev.filename}
                          </span>
                          <Badge tone={ev.statusTone}>{ev.kind}</Badge>
                        </div>
                        <div className="text-xs text-[#5D6675]">{ev.label}</div>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
