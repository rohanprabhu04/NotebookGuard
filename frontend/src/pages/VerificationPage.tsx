import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  FileText,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { NotebookGuardApiError } from '../api/client';
import { notebookGuardApi } from '../api/serviceAdapter';
import { Badge, type BadgeTone } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { NotebookRequiredState } from '../components/common/NotebookRequiredState';
import { NotebookWorkflowBar } from '../components/common/NotebookWorkflowBar';
import { Spinner } from '../components/common/Spinner';
import {
  CELL_EXEC_STATUS_LABELS,
  CHECK_STATUS_LABELS,
  EXECUTION_STATUS_LABELS,
  JOB_STAGE_LABELS,
  PIPELINE_STAGES_EXECUTION,
} from '../constants/labels';
import { useWorkspace } from '../context/WorkspaceContext';
import { useJobPolling } from '../hooks/useJobPolling';
import {
  useExecution,
  useNotebook,
  useNotebookCells,
  useNotebookHistory,
  useVerification,
} from '../hooks/useNotebookWorkflow';
import type { CheckStatus, ExecutionStatus } from '../types/api';
import { displayCellNumber, formatDuration, shortHash } from '../utils/formatters';

function execStatusTone(status: ExecutionStatus): BadgeTone {
  if (status === 'passed') return 'emerald';
  if (status === 'failed' || status === 'timeout' || status === 'error') return 'red';
  if (status === 'blocked') return 'amber';
  return 'neutral';
}

function checkStatusTone(status: CheckStatus): BadgeTone {
  if (status === 'passed') return 'emerald';
  if (status === 'failed') return 'red';
  return 'neutral';
}

