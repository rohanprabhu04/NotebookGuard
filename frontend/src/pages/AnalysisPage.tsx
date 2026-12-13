import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  Play,
  Search,
  XCircle,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { notebookGuardApi } from '../api/serviceAdapter';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { NotebookRequiredState } from '../components/common/NotebookRequiredState';
import { NotebookWorkflowBar } from '../components/common/NotebookWorkflowBar';
import { Spinner } from '../components/common/Spinner';
import {
  AI_STATUS_LABELS,
  EXECUTION_STATUS_LABELS,
  JOB_STAGE_LABELS,
  PIPELINE_STAGES_ANALYSIS,
} from '../constants/labels';
import { useWorkspace } from '../context/WorkspaceContext';
import { useJobPolling } from '../hooks/useJobPolling';
import {
  useAnalysis,
  useExecution,
  useIssues,
  useNotebook,
  useNotebookHistory,
  useRepairs,
} from '../hooks/useNotebookWorkflow';
import { formatDuration, shortHash } from '../utils/formatters';

export function AnalysisPage() {
  const { notebookId: paramNbId } = useParams<{ notebookId: string }>();
  const queryClient = useQueryClient();
  const {
    notebookId: ctxNbId,
    versionId,
    analysisId,
    activeJobId,
    selectNotebook,
    setAnalysisId,
    setActiveJobId,
  } = useWorkspace();

  const activeNotebookId = paramNbId ?? ctxNbId;

  // BACKEND.md / Section 7 invariant: run_baseline and allow_ai MUST default to false
  const [runBaseline, setRunBaseline] = useState(false);
  const [allowAi, setAllowAi] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<unknown>(null);

  const notebookQuery = useNotebook(activeNotebookId);
  const historyQuery = useNotebookHistory(activeNotebookId);
  const notebook = notebookQuery.data;
  const activeVersionId = versionId ?? notebook?.current_version_id ?? null;

  useEffect(() => {
    if (notebook && notebook.notebook_id !== ctxNbId) {
      selectNotebook(notebook.notebook_id, notebook.current_version_id);
    }
  }, [notebook, ctxNbId, selectNotebook]);

  useEffect(() => {
    const h = historyQuery.data;
    if (!h || analysisId) return;
    if (h.analyses.length > 0) {
      setAnalysisId(h.analyses[h.analyses.length - 1].analysis_id);
    }
  }, [historyQuery.data, analysisId, setAnalysisId]);

  const { job, error: pollError, isPolling } = useJobPolling(activeJobId, (terminalJob) => {
    setActiveJobId(null);
    if (terminalJob.status === 'completed' && terminalJob.result?.analysis_id) {
      setAnalysisId(terminalJob.result.analysis_id);
      toast.success('Analysis completed');
      void queryClient.invalidateQueries({ queryKey: ['history'] });
      void queryClient.invalidateQueries({ queryKey: ['analysis'] });
      void queryClient.invalidateQueries({ queryKey: ['issues'] });
      void queryClient.invalidateQueries({ queryKey: ['repairs'] });
    } else if (terminalJob.status === 'failed') {
      toast.error(terminalJob.error?.message ?? 'Analysis job failed.');
    }
  });

  const analysisQuery = useAnalysis(activeNotebookId, analysisId);
  const issuesQuery = useIssues(activeNotebookId, analysisId);
  const repairsQuery = useRepairs(activeNotebookId, analysisId);
  const baselineExecQuery = useExecution(
    analysisQuery.data?.baseline_execution_id ?? null,
  );

  const issues = issuesQuery.data?.issues ?? [];
  const repairs = repairsQuery.data?.repairs ?? [];

  const summary = useMemo(() => {
    return {
      total: issues.length,
      high: issues.filter((i) => i.severity === 'high').length,
      medium: issues.filter((i) => i.severity === 'medium').length,
      low: issues.filter((i) => i.severity === 'low').length,
      confirmed: issues.filter((i) => i.status === 'confirmed_failure').length,
      potential: issues.filter((i) => i.status === 'potential').length,
    };
  }, [issues]);

  if (!activeNotebookId) {
    return <NotebookRequiredState stageName="Analysis" />;
  }

  if (notebookQuery.isLoading) {
    return <Spinner label="Loading notebook analysis..." />;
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

  const handleStartAnalysis = async () => {
    if (!activeVersionId) return;
    setStarting(true);
    setStartError(null);
    try {
      const createdJob = await notebookGuardApi.analyzeNotebook(notebook.notebook_id, {
        version_id: activeVersionId,
        run_baseline: runBaseline,
        allow_ai: allowAi,
      });
      setActiveJobId(createdJob.job_id);
      toast.success('Analysis job queued');
    } catch (err) {
      setStartError(err);
      toast.error(err instanceof Error ? err.message : 'Failed to start analysis.');
    } finally {
      setStarting(false);
    }
  };

  const analysis = analysisQuery.data;
  const baselineExec = baselineExecQuery.data;

  const activeStageIdx = job
    ? PIPELINE_STAGES_ANALYSIS.indexOf(
        job.stage as (typeof PIPELINE_STAGES_ANALYSIS)[number],
      )
    : -1;

  return (
    <div className="space-y-6">
      <NotebookWorkflowBar notebookId={notebook.notebook_id} />

      <div className="flex flex-col gap-3 border-b border-[#DED8C8] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-editorial text-3xl font-medium text-[#14181F]">
            Notebook Analysis
          </h1>
          <p className="mt-1 font-mono text-xs text-[#5D6675]">
            {notebook.filename} · Version {shortHash(activeVersionId, 12)}
          </p>
        </div>

        {analysis ? (
          <div className="flex flex-wrap items-center gap-2.5">
            <Link to={`/notebooks/${encodeURIComponent(notebook.notebook_id)}/findings`}>
              <Button variant="secondary" size="sm" icon={<Search className="h-3.5 w-3.5" />}>
                Inspect {issues.length} Findings
              </Button>
            </Link>
            <Link to={`/notebooks/${encodeURIComponent(notebook.notebook_id)}/review`}>
              <Button variant="signal" size="sm" icon={<ArrowRight className="h-3.5 w-3.5" />}>
                Review {repairs.length} Repairs
              </Button>
            </Link>
          </div>
        ) : null}
      </div>

      {startError ? <ErrorBanner error={startError} title="Could not start analysis" /> : null}
      {pollError ? (
        <ErrorBanner error={pollError} title="Job polling error (retrying with backoff)" />
      ) : null}

      {/* Consent & Launch Controls */}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-[#14181F]">
            Execution &amp; Agnes AI Consent Controls
          </h2>
          <Badge tone="neutral">Explicit Opt-In (Default Off)</Badge>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <label className="flex items-start gap-3 rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-4 cursor-pointer hover:border-[#163E72]">
            <input
              type="checkbox"
              checked={runBaseline}
              onChange={(e) => setRunBaseline(e.target.checked)}
              disabled={starting || isPolling}
              className="mt-0.5 h-4 w-4 accent-[#163E72]"
            />
            <div className="space-y-1 text-xs">
              <div className="font-semibold text-[#14181F] flex items-center gap-1.5">
                <Cpu className="h-3.5 w-3.5 text-[#146C3B]" />
                Run baseline execution (<code>run_baseline</code>)
              </div>
              <p className="text-[#5D6675] leading-relaxed">
                Executes the selected version in a clean, network-disabled container to establish
                an empirical baseline before repairs.
              </p>
            </div>
          </label>

          <label className="flex items-start gap-3 rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-4 cursor-pointer hover:border-[#163E72]">
            <input
              type="checkbox"
              checked={allowAi}
              onChange={(e) => setAllowAi(e.target.checked)}
              disabled={starting || isPolling}
              className="mt-0.5 h-4 w-4 accent-[#163E72]"
            />
            <div className="space-y-1 text-xs">
              <div className="font-semibold text-[#14181F]">
                Allow Agnes AI-assisted analysis (<code>allow_ai</code>)
              </div>
              <p className="text-[#5D6675] leading-relaxed">
                Transfers minimized cell code, static diagnostics, and tracebacks to Agnes AI.
                Raw datasets and environment secrets are never transferred.
              </p>
            </div>
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <p className="text-xs text-[#5D6675]">
            Deterministic static AST and dependency checks always execute locally on the backend.
          </p>
          <Button
            variant="signal"
            onClick={() => void handleStartAnalysis()}
            loading={starting || isPolling}
            disabled={starting || isPolling || !activeVersionId}
            icon={<Play className="h-4 w-4" />}
          >
            {isPolling ? 'Analysis Running...' : 'Run Analysis'}
          </Button>
        </div>
      </Card>

      {/* Backend-Reported Job Stages (No fabricated % or ETAs) */}
      {job ? (
        <Card className="space-y-4 border-[#163E72]/40">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-[#163E72]" />
              <h2 className="text-sm font-semibold text-[#14181F]">
                Backend Job Status{' '}
                <span className="font-mono text-xs text-[#5D6675]">({job.job_id})</span>
              </h2>
            </div>
            <Badge
              tone={
                job.status === 'completed'
                  ? 'emerald'
                  : job.status === 'failed'
                    ? 'red'
                    : 'amber'
              }
            >
              {job.status} · {JOB_STAGE_LABELS[job.stage] ?? job.stage}
            </Badge>
          </div>

          <div className="grid gap-2 sm:grid-cols-6">
            {PIPELINE_STAGES_ANALYSIS.map((stage, idx) => {
              const isDone =
                job.status === 'completed' || (activeStageIdx >= 0 && idx < activeStageIdx);
              const isCurrent = job.status !== 'completed' && idx === activeStageIdx;

              return (
                <div
                  key={stage}
                  className={`rounded-lg border p-2.5 text-xs ${
                    isDone
                      ? 'border-[#B6E7CB] bg-[#ECFDF3] text-[#146C3B]'
                      : isCurrent
                        ? 'border-[#163E72] bg-[#EFF4FF] text-[#163E72]'
                        : 'border-[#ECE8DC] bg-[#FCFBF8] text-[#7C8594]'
                  }`}
                >
                  <div className="font-mono text-[10px] uppercase">Stage {idx + 1}</div>
                  <div className="mt-0.5 font-medium capitalize">
                    {stage.replace(/_/g, ' ')}
                  </div>
                </div>
              );
            })}
          </div>

          {job.status === 'failed' && job.error ? (
            <ErrorBanner error={job.error.message} title={`Job failed (${job.error.code})`} />
          ) : null}
        </Card>
      ) : null}

      {/* Analysis Snapshot & Summary */}
      {analysisQuery.isLoading ? (
        <Spinner label="Loading analysis snapshot..." />
      ) : analysis ? (
        <div className="grid gap-5 lg:grid-cols-12">
          <Card className="lg:col-span-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[#14181F]">Analysis Summary</h2>
              <Badge
                tone={
                  analysis.ai_status === 'completed'
                    ? 'indigo'
                    : analysis.ai_status === 'skipped'
                      ? 'neutral'
                      : 'amber'
                }
              >
                {AI_STATUS_LABELS[analysis.ai_status]}
              </Badge>
            </div>

            {analysis.warnings.length > 0 || analysis.ai_status !== 'completed' ? (
              <div className="space-y-1.5 rounded-lg border border-[#F3D89B] bg-[#FEF7E6] p-3.5 text-xs text-[#7C4706]">
                <div className="font-semibold flex items-center gap-1.5">
                  <AlertTriangle className="h-4 w-4 text-[#B45309]" />
                  AI Availability Notice
                </div>
                {analysis.warnings.length > 0 ? (
                  <ul className="list-disc pl-5 space-y-1">
                    {analysis.warnings.map((w, idx) => (
                      <li key={idx}>{w}</li>
                    ))}
                  </ul>
                ) : (
                  <p>
                    AI status is <strong>{analysis.ai_status}</strong>. Deterministic static and
                    runtime findings remain fully accessible.
                  </p>
                )}
              </div>
            ) : null}

            <div className="grid grid-cols-3 gap-3 text-xs">
              <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
                <div className="text-[#5D6675]">Total Findings</div>
                <div className="mt-1 font-editorial text-2xl font-semibold text-[#14181F]">
                  {summary.total}
                </div>
              </div>
              <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
                <div className="text-[#5D6675]">Confirmed Failures</div>
                <div className="mt-1 font-editorial text-2xl font-semibold text-[#991B1B]">
                  {summary.confirmed}
                </div>
              </div>
              <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
                <div className="text-[#5D6675]">Potential Risks</div>
                <div className="mt-1 font-editorial text-2xl font-semibold text-[#92540A]">
                  {summary.potential}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] px-3.5 py-2.5 text-xs">
              <span className="text-[#5D6675]">Severity breakdown:</span>
              <div className="flex items-center gap-2 font-mono">
                <Badge tone="red">High: {summary.high}</Badge>
                <Badge tone="amber">Med: {summary.medium}</Badge>
                <Badge tone="neutral">Low: {summary.low}</Badge>
              </div>
            </div>

            <div className="flex flex-wrap gap-2.5 pt-1">
              <Link to={`/notebooks/${encodeURIComponent(notebook.notebook_id)}/findings`}>
                <Button variant="secondary" size="sm">
                  Open Issue Inspector
                </Button>
              </Link>
              <Link to={`/notebooks/${encodeURIComponent(notebook.notebook_id)}/review`}>
                <Button variant="signal" size="sm">
                  Review Candidate Fixes ({repairs.length})
                </Button>
              </Link>
            </div>
          </Card>

          <Card className="lg:col-span-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[#14181F]">Baseline Execution Evidence</h2>
              {baselineExec ? (
                <Badge
                  tone={
                    baselineExec.status === 'passed'
                      ? 'emerald'
                      : baselineExec.status === 'failed'
                        ? 'red'
                        : 'amber'
                  }
                >
                  {EXECUTION_STATUS_LABELS[baselineExec.status]}
                </Badge>
              ) : (
                <Badge tone="neutral">not_tested</Badge>
              )}
            </div>

            {!baselineExec ? (
              <p className="text-xs leading-relaxed text-[#5D6675]">
                Baseline execution was not authorized for this snapshot (
                <code className="font-mono">run_baseline=false</code>). Enable &quot;Run baseline
                execution&quot; above to verify how the original notebook behaves in a clean
                container.
              </p>
            ) : (
              <div className="space-y-3 text-xs">
                <div className="grid grid-cols-3 gap-2">
                  <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
                    <div className="text-[#5D6675]">Code Cells</div>
                    <div className="mt-1 font-mono font-semibold text-[#14181F]">
                      {baselineExec.completed_code_cells} / {baselineExec.total_code_cells}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
                    <div className="text-[#5D6675]">Duration</div>
                    <div className="mt-1 font-mono font-semibold text-[#14181F]">
                      {formatDuration(baselineExec.duration_ms)}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3">
                    <div className="text-[#5D6675]">Network</div>
                    <div className="mt-1 font-mono font-semibold text-[#14181F]">
                      {baselineExec.environment?.network_enabled ? 'Enabled' : 'Disabled'}
                    </div>
                  </div>
                </div>

                {baselineExec.error ? (
                  <div className="flex items-start gap-2 rounded-lg border border-[#FECACA] bg-[#FEF2F2] p-3 font-mono text-[11px] text-[#991B1B]">
                    <XCircle className="h-4 w-4 shrink-0 mt-0.5" />
                    <span className="break-all">{baselineExec.error}</span>
                  </div>
                ) : (
                  <div className="flex items-center gap-2 rounded-lg border border-[#B6E7CB] bg-[#ECFDF3] p-3 text-[#146C3B]">
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                    <span>Baseline notebook completed cleanly in sandbox.</span>
                  </div>
                )}
              </div>
            )}
          </Card>
        </div>
      ) : (
        <Card className="py-10 text-center text-sm text-[#5D6675]">
          No analysis snapshot recorded yet. Configure consent options above and click{' '}
          <strong className="text-[#14181F]">Run Analysis</strong>.
        </Card>
      )}
    </div>
  );
}
