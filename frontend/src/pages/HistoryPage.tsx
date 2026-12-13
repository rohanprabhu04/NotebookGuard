import { useNavigate } from 'react-router-dom';
import { Activity, Cpu, FileCode2, GitBranch, History as HistoryIcon } from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { Spinner } from '../components/common/Spinner';
import { useWorkspace } from '../context/WorkspaceContext';
import { useNotebookHistory, useNotebooksList } from '../hooks/useNotebookWorkflow';
import { formatDateTime, formatDuration, shortHash } from '../utils/formatters';

export function HistoryPage() {
  const navigate = useNavigate();
  const {
    notebookId,
    selectNotebook,
    setVersionId,
    setAnalysisId,
    setExecutionId,
  } = useWorkspace();

  const notebooksQuery = useNotebooksList();
  const notebooks = notebooksQuery.data?.notebooks ?? [];
  const activeId = notebookId ?? notebooks[0]?.notebook_id ?? null;
  const activeNb = notebooks.find((n) => n.notebook_id === activeId);
  const historyQuery = useNotebookHistory(activeId);

  return (
    <div className="space-y-6">
      <div className="border-b border-[#DED8C8] pb-4">
        <div className="font-mono text-[11px] font-medium uppercase tracking-widest text-[#163E72]">
          Immutable Lineage
        </div>
        <h1 className="mt-1 font-editorial text-3xl font-medium text-[#14181F]">
          Audit History &amp; Version Management
        </h1>
        <p className="mt-1 text-xs text-[#5D6675]">
          Inspect preserved original notebooks, repaired versions, historical analyses, and sandbox
          runs. Versions remain read-only and immutable.
        </p>
      </div>

      {notebooksQuery.isError ? (
        <ErrorBanner
          error={notebooksQuery.error}
          title="Failed to load notebooks"
          onRetry={() => notebooksQuery.refetch()}
        />
      ) : null}

      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-4 space-y-3 h-fit">
          <h2 className="text-sm font-semibold text-[#14181F]">
            Notebooks ({notebooks.length})
          </h2>
          {notebooksQuery.isLoading ? (
            <Spinner label="Loading notebooks..." />
          ) : notebooks.length === 0 ? (
            <p className="text-xs text-[#5D6675] py-4">No notebooks audited yet.</p>
          ) : (
            <ul className="space-y-2">
              {notebooks.map((nb) => {
                const selected = nb.notebook_id === activeId;
                return (
                  <li key={nb.notebook_id}>
                    <button
                      type="button"
                      onClick={() => selectNotebook(nb.notebook_id, nb.current_version_id)}
                      className={`w-full text-left rounded-lg border p-3 text-xs transition-colors cursor-pointer ${
                        selected
                          ? 'border-[#163E72] bg-[#EFF4FF] text-[#14181F]'
                          : 'border-[#ECE8DC] bg-[#FCFBF8] text-[#333B48] hover:border-[#C8C0AC]'
                      }`}
                    >
                      <div className="flex items-center gap-2 font-medium truncate">
                        <FileCode2 className="h-3.5 w-3.5 text-[#163E72] shrink-0" />
                        <span className="truncate">{nb.filename}</span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-[#5D6675]">
                        {formatDateTime(nb.created_at)}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        <div className="lg:col-span-8 space-y-5">
          {!activeId ? (
            <Card className="py-12 text-center text-sm text-[#5D6675]">
              Select a notebook to view its audit lineage.
            </Card>
          ) : historyQuery.isLoading ? (
            <Spinner label="Loading audit history..." />
          ) : historyQuery.isError ? (
            <ErrorBanner
              error={historyQuery.error}
              title="Failed to load history"
              onRetry={() => historyQuery.refetch()}
            />
          ) : historyQuery.data ? (
            <>
              <Card className="space-y-3">
                <h2 className="text-sm font-semibold text-[#14181F] flex items-center gap-2">
                  <GitBranch className="h-4 w-4 text-[#163E72]" />
                  Versions ({historyQuery.data.versions.length})
                </h2>
                <div className="divide-y divide-[#ECE8DC] text-xs">
                  {historyQuery.data.versions.map((v, idx) => {
                    const isOrig = v.version_id === activeNb?.original_version_id;
                    return (
                      <div
                        key={v.version_id}
                        className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                      >
                        <div>
                          <div className="flex items-center gap-2 font-mono font-semibold text-[#14181F]">
                            <span>v{idx + 1} · {v.version_id}</span>
                            {isOrig ? <Badge tone="neutral">Original</Badge> : <Badge tone="indigo">Repaired</Badge>}
                          </div>
                          <div className="font-mono text-[11px] text-[#5D6675]">
                            sha256:{shortHash(v.sha256, 16)} · {formatDateTime(v.created_at)}
                          </div>
                        </div>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => {
                            selectNotebook(activeId, v.version_id);
                            setVersionId(v.version_id);
                            navigate(`/notebooks/${encodeURIComponent(activeId)}`);
                          }}
                        >
                          Inspect Version
                        </Button>
                      </div>
                    );
                  })}
                </div>
              </Card>

              <Card className="space-y-3">
                <h2 className="text-sm font-semibold text-[#14181F] flex items-center gap-2">
                  <Activity className="h-4 w-4 text-[#B83B1D]" />
                  Analyses ({historyQuery.data.analyses.length})
                </h2>
                {historyQuery.data.analyses.length === 0 ? (
                  <p className="text-xs text-[#5D6675]">No analyses recorded.</p>
                ) : (
                  <div className="divide-y divide-[#ECE8DC] text-xs">
                    {historyQuery.data.analyses.map((a) => (
                      <div
                        key={a.analysis_id}
                        className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                      >
                        <div className="space-y-0.5">
                          <div className="font-mono font-semibold text-[#14181F]">
                            {a.analysis_id}
                          </div>
                          <div className="font-mono text-[11px] text-[#5D6675]">
                            Version {shortHash(a.version_id, 10)} · AI: {a.ai_status}
                          </div>
                        </div>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => {
                            selectNotebook(activeId, a.version_id);
                            setAnalysisId(a.analysis_id);
                            navigate(`/notebooks/${encodeURIComponent(activeId)}/findings`);
                          }}
                        >
                          Open Findings
                        </Button>
                      </div>
                    ))}
                  </div>
                )}
              </Card>

              <Card className="space-y-3">
                <h2 className="text-sm font-semibold text-[#14181F] flex items-center gap-2">
                  <Cpu className="h-4 w-4 text-[#146C3B]" />
                  Sandbox Executions ({historyQuery.data.executions.length})
                </h2>
                {historyQuery.data.executions.length === 0 ? (
                  <p className="text-xs text-[#5D6675]">No executions recorded.</p>
                ) : (
                  <div className="divide-y divide-[#ECE8DC] text-xs">
                    {historyQuery.data.executions.map((ex) => (
                      <div
                        key={ex.execution_id}
                        className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                      >
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-2 font-mono font-semibold text-[#14181F]">
                            <span>{ex.execution_id}</span>
                            <Badge tone={ex.status === 'passed' ? 'emerald' : 'red'}>
                              {ex.status}
                            </Badge>
                          </div>
                          <div className="font-mono text-[11px] text-[#5D6675]">
                            {ex.completed_code_cells}/{ex.total_code_cells} cells ·{' '}
                            {formatDuration(ex.duration_ms)}
                          </div>
                        </div>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => {
                            selectNotebook(activeId, ex.version_id);
                            setExecutionId(ex.execution_id);
                            navigate(`/notebooks/${encodeURIComponent(activeId)}/verification`);
                          }}
                        >
                          Open Execution
                        </Button>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </>
          ) : (
            <Card className="py-10 text-center text-xs text-[#5D6675]">
              <HistoryIcon className="mx-auto mb-2 h-6 w-6 text-[#7C8594]" />
              No history found.
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
