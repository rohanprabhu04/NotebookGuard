import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  Edit3,
  GitBranch,
  Lock,
  Save,
  X,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { NotebookGuardApiError } from '../api/client';
import { notebookGuardApi } from '../api/serviceAdapter';
import { Badge, type BadgeTone } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { ConfirmDialog } from '../components/common/ConfirmDialog';
import { EmptyState } from '../components/common/EmptyState';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { NotebookRequiredState } from '../components/common/NotebookRequiredState';
import { NotebookWorkflowBar } from '../components/common/NotebookWorkflowBar';
import { Spinner } from '../components/common/Spinner';
import { MonacoCellDiff } from '../components/review/MonacoCellDiff';
import { MoveCellPreview } from '../components/review/MoveCellPreview';
import { REPAIR_DECISION_LABELS } from '../constants/labels';
import { useWorkspace } from '../context/WorkspaceContext';
import {
  useIssues,
  useNotebook,
  useNotebookCells,
  useNotebookHistory,
  useRepairs,
} from '../hooks/useNotebookWorkflow';
import type { Operation, Repair, RepairDecision } from '../types/api';
import { displayCellNumber, shortHash } from '../utils/formatters';

function decisionTone(dec: RepairDecision): BadgeTone {
  if (dec === 'accepted' || dec === 'edited') return 'emerald';
  if (dec === 'rejected') return 'red';
  return 'amber';
}