export function VerificationPage() {
  const { notebookId: paramNbId } = useParams<{ notebookId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const {
    notebookId: ctxNbId,
    versionId,
    analysisId,
    executionId,
    activeJobId,
    selectNotebook,
    setVersionId,
    setAnalysisId,
    setExecutionId,
    setActiveJobId,
  } = useWorkspace();

  const activeNotebookId = paramNbId ?? ctxNbId;
  const notebookQuery = useNotebook(activeNotebookId);
  const historyQuery = useNotebookHistory(activeNotebookId);
  const notebook = notebookQuery.data;

  const [startingExec, setStartingExec] = useState(false);
  const [execError, setExecError] = useState<unknown>(null);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [jobKind, setJobKind] = useState<'execute' | 'reanalyze'>('execute');

  useEffect(() => {
    if (notebook && notebook.notebook_id !== ctxNbId) {
      selectNotebook(notebook.notebook_id, notebook.current_version_id);
    }
  }, [notebook, ctxNbId, selectNotebook]);

  useEffect(() => {
    const h = historyQuery.data;
    if (!h) return;
    if (!analysisId && h.analyses.length > 0) {
      setAnalysisId(h.analyses[h.analyses.length - 1].analysis_id);
    }
    if (!executionId && h.executions.length > 0) {
      setExecutionId(h.executions[h.executions.length - 1].execution_id);
    }
  }, [historyQuery.data, analysisId, executionId, setAnalysisId, setExecutionId]);

  const activeVersionId = versionId ?? notebook?.current_version_id ?? null;

  const { job, isPolling } = useJobPolling(activeJobId, (terminalJob) => {
    setActiveJobId(null);
    if (terminalJob.status === 'completed') {
      if (terminalJob.result?.execution_id) {
        setExecutionId(terminalJob.result.execution_id);
        toast.success('Sandbox execution finished');
        void queryClient.invalidateQueries({ queryKey: ['execution'] });
        void queryClient.invalidateQueries({ queryKey: ['verification'] });
        void queryClient.invalidateQueries({ queryKey: ['history'] });
      } else if (terminalJob.result?.analysis_id) {
        setAnalysisId(terminalJob.result.analysis_id);
        toast.success('Agnes re-analysis completed');
        void queryClient.invalidateQueries({ queryKey: ['history'] });
        void queryClient.invalidateQueries({ queryKey: ['issues'] });
        void queryClient.invalidateQueries({ queryKey: ['repairs'] });
        if (activeNotebookId) {
          navigate(`/notebooks/${encodeURIComponent(activeNotebookId)}/review`);
        }
      }
    } else if (terminalJob.status === 'failed') {
      toast.error(terminalJob.error?.message ?? 'Job failed.');
    }
  });

  const executionQuery = useExecution(executionId);
  const verificationQuery = useVerification(activeNotebookId, executionId, analysisId);
  const baselineExecQuery = useExecution(
    verificationQuery.data?.baseline_execution_id ?? null,
  );
  const cellsQuery = useNotebookCells(
    activeNotebookId,
    executionQuery.data?.version_id ?? activeVersionId,
  );

  if (!activeNotebookId) {
    return <NotebookRequiredState stageName="Execution & Verification" />;
  }

  if (notebookQuery.isLoading) {
    return <Spinner label="Loading verification workspace..." />;
  }

  if (notebookQuery.isError || !notebook) {
    return (
      <ErrorBanner
        error={notebookQuery.error}
        title="Unable to load notebook"
        onRetry={() => notebookQuery.refetch()}
      />
    );
  }

  const handleRunSandbox = async () => {
    if (!activeVersionId) return;
    setStartingExec(true);
    setExecError(null);
    setJobKind('execute');
    try {
      const created = await notebookGuardApi.executeVersion(notebook.notebook_id, {
        version_id: activeVersionId,
      });
      setActiveJobId(created.job_id);
      toast.success('Clean sandbox execution queued');
    } catch (err) {
      setExecError(err);
      toast.error(err instanceof Error ? err.message : 'Failed to start sandbox execution.');
    } finally {
      setStartingExec(false);
    }
  };

  const handleReanalyze = async () => {
    if (!analysisId || !executionId) return;
    setReanalyzing(true);
    setExecError(null);
    setJobKind('reanalyze');
    try {
      const created = await notebookGuardApi.reanalyzeNotebook(notebook.notebook_id, {
        analysis_id: analysisId,
        execution_id: executionId,
        allow_ai: true,
      });
      setActiveJobId(created.job_id);
      toast.success('Failure re-analysis queued');
    } catch (err) {
      setExecError(err);
      if (err instanceof NotebookGuardApiError && err.code === 'REPAIR_LIMIT') {
        toast.error('Maximum 2 additional AI repair rounds reached.');
      } else {
        toast.error(err instanceof Error ? err.message : 'Re-analysis failed.');
      }
    } finally {
      setReanalyzing(false);
    }
  };

  const versions = historyQuery.data?.versions ?? [];
  const executions = historyQuery.data?.executions ?? [];
  const execution = executionQuery.data;
  const baselineExec = baselineExecQuery.data;
  const verification = verificationQuery.data;
  const cells = cellsQuery.data?.cells ?? [];

  const activeStageIdx = job
    ? PIPELINE_STAGES_EXECUTION.indexOf(
        job.stage as (typeof PIPELINE_STAGES_EXECUTION)[number],
      )
    : -1;

  return (
    <div className="space-y-6">
      <NotebookWorkflowBar notebookId={notebook.notebook_id} />

      <div className="flex flex-col gap-3 border-b border-[#DED8C8] pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h1 className="font-editorial text-3xl font-medium text-[#14181F]">
            Sandbox Execution &amp; Reproducibility Verification
          </h1>
          <p className="mt-1 text-xs text-[#5D6675]">
            Executes the selected version in an isolated fresh container and evaluates execution
            reproducibility separately from scientific result reproducibility.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {versions.length > 0 ? (
            <select
              value={activeVersionId ?? ''}
              onChange={(e) => setVersionId(e.target.value)}
              aria-label="Target version to execute"
              className="rounded-lg border border-[#D4CDBA] bg-white px-3 py-2 font-mono text-xs text-[#14181F]"
            >
              {versions.map((v, idx) => (
                <option key={v.version_id} value={v.version_id}>
                  v{idx + 1} ({shortHash(v.version_id, 10)})
                  {v.version_id === notebook.original_version_id ? ' [Original]' : ''}
                  {v.version_id === notebook.current_version_id ? ' [Current]' : ''}
                </option>
              ))}
            </select>
          ) : null}

          <Button
            variant="signal"
            onClick={() => void handleRunSandbox()}
            loading={startingExec || (isPolling && jobKind === 'execute')}
            disabled={startingExec || isPolling || !activeVersionId}
            icon={<Play className="h-4 w-4" />}
          >
            Execute in Clean Sandbox
          </Button>

          {execution && analysisId ? (
            <Link to={`/notebooks/${encodeURIComponent(notebook.notebook_id)}/reports`}>
              <Button variant="secondary" icon={<FileText className="h-4 w-4" />}>
                Audit Report
              </Button>
            </Link>
          ) : null}
        </div>
      </div>

      {execError ? <ErrorBanner error={execError} title="Sandbox / Re-analysis error" /> : null}

      {job ? (
        <Card className="space-y-3 border-[#163E72]/40">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-[#14181F]">
              Job {job.job_id} · {JOB_STAGE_LABELS[job.stage] ?? job.stage}
            </span>
            <Badge tone={job.status === 'completed' ? 'emerald' : 'amber'}>
              {job.status}
            </Badge>
          </div>
          {jobKind === 'execute' ? (
            <div className="grid gap-2 sm:grid-cols-4">
              {PIPELINE_STAGES_EXECUTION.map((st, idx) => {
                const done =
                  job.status === 'completed' || (activeStageIdx >= 0 && idx < activeStageIdx);
                const current = job.status !== 'completed' && idx === activeStageIdx;
                return (
                  <div
                    key={st}
                    className={`rounded-lg border px-3 py-2 font-mono text-xs ${
                      done
                        ? 'border-[#B6E7CB] bg-[#ECFDF3] text-[#146C3B]'
                        : current
                          ? 'border-[#163E72] bg-[#EFF4FF] text-[#163E72]'
                          : 'border-[#ECE8DC] bg-[#FCFBF8] text-[#7C8594]'
                    }`}
                  >
                    {st}
                  </div>
                );
              })}
            </div>
          ) : null}
        </Card>
      ) : null}

      {executions.length > 1 ? (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-[#5D6675]">Select execution run:</span>
          {executions.map((ex, i) => (
            <button
              key={ex.execution_id}
              type="button"
              onClick={() => setExecutionId(ex.execution_id)}
              className={`rounded-md border px-2.5 py-1 font-mono cursor-pointer transition-colors ${
                executionId === ex.execution_id
                  ? 'border-[#14181F] bg-[#14181F] text-[#FCFBF8]'
                  : 'border-[#D4CDBA] bg-white text-[#333B48] hover:bg-[#ECE8DC]'
              }`}
            >
              Run #{i + 1} ({ex.status})
            </button>
          ))}
        </div>
      ) : null}

      {!execution ? (
        <Card className="py-12 text-center space-y-3 bg-[#FCFBF8]">
          <ShieldCheck className="mx-auto h-8 w-8 text-[#5D6675]" />
          <div className="font-editorial text-lg font-medium text-[#14181F]">
            Pending Verification (Not Tested)
          </div>
          <p className="mx-auto max-w-md text-xs text-[#5D6675]">
            No sandbox execution has been run or selected yet. Click{' '}
            <strong className="text-[#14181F]">Execute in Clean Sandbox</strong> above to test
            version <span className="font-mono">{shortHash(activeVersionId, 10)}</span>.
          </p>
        </Card>
      ) : (
        <div className="space-y-6">
          {/* Separate Execution vs Scientific Result Reproducibility Outcomes */}
          {verification ? (
            <div className="grid gap-4 md:grid-cols-2">
              <Card
                className={
                  verification.execution_reproducibility === 'passed'
                    ? 'border-[#B6E7CB] bg-[#ECFDF3]/55'
                    : verification.execution_reproducibility === 'failed'
                      ? 'border-[#FECACA] bg-[#FEF2F2]/65'
                      : 'border-[#F3D89B] bg-[#FEF7E6]/65'
                }
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#333B48]">
                    Execution Reproducibility
                  </span>
                  <Badge tone={checkStatusTone(verification.execution_reproducibility)}>
                    {CHECK_STATUS_LABELS[verification.execution_reproducibility]}
                  </Badge>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-[#333B48]">
                  {verification.execution_reproducibility === 'passed'
                    ? 'All expected code cells executed cleanly in the isolated container environment.'
                    : verification.execution_reproducibility === 'failed'
                      ? 'Independent execution encountered a runtime failure or timeout.'
                      : 'Execution could not be verified (blocked or infrastructure error).'}
                </p>
              </Card>

              <Card className="bg-[#FCFBF8]">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#333B48]">
                    Scientific Result Reproducibility
                  </span>
                  <Badge tone={checkStatusTone(verification.scientific_result_reproducibility)}>
                    {CHECK_STATUS_LABELS[verification.scientific_result_reproducibility]}
                  </Badge>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-[#5D6675]">
                  {verification.scientific_result_reproducibility === 'not_tested'
                    ? 'Not tested: clean execution does not verify original numerical metrics or scientific validity without explicit reference comparisons.'
                    : 'Evaluated via explicit numerical tolerance comparison checks.'}
                </p>
              </Card>
            </div>
          ) : null}

          {/* Original Baseline vs Selected Execution Comparison */}
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[#14181F]">
                Original Baseline vs. Selected Execution Comparison
              </h2>
              {execution.status === 'failed' && analysisId ? (
                <Button
                  size="sm"
                  variant="secondary"
                  loading={reanalyzing || (isPolling && jobKind === 'reanalyze')}
                  onClick={() => void handleReanalyze()}
                  icon={<RefreshCw className="h-3.5 w-3.5 text-[#163E72]" />}
                >
                  Re-analyze Failure with Agnes
                </Button>
              ) : null}
            </div>

            <div className="grid gap-4 md:grid-cols-2 text-xs">
              <div className="rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-[#14181F]">Original Baseline Execution</span>
                  {baselineExec ? (
                    <Badge tone={execStatusTone(baselineExec.status)}>
                      {EXECUTION_STATUS_LABELS[baselineExec.status]}
                    </Badge>
                  ) : (
                    <Badge tone="neutral">Not Tested</Badge>
                  )}
                </div>
                {baselineExec ? (
                  <>
                    <div className="font-mono text-[11px] text-[#5D6675]">
                      Version {shortHash(baselineExec.version_id, 10)} ·{' '}
                      {baselineExec.completed_code_cells}/{baselineExec.total_code_cells} cells ·{' '}
                      {formatDuration(baselineExec.duration_ms)}
                    </div>
                    {baselineExec.error ? (
                      <div className="ng-code-well rounded p-2.5 font-mono text-[11px] text-red-300 break-words">
                        {baselineExec.error}
                      </div>
                    ) : null}
                  </>
                ) : (
                  <p className="text-[#5D6675]">
                    Baseline was not executed during analysis (<code>run_baseline=false</code>).
                  </p>
                )}
              </div>

              <div className="rounded-lg border border-[#DED8C8] bg-white p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-[#14181F]">Selected Execution</span>
                  <Badge tone={execStatusTone(execution.status)}>
                    {EXECUTION_STATUS_LABELS[execution.status]}
                  </Badge>
                </div>
                <div className="font-mono text-[11px] text-[#5D6675]">
                  Version {shortHash(execution.version_id, 10)} ·{' '}
                  {execution.completed_code_cells}/{execution.total_code_cells} cells ·{' '}
                  {formatDuration(execution.duration_ms)}
                </div>
                {execution.error ? (
                  <div className="ng-code-well rounded p-2.5 font-mono text-[11px] text-red-300 break-words">
                    {execution.error}
                  </div>
                ) : (
                  <div className="flex items-center gap-1.5 text-[#146C3B] font-medium">
                    <CheckCircle2 className="h-4 w-4" />
                    All code cells completed cleanly.
                  </div>
                )}
              </div>
            </div>
          </Card>

          {/* Cell-Level Outcomes & Environment / Verification Checks */}
          <div className="grid gap-5 lg:grid-cols-12">
            <Card className="lg:col-span-6 space-y-3">
              <h2 className="text-sm font-semibold text-[#14181F]">
                Cell-by-Cell Execution Log
              </h2>
              <ul className="divide-y divide-[#ECE8DC] rounded-lg border border-[#DED8C8] bg-[#FCFBF8]">
                {execution.cells.map((cr) => {
                  const matchedCell = cells.find((c) => c.cell_id === cr.cell_id);
                  return (
                    <li key={cr.cell_id} className="p-3 text-xs space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 font-mono">
                          {cr.status === 'passed' ? (
                            <CheckCircle2 className="h-3.5 w-3.5 text-[#146C3B]" />
                          ) : cr.status === 'failed' ? (
                            <XCircle className="h-3.5 w-3.5 text-[#991B1B]" />
                          ) : (
                            <AlertTriangle className="h-3.5 w-3.5 text-[#7C8594]" />
                          )}
                          <span className="font-semibold text-[#14181F]">
                            {matchedCell ? displayCellNumber(matchedCell.cell_index) : cr.cell_id}
                          </span>
                          <Badge
                            tone={
                              cr.status === 'passed'
                                ? 'emerald'
                                : cr.status === 'failed'
                                  ? 'red'
                                  : 'neutral'
                            }
                          >
                            {CELL_EXEC_STATUS_LABELS[cr.status]}
                          </Badge>
                        </div>
                        <span className="font-mono text-[11px] text-[#5D6675]">
                          {formatDuration(cr.duration_ms)}
                        </span>
                      </div>
                      {cr.error ? (
                        <pre className="ng-code-well overflow-x-auto rounded p-2.5 font-mono text-[11px] text-red-300 whitespace-pre-wrap">
                          {cr.error}
                        </pre>
                      ) : null}
                      {cr.output_excerpt ? (
                        <pre className="ng-code-well overflow-x-auto rounded p-2.5 font-mono text-[11px] text-slate-200 whitespace-pre-wrap">
                          {cr.output_excerpt}
                        </pre>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            </Card>

            <div className="lg:col-span-6 space-y-5">
              <Card className="space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-[#14181F] flex items-center gap-2">
                    <Cpu className="h-4 w-4 text-[#163E72]" />
                    Sandbox Environment Manifest
                  </h2>
                  {execution.environment ? (
                    <Badge tone={execution.environment.network_enabled ? 'amber' : 'emerald'}>
                      {execution.environment.network_enabled
                        ? 'Network Enabled'
                        : 'Network Disabled'}
                    </Badge>
                  ) : (
                    <Badge tone="neutral">Unavailable</Badge>
                  )}
                </div>

                {!execution.environment ? (
                  <p className="text-xs text-[#5D6675]">
                    Environment manifest could not be collected for this execution.
                  </p>
                ) : (
                  <div className="space-y-3 text-xs">
                    <div className="grid grid-cols-2 gap-2">
                      <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-2.5">
                        <div className="text-[#5D6675]">Python</div>
                        <div className="font-mono font-medium text-[#14181F]">
                          {execution.environment.python_version}
                        </div>
                      </div>
                      <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-2.5">
                        <div className="text-[#5D6675]">Platform</div>
                        <div className="font-mono font-medium text-[#14181F] truncate">
                          {execution.environment.platform}
                        </div>
                      </div>
                    </div>
                    <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-2.5">
                      <div className="text-[#5D6675]">Pinned Image Digest</div>
                      <div className="font-mono text-[11px] text-[#14181F] truncate">
                        {execution.environment.image_id}
                      </div>
                    </div>
                    <div>
                      <div className="mb-1.5 text-[#5D6675] font-medium">
                        Installed Sandbox Distributions
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {Object.entries(execution.environment.packages).map(([pkg, ver]) => (
                          <span
                            key={pkg}
                            className="rounded border border-[#DED8C8] bg-[#FCFBF8] px-2 py-0.5 font-mono text-[11px] text-[#333B48]"
                          >
                            {pkg}=={ver}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </Card>

              <Card className="space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-[#14181F] flex items-center gap-2">
                    <ShieldAlert className="h-4 w-4 text-[#146C3B]" />
                    Independent Verification Checks
                  </h2>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => verificationQuery.refetch()}
                    icon={<RefreshCw className="h-3.5 w-3.5" />}
                  >
                    Refresh
                  </Button>
                </div>

                {!analysisId ? (
                  <p className="text-xs text-[#5D6675]">
                    Run analysis to link findings with independent verification checks.
                  </p>
                ) : verificationQuery.isLoading ? (
                  <Spinner label="Computing verification checks..." />
                ) : verificationQuery.isError ? (
                  <ErrorBanner
                    error={verificationQuery.error}
                    title="Verification check lookup failed"
                  />
                ) : verification && verification.checks.length > 0 ? (
                  <ul className="space-y-2.5">
                    {verification.checks.map((chk) => (
                      <li
                        key={chk.check_id}
                        className="rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-3 text-xs space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-[#14181F] capitalize">{chk.name}</span>
                          <Badge tone={checkStatusTone(chk.status)}>
                            {CHECK_STATUS_LABELS[chk.status]}
                          </Badge>
                        </div>
                        {chk.evidence.map((ev, i) => (
                          <div key={i} className="font-mono text-[11px] text-[#5D6675] break-words">
                            • {ev}
                          </div>
                        ))}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-[#5D6675]">No verification checks returned.</p>
                )}

                {execution && analysisId ? (
                  <div className="pt-2 flex justify-end">
                    <Link to={`/notebooks/${encodeURIComponent(notebook.notebook_id)}/reports`}>
                      <Button variant="signal" size="sm" icon={<ArrowRight className="h-3.5 w-3.5" />}>
                        Open Full Audit Report
                      </Button>
                    </Link>
                  </div>
                ) : null}
              </Card>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
