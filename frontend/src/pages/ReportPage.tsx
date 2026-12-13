import { useEffect } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  Download,
  FileCode2,
  FileText,
  Lock,
  ShieldCheck,
} from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { EmptyState } from '../components/common/EmptyState';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { NotebookRequiredState } from '../components/common/NotebookRequiredState';
import { NotebookWorkflowBar } from '../components/common/NotebookWorkflowBar';
import { Spinner } from '../components/common/Spinner';
import {
  CHECK_STATUS_LABELS,
  EXECUTION_STATUS_LABELS,
  ISSUE_STATUS_LABELS,
  REPAIR_DECISION_LABELS,
} from '../constants/labels';
import { useWorkspace } from '../context/WorkspaceContext';
import { useDownloadArtifact } from '../hooks/useDownloadArtifact';
import {
  useNotebook,
  useNotebookHistory,
  useReport,
} from '../hooks/useNotebookWorkflow';
import { displayCellNumber, formatDuration, shortHash } from '../utils/formatters';

export function ReportPage() {
  const { notebookId: paramNbId } = useParams<{ notebookId: string }>();
  const {
    notebookId: ctxNbId,
    analysisId,
    executionId,
    selectNotebook,
    setAnalysisId,
    setExecutionId,
  } = useWorkspace();
  const { download, downloadingArtifact } = useDownloadArtifact();

  const activeNotebookId = paramNbId ?? ctxNbId;
  const notebookQuery = useNotebook(activeNotebookId);
  const historyQuery = useNotebookHistory(activeNotebookId);
  const notebook = notebookQuery.data;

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

  const reportQuery = useReport(activeNotebookId, executionId, analysisId);

  if (!activeNotebookId) {
    return <NotebookRequiredState stageName="Audit Report" />;
  }

  if (!analysisId || !executionId) {
    if (historyQuery.isLoading) return <Spinner label="Checking report availability..." />;
    return (
      <div className="space-y-5">
        <NotebookWorkflowBar notebookId={activeNotebookId} />
        <EmptyState
          icon={<FileText className="h-6 w-6 text-[#163E72]" />}
          title="Audit report requires Analysis and Execution"
          description="Complete static/AI analysis and execute a version in the clean sandbox before generating the scientific audit report."
          action={
            <div className="flex gap-3">
              <Link to={`/notebooks/${encodeURIComponent(activeNotebookId)}/analysis`}>
                <Button variant="secondary">Go to Analysis</Button>
              </Link>
              <Link to={`/notebooks/${encodeURIComponent(activeNotebookId)}/verification`}>
                <Button variant="signal">Go to Verification</Button>
              </Link>
            </div>
          }
        />
      </div>
    );
  }

  if (reportQuery.isLoading || notebookQuery.isLoading) {
    return <Spinner label="Assembling scientific audit report..." />;
  }

  if (reportQuery.isError || !reportQuery.data || !notebook) {
    return (
      <ErrorBanner
        error={reportQuery.error ?? notebookQuery.error}
        title="Failed to load report"
        onRetry={() => reportQuery.refetch()}
      />
    );
  }

  const report = reportQuery.data;
  const resolvedCount = report.issues.filter((i) => i.status === 'resolved').length;
  const remainingCount = report.issues.length - resolvedCount;

  return (
    <div className="space-y-6">
      <NotebookWorkflowBar notebookId={notebook.notebook_id} />

      {/* Archival Report Header & Downloads */}
      <div className="flex flex-col gap-4 border-b border-[#DED8C8] pb-5 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="font-mono text-[11px] font-medium uppercase tracking-widest text-[#163E72]">
            Scientific Reproducibility Audit Report
          </div>
          <h1 className="mt-1 font-editorial text-3xl font-medium text-[#14181F]">
            {notebook.filename}
          </h1>
          <p className="mt-1 font-mono text-[11px] text-[#5D6675]">
            Version {shortHash(report.version_id, 10)} · Analysis{' '}
            {shortHash(report.analysis_id, 10)} · Execution{' '}
            {shortHash(report.execution.execution_id, 10)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            size="sm"
            variant="secondary"
            loading={downloadingArtifact === 'notebook'}
            onClick={() =>
              void download(notebook.notebook_id, {
                artifact: 'notebook',
                version_id: report.version_id,
              })
            }
            icon={<FileCode2 className="h-3.5 w-3.5" />}
          >
            Download .ipynb
          </Button>
          <Button
            size="sm"
            variant="secondary"
            loading={downloadingArtifact === 'report'}
            onClick={() =>
              void download(notebook.notebook_id, {
                artifact: 'report',
                execution_id: report.execution.execution_id,
                analysis_id: report.analysis_id,
              })
            }
            icon={<Download className="h-3.5 w-3.5" />}
          >
            HTML Report
          </Button>
          <Button
            size="sm"
            variant="signal"
            loading={downloadingArtifact === 'package'}
            onClick={() =>
              void download(notebook.notebook_id, {
                artifact: 'package',
                execution_id: report.execution.execution_id,
                analysis_id: report.analysis_id,
              })
            }
            icon={<Archive className="h-3.5 w-3.5" />}
          >
            Complete Audit ZIP
          </Button>
        </div>
      </div>

      {/* Verification Outcomes Summary */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <div className="font-mono text-[11px] uppercase tracking-wider text-[#5D6675]">
            Execution Reproducibility
          </div>
          <div className="mt-2">
            <Badge
              tone={
                report.verification.execution_reproducibility === 'passed'
                  ? 'emerald'
                  : report.verification.execution_reproducibility === 'failed'
                    ? 'red'
                    : 'amber'
              }
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {CHECK_STATUS_LABELS[report.verification.execution_reproducibility]}
            </Badge>
          </div>
          <div className="mt-2 font-mono text-[11px] text-[#5D6675]">
            {report.execution.completed_code_cells}/{report.execution.total_code_cells} code cells
            completed
          </div>
        </Card>

        <Card>
          <div className="font-mono text-[11px] uppercase tracking-wider text-[#5D6675]">
            Scientific Result
          </div>
          <div className="mt-2">
            <Badge
              tone={
                report.verification.scientific_result_reproducibility === 'passed'
                  ? 'emerald'
                  : report.verification.scientific_result_reproducibility === 'failed'
                    ? 'red'
                    : 'neutral'
              }
            >
              {CHECK_STATUS_LABELS[report.verification.scientific_result_reproducibility]}
            </Badge>
          </div>
          <div className="mt-2 text-[11px] text-[#5D6675]">
            Requires explicit numerical reference
          </div>
        </Card>

        <Card>
          <div className="font-mono text-[11px] uppercase tracking-wider text-[#5D6675]">
            Verified Resolved Issues
          </div>
          <div className="mt-1 font-editorial text-3xl font-semibold text-[#146C3B]">
            {resolvedCount} / {report.issues.length}
          </div>
          <div className="mt-1 text-[11px] text-[#5D6675]">Backed by sandbox check evidence</div>
        </Card>

        <Card>
          <div className="font-mono text-[11px] uppercase tracking-wider text-[#5D6675]">
            Remaining / Unverified
          </div>
          <div className="mt-1 font-editorial text-3xl font-semibold text-[#B83B1D]">
            {remainingCount}
          </div>
          <div className="mt-1 text-[11px] text-[#5D6675]">
            Unresolved, potential, or not tested
          </div>
        </Card>
      </div>

      {/* Executive Audit Summary */}
      <Card className="space-y-2 bg-[#FCFBF8]">
        <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-[#5D6675]">
          Executive Audit Summary
        </h2>
        <p className="text-sm leading-relaxed text-[#14181F]">{report.summary}</p>
      </Card>

      {/* Baseline vs Selected Execution */}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-[#14181F]">
            Original Baseline vs. Selected Execution
          </h2>
          <span className="flex items-center gap-1.5 font-mono text-[11px] text-[#146C3B]">
            <Lock className="h-3.5 w-3.5" />
            Original version {shortHash(notebook.original_version_id, 10)} preserved
          </span>
        </div>

        <div className="grid gap-4 md:grid-cols-2 text-xs">
          <div className="rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-[#14181F]">Original Baseline Run</span>
              {report.baseline ? (
                <Badge tone={report.baseline.status === 'passed' ? 'emerald' : 'red'}>
                  {EXECUTION_STATUS_LABELS[report.baseline.status]}
                </Badge>
              ) : (
                <Badge tone="neutral">Not Tested</Badge>
              )}
            </div>
            {report.baseline ? (
              <>
                <div className="font-mono text-[11px] text-[#5D6675]">
                  Cells: {report.baseline.completed_code_cells}/
                  {report.baseline.total_code_cells} · Duration:{' '}
                  {formatDuration(report.baseline.duration_ms)}
                </div>
                {report.baseline.error ? (
                  <div className="ng-code-well rounded p-2.5 font-mono text-[11px] text-red-300 break-words">
                    {report.baseline.error}
                  </div>
                ) : null}
              </>
            ) : (
              <p className="text-[#5D6675]">
                Baseline execution was not run (<code className="font-mono">run_baseline=false</code>).
              </p>
            )}
          </div>

          <div className="rounded-lg border border-[#DED8C8] bg-white p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-[#14181F]">
                Selected Execution ({shortHash(report.version_id, 10)})
              </span>
              <Badge tone={report.execution.status === 'passed' ? 'emerald' : 'red'}>
                {EXECUTION_STATUS_LABELS[report.execution.status]}
              </Badge>
            </div>
            <div className="font-mono text-[11px] text-[#5D6675]">
              Cells: {report.execution.completed_code_cells}/
              {report.execution.total_code_cells} · Duration:{' '}
              {formatDuration(report.execution.duration_ms)}
            </div>
            {report.execution.error ? (
              <div className="ng-code-well rounded p-2.5 font-mono text-[11px] text-red-300 break-words">
                {report.execution.error}
              </div>
            ) : (
              <div className="flex items-center gap-1.5 text-[#146C3B] font-medium">
                <CheckCircle2 className="h-4 w-4" />
                Completed all cells cleanly in isolated sandbox.
              </div>
            )}
          </div>
        </div>
      </Card>

      {/* Issues & Repair Decisions */}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="space-y-3">
          <h2 className="text-sm font-semibold text-[#14181F]">
            Issues Breakdown ({report.issues.length})
          </h2>
          {report.issues.length === 0 ? (
            <p className="text-xs text-[#5D6675]">No issues recorded.</p>
          ) : (
            <ul className="space-y-2.5 text-xs">
              {report.issues.map((iss) => (
                <li
                  key={iss.issue_id}
                  className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3 space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[#5D6675]">
                      {displayCellNumber(iss.cell_index)}
                    </span>
                    <Badge
                      tone={
                        iss.status === 'resolved'
                          ? 'emerald'
                          : iss.status === 'unresolved' || iss.status === 'confirmed_failure'
                            ? 'red'
                            : 'amber'
                      }
                    >
                      {ISSUE_STATUS_LABELS[iss.status]}
                    </Badge>
                  </div>
                  <div className="font-medium text-[#14181F]">{iss.message}</div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="space-y-3">
          <h2 className="text-sm font-semibold text-[#14181F]">
            Human Repair Decisions ({report.repairs.length})
          </h2>
          {report.repairs.length === 0 ? (
            <p className="text-xs text-[#5D6675]">No repair proposals recorded.</p>
          ) : (
            <ul className="space-y-2.5 text-xs">
              {report.repairs.map((rep) => (
                <li
                  key={rep.repair_id}
                  className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3 space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[#5D6675]">{rep.repair_id}</span>
                    <Badge
                      tone={
                        rep.decision === 'accepted' || rep.decision === 'edited'
                          ? 'emerald'
                          : rep.decision === 'rejected'
                            ? 'red'
                            : 'amber'
                      }
                    >
                      {REPAIR_DECISION_LABELS[rep.decision]}
                    </Badge>
                  </div>
                  <div className="text-[#333B48]">{rep.explanation}</div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {/* Limitations */}
      <Card className="space-y-2.5 border-[#F3D89B] bg-[#FEF7E6]/60">
        <div className="flex items-center gap-2 text-sm font-semibold text-[#7C4706]">
          <AlertTriangle className="h-4 w-4 text-[#B45309]" />
          Explicit Limitations &amp; Scope Disclosures
        </div>
        <ul className="list-disc pl-5 space-y-1 text-xs text-[#5C3608]">
          {report.limitations.map((lim, i) => (
            <li key={i}>{lim}</li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