export function ReviewPage() {
  const { notebookId: paramNbId } = useParams<{ notebookId: string }>();
  const queryClient = useQueryClient();
  const {
    notebookId: ctxNbId,
    versionId,
    analysisId,
    selectNotebook,
    setVersionId,
    setAnalysisId,
  } = useWorkspace();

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
    if (!h || analysisId) return;
    if (h.analyses.length > 0) {
      setAnalysisId(h.analyses[h.analyses.length - 1].analysis_id);
    }
  }, [historyQuery.data, analysisId, setAnalysisId]);

  const activeVersionId = versionId ?? notebook?.current_version_id ?? null;
  const repairsQuery = useRepairs(activeNotebookId, analysisId);
  const issuesQuery = useIssues(activeNotebookId, analysisId);
  const cellsQuery = useNotebookCells(activeNotebookId, activeVersionId);

  const [busyRepairId, setBusyRepairId] = useState<string | null>(null);
  const [editingRepairId, setEditingRepairId] = useState<string | null>(null);
  const [draftSources, setDraftSources] = useState<Record<string, string>>({});
  const [confirmApplyOpen, setConfirmApplyOpen] = useState(false);
  const [applying, setApplying] = useState(false);
  const [conflictError, setConflictError] = useState<unknown>(null);

  const repairs = repairsQuery.data?.repairs ?? [];
  const issues = issuesQuery.data?.issues ?? [];
  const cells = cellsQuery.data?.cells ?? [];

  const approvedReadyRepairs = useMemo(() => {
    return repairs.filter(
      (r) =>
        (r.decision === 'accepted' || r.decision === 'edited') &&
        r.applied_version_id === null &&
        r.version_id === activeVersionId,
    );
  }, [repairs, activeVersionId]);

  if (!activeNotebookId) {
    return <NotebookRequiredState stageName="Repair Review" />;
  }

  if (repairsQuery.isLoading || cellsQuery.isLoading) {
    return <Spinner label="Loading repair proposals..." />;
  }

  if (repairsQuery.isError) {
    return (
      <ErrorBanner
        error={repairsQuery.error}
        title="Failed to load repairs"
        onRetry={() => repairsQuery.refetch()}
      />
    );
  }

  const handleDecision = async (
    repair: Repair,
    decision: 'accepted' | 'rejected' | 'edited',
    editedOps?: Operation[],
  ) => {
    setBusyRepairId(repair.repair_id);
    setConflictError(null);
    try {
      await notebookGuardApi.reviewRepair(repair.repair_id, {
        decision,
        ...(decision === 'edited' ? { operations: editedOps } : {}),
      });
      toast.success(`Repair marked as ${decision}`);
      setEditingRepairId(null);
      await queryClient.invalidateQueries({ queryKey: ['repairs'] });
    } catch (err) {
      if (
        err instanceof NotebookGuardApiError &&
        (err.code === 'STALE_VERSION' || err.code === 'REPAIR_CONFLICT')
      ) {
        setConflictError(err);
      }
      toast.error(err instanceof Error ? err.message : 'Failed to update repair decision.');
    } finally {
      setBusyRepairId(null);
    }
  };

  const handleApplyApproved = async () => {
    if (!notebook || !activeVersionId || approvedReadyRepairs.length === 0) return;
    setApplying(true);
    setConflictError(null);
    try {
      const newVersion = await notebookGuardApi.applyRepairs(notebook.notebook_id, {
        version_id: activeVersionId,
        repair_ids: approvedReadyRepairs.map((r) => r.repair_id),
      });
      setConfirmApplyOpen(false);
      setVersionId(newVersion.version_id);
      toast.success(
        `Created immutable version ${shortHash(newVersion.version_id, 10)}. Original notebook preserved.`,
      );
      await queryClient.invalidateQueries({ queryKey: ['notebook'] });
      await queryClient.invalidateQueries({ queryKey: ['cells'] });
      await queryClient.invalidateQueries({ queryKey: ['history'] });
      await queryClient.invalidateQueries({ queryKey: ['repairs'] });
    } catch (err) {
      setConfirmApplyOpen(false);
      if (
        err instanceof NotebookGuardApiError &&
        (err.code === 'STALE_VERSION' || err.code === 'REPAIR_CONFLICT')
      ) {
        setConflictError(err);
      }
      toast.error(err instanceof Error ? err.message : 'Failed to apply repairs.');
    } finally {
      setApplying(false);
    }
  };

  const handleRefreshAfterConflict = async () => {
    setConflictError(null);
    const freshNb = await notebookQuery.refetch();
    if (freshNb.data) {
      setVersionId(freshNb.data.current_version_id);
    }
    await queryClient.invalidateQueries({ queryKey: ['cells'] });
    await queryClient.invalidateQueries({ queryKey: ['repairs'] });
    await queryClient.invalidateQueries({ queryKey: ['history'] });
  };

  return (
    <div className="space-y-5">
      <NotebookWorkflowBar notebookId={activeNotebookId} />

      <div className="flex flex-col gap-3 border-b border-[#DED8C8] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-editorial text-3xl font-medium text-[#14181F]">
            Repair Review &amp; Diff Approval
          </h1>
          <p className="mt-1 text-xs text-[#5D6675]">
            Inspect each candidate change. Applying approved repairs creates a new version without
            overwriting the original notebook, and does not mark issues verified until executed.
          </p>
        </div>

        <Link to={`/notebooks/${encodeURIComponent(activeNotebookId)}/verification`}>
          <Button variant="secondary" size="sm" icon={<ArrowRight className="h-3.5 w-3.5" />}>
            Proceed to Execution &amp; Verification
          </Button>
        </Link>
      </div>

      {/* Original Preservation Banner */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#B6E7CB] bg-[#ECFDF3]/70 px-4 py-3 text-xs text-[#146C3B]">
        <span className="flex items-center gap-2">
          <Lock className="h-4 w-4 shrink-0" />
          <strong>Original Notebook Preserved:</strong> Only explicitly accepted or edited repairs
          are applied to a fresh copy with stale outputs cleared.
        </span>
        {notebook ? (
          <span className="font-mono text-[11px]">
            Active version: {shortHash(activeVersionId, 10)}
          </span>
        ) : null}
      </div>

      {conflictError ? (
        <ErrorBanner
          error={conflictError}
          title="Version conflict or stale source hash"
          onRetry={() => void handleRefreshAfterConflict()}
        />
      ) : null}

      {repairs.length > 0 ? (
        <Card className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between border-[#163E72]/35 bg-[#FCFBF8]">
          <div className="text-xs space-y-1">
            <div className="font-semibold text-[#14181F]">
              {approvedReadyRepairs.length} approved repair(s) ready to apply to version{' '}
              <span className="font-mono text-[#163E72]">{shortHash(activeVersionId, 10)}</span>
            </div>
            <div className="font-mono text-[11px] text-[#5D6675]">
              Pending: {repairs.filter((r) => r.decision === 'pending').length} · Rejected:{' '}
              {repairs.filter((r) => r.decision === 'rejected').length} · Applied:{' '}
              {repairs.filter((r) => r.applied_version_id !== null).length}
            </div>
          </div>

          <Button
            variant="signal"
            disabled={approvedReadyRepairs.length === 0 || applying}
            loading={applying}
            onClick={() => setConfirmApplyOpen(true)}
            icon={<GitBranch className="h-4 w-4" />}
          >
            Apply {approvedReadyRepairs.length} Approved Repair(s)
          </Button>
        </Card>
      ) : null}

      {repairs.length === 0 ? (
        <EmptyState
          icon={<GitBranch className="h-6 w-6 text-[#163E72]" />}
          title="No candidate repair proposals"
          description="No actionable repairs exist for this analysis snapshot (e.g., AI analysis was skipped, or detected issues require manual intervention)."
          action={
            <div className="flex gap-3">
              <Link to={`/notebooks/${encodeURIComponent(activeNotebookId)}/analysis`}>
                <Button variant="secondary">Back to Analysis</Button>
              </Link>
              <Link to={`/notebooks/${encodeURIComponent(activeNotebookId)}/verification`}>
                <Button variant="signal">Run Sandbox Verification</Button>
              </Link>
            </div>
          }
        />
      ) : (
        <div className="space-y-5">
          {repairs.map((repair) => {
            const linkedIssue = issues.find((i) => i.issue_id === repair.issue_id);
            const isApplied = repair.applied_version_id !== null;
            const isStaleVersion = !isApplied && repair.version_id !== activeVersionId;
            const isBusy = busyRepairId === repair.repair_id;
            const isEditing = editingRepairId === repair.repair_id;

            const replaceOp = repair.operations.find((op) => op.op === 'replace_cell');
            const targetCell = replaceOp
              ? cells.find((c) => c.cell_id === replaceOp.cell_id)
              : undefined;
            const draftSource =
              draftSources[repair.repair_id] ?? replaceOp?.replacement_source ?? '';

            return (
              <Card key={repair.repair_id} className="space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#ECE8DC] pb-3.5">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={decisionTone(repair.decision)}>
                        {REPAIR_DECISION_LABELS[repair.decision]}
                      </Badge>
                      {isApplied ? (
                        <Badge tone="emerald">
                          <CheckCircle2 className="h-3 w-3" />
                          Applied to {shortHash(repair.applied_version_id, 10)}
                        </Badge>
                      ) : null}
                      {isStaleVersion ? (
                        <Badge tone="amber">
                          <AlertTriangle className="h-3 w-3" />
                          Targets version {shortHash(repair.version_id, 8)}
                        </Badge>
                      ) : null}
                      <span className="font-mono text-[11px] text-[#5D6675]">
                        {repair.repair_id}
                      </span>
                    </div>

                    <h2 className="font-editorial text-xl font-medium text-[#14181F]">
                      {linkedIssue?.message ?? `Repair for issue ${repair.issue_id}`}
                    </h2>
                  </div>

                  {!isApplied ? (
                    <div className="flex flex-wrap items-center gap-2">
                      {isEditing && replaceOp ? (
                        <>
                          <Button
                            size="sm"
                            variant="success"
                            loading={isBusy}
                            onClick={() => {
                              const updatedOps: Operation[] = repair.operations.map((op) =>
                                op.op === 'replace_cell'
                                  ? {
                                      ...op,
                                      expected_source_sha256: op.expected_source_sha256,
                                      replacement_source: draftSource,
                                    }
                                  : op,
                              );
                              void handleDecision(repair, 'edited', updatedOps);
                            }}
                            icon={<Save className="h-3.5 w-3.5" />}
                          >
                            Save Edited Fix
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={isBusy}
                            onClick={() => setEditingRepairId(null)}
                          >
                            Cancel
                          </Button>
                        </>
                      ) : (
                        <>
                          <Button
                            size="sm"
                            variant="success"
                            loading={isBusy}
                            disabled={isBusy || isStaleVersion}
                            onClick={() => void handleDecision(repair, 'accepted')}
                            icon={<Check className="h-3.5 w-3.5" />}
                          >
                            Accept
                          </Button>
                          {replaceOp ? (
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={isBusy || isStaleVersion}
                              onClick={() => {
                                setDraftSources((prev) => ({
                                  ...prev,
                                  [repair.repair_id]: replaceOp.replacement_source,
                                }));
                                setEditingRepairId(repair.repair_id);
                              }}
                              icon={<Edit3 className="h-3.5 w-3.5" />}
                            >
                              Edit
                            </Button>
                          ) : null}
                          <Button
                            size="sm"
                            variant="danger"
                            loading={isBusy}
                            disabled={isBusy || isStaleVersion}
                            onClick={() => void handleDecision(repair, 'rejected')}
                            icon={<X className="h-3.5 w-3.5" />}
                          >
                            Reject
                          </Button>
                        </>
                      )}
                    </div>
                  ) : null}
                </div>

                <div className="grid gap-3 md:grid-cols-2 text-xs">
                  <div className="rounded-lg border border-[#C5D6F6] bg-[#EFF4FF]/60 p-3.5 space-y-1">
                    <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#163E72]">
                      Proposed Repair Explanation
                    </div>
                    <p className="text-[#14181F] leading-relaxed">{repair.explanation}</p>
                  </div>

                  <div className="rounded-lg border border-[#ECE8DC] bg-[#FCFBF8] p-3.5 space-y-1">
                    <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#5D6675]">
                      Stated Assumptions
                    </div>
                    {repair.assumptions.length === 0 ? (
                      <p className="text-[#5D6675]">None stated.</p>
                    ) : (
                      <ul className="list-disc pl-4 space-y-1 text-[#333B48]">
                        {repair.assumptions.map((a, idx) => (
                          <li key={idx}>{a}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>

                {repair.operations.map((op, opIdx) => {
                  if (op.op === 'replace_cell') {
                    const cellNum = targetCell
                      ? displayCellNumber(targetCell.cell_index)
                      : op.cell_id;
                    return (
                      <div key={opIdx} className="space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#5D6675]">
                          <span>
                            Operation: <code className="font-mono text-[#14181F]">replace_cell</code>{' '}
                            on <strong className="text-[#14181F]">{cellNum}</strong>
                          </span>
                          <span className="font-mono text-[11px]">
                            expected_sha256: {shortHash(op.expected_source_sha256, 12)}
                          </span>
                        </div>
                        <MonacoCellDiff
                          originalSource={targetCell?.source ?? '# Original cell unavailable'}
                          modifiedSource={isEditing ? draftSource : op.replacement_source}
                          isEditing={isEditing}
                          onEditChange={(val) =>
                            setDraftSources((prev) => ({
                              ...prev,
                              [repair.repair_id]: val,
                            }))
                          }
                        />
                      </div>
                    );
                  }

                  return (
                    <div key={opIdx} className="space-y-2">
                      <div className="text-xs text-[#5D6675]">
                        Operation: <code className="font-mono text-[#14181F]">move_cell</code>
                      </div>
                      <MoveCellPreview cells={cells} operation={op} />
                    </div>
                  );
                })}
              </Card>
            );
          })}
        </div>
      )}

      <ConfirmDialog
        open={confirmApplyOpen}
        title="Apply approved repairs to a new version?"
        description={`This will apply ${approvedReadyRepairs.length} approved repair(s) to create a new immutable notebook version with cleared outputs. Your original uploaded notebook remains untouched.`}
        confirmLabel="Create Repaired Version"
        loading={applying}
        onConfirm={() => void handleApplyApproved()}
        onCancel={() => setConfirmApplyOpen(false)}
      />
    </div>
  );
}
