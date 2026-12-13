import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  Filter,
  Terminal,
} from 'lucide-react';
import { Badge, type BadgeTone } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { EmptyState } from '../components/common/EmptyState';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { NotebookRequiredState } from '../components/common/NotebookRequiredState';
import { NotebookWorkflowBar } from '../components/common/NotebookWorkflowBar';
import { Spinner } from '../components/common/Spinner';
import {
  CATEGORY_LABELS,
  ISSUE_SOURCE_LABELS,
  ISSUE_STATUS_LABELS,
  SEVERITY_LABELS,
} from '../constants/labels';
import { useWorkspace } from '../context/WorkspaceContext';
import {
  useIssues,
  useNotebook,
  useNotebookCells,
  useNotebookHistory,
} from '../hooks/useNotebookWorkflow';
import type { Issue, IssueCategory, IssueSource, IssueStatus, Severity } from '../types/api';
import { displayCellNumber } from '../utils/formatters';

function severityTone(sev: Severity): BadgeTone {
  if (sev === 'high') return 'red';
  if (sev === 'medium') return 'amber';
  return 'neutral';
}

function statusTone(st: IssueStatus): BadgeTone {
  if (st === 'resolved') return 'emerald';
  if (st === 'confirmed_failure' || st === 'unresolved') return 'red';
  if (st === 'potential') return 'amber';
  return 'neutral';
}

function sourceTone(src: IssueSource): BadgeTone {
  if (src === 'runtime') return 'crimson';
  if (src === 'ai') return 'indigo';
  return 'sky';
}

const SEVERITY_RANK: Record<Severity, number> = { high: 3, medium: 2, low: 1 };

export function FindingsPage() {
  const { notebookId: paramNbId } = useParams<{ notebookId: string }>();
  const {
    notebookId: ctxNbId,
    versionId,
    analysisId,
    searchQuery,
    selectNotebook,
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
  const issuesQuery = useIssues(activeNotebookId, analysisId);
  const cellsQuery = useNotebookCells(activeNotebookId, activeVersionId);

  const [severityFilter, setSeverityFilter] = useState<'all' | Severity>('all');
  const [categoryFilter, setCategoryFilter] = useState<'all' | IssueCategory>('all');
  const [sourceFilter, setSourceFilter] = useState<'all' | IssueSource>('all');
  const [sortBy, setSortBy] = useState<'severity' | 'cell'>('severity');
  const [selectedIssueId, setSelectedIssueId] = useState<string | null>(null);

  const issues = issuesQuery.data?.issues ?? [];
  const cells = cellsQuery.data?.cells ?? [];

  const filteredIssues = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return issues
      .filter((iss) => {
        if (severityFilter !== 'all' && iss.severity !== severityFilter) return false;
        if (categoryFilter !== 'all' && iss.category !== categoryFilter) return false;
        if (sourceFilter !== 'all' && iss.source !== sourceFilter) return false;
        if (q) {
          const hay = `${iss.message} ${iss.category} ${iss.evidence.join(' ')}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => {
        if (sortBy === 'severity') {
          return SEVERITY_RANK[b.severity] - SEVERITY_RANK[a.severity];
        }
        return (a.cell_index ?? 9999) - (b.cell_index ?? 9999);
      });
  }, [issues, severityFilter, categoryFilter, sourceFilter, sortBy, searchQuery]);

  const selectedIssue: Issue | null = useMemo(() => {
    if (filteredIssues.length === 0) return null;
    return filteredIssues.find((i) => i.issue_id === selectedIssueId) ?? filteredIssues[0];
  }, [filteredIssues, selectedIssueId]);

  if (!activeNotebookId) {
    return <NotebookRequiredState stageName="Issue Inspector" />;
  }

  if (!analysisId && !historyQuery.isLoading) {
    return (
      <div className="space-y-5">
        <NotebookWorkflowBar notebookId={activeNotebookId} />
        <EmptyState
          icon={<AlertTriangle className="h-6 w-6 text-[#B45309]" />}
          title="No analysis run found yet"
          description="Run deterministic static checks (and optional baseline/Agnes analysis) to populate findings."
          action={
            <Link to={`/notebooks/${encodeURIComponent(activeNotebookId)}/analysis`}>
              <Button variant="signal">Go to Analysis</Button>
            </Link>
          }
        />
      </div>
    );
  }

  if (issuesQuery.isLoading) {
    return <Spinner label="Loading findings..." />;
  }

  if (issuesQuery.isError) {
    return (
      <ErrorBanner
        error={issuesQuery.error}
        title="Failed to load findings"
        onRetry={() => issuesQuery.refetch()}
      />
    );
  }

  const affectedCell = selectedIssue?.cell_id
    ? cells.find((c) => c.cell_id === selectedIssue.cell_id)
    : null;

  return (
    <div className="space-y-5">
      <NotebookWorkflowBar notebookId={activeNotebookId} />

      <div className="flex flex-col gap-3 border-b border-[#DED8C8] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-editorial text-3xl font-medium text-[#14181F]">
            Issues &amp; Evidence Inspector
          </h1>
          <p className="mt-1 text-xs text-[#5D6675]">
            Observed deterministic/runtime evidence is separated strictly from advisory AI
            interpretations.
          </p>
        </div>

        <Link to={`/notebooks/${encodeURIComponent(activeNotebookId)}/review`}>
          <Button variant="signal" size="sm" icon={<ArrowRight className="h-3.5 w-3.5" />}>
            Review Proposed Repairs
          </Button>
        </Link>
      </div>

      {/* Filters */}
      <Card padding="sm" className="bg-[#FCFBF8]">
        <div className="flex flex-wrap items-center gap-2.5 text-xs">
          <div className="flex items-center gap-1.5 font-medium text-[#5D6675]">
            <Filter className="h-3.5 w-3.5 text-[#163E72]" />
            Filter:
          </div>

          <select
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value as 'all' | Severity)}
            aria-label="Filter by severity"
            className="rounded-md border border-[#D4CDBA] bg-white px-2.5 py-1.5 text-[#14181F]"
          >
            <option value="all">All Severities</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>

          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value as 'all' | IssueCategory)}
            aria-label="Filter by category"
            className="rounded-md border border-[#D4CDBA] bg-white px-2.5 py-1.5 text-[#14181F]"
          >
            <option value="all">All Categories</option>
            {Object.entries(CATEGORY_LABELS).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>

          <select
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value as 'all' | IssueSource)}
            aria-label="Filter by analysis source"
            className="rounded-md border border-[#D4CDBA] bg-white px-2.5 py-1.5 text-[#14181F]"
          >
            <option value="all">All Sources</option>
            <option value="static">Deterministic Static</option>
            <option value="runtime">Sandbox Runtime</option>
            <option value="ai">Agnes AI</option>
          </select>

          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as 'severity' | 'cell')}
            aria-label="Sort findings"
            className="ml-auto rounded-md border border-[#D4CDBA] bg-white px-2.5 py-1.5 text-[#14181F]"
          >
            <option value="severity">Sort: Highest Severity</option>
            <option value="cell">Sort: Cell Order</option>
          </select>
        </div>
      </Card>

      {filteredIssues.length === 0 ? (
        <EmptyState
          icon={<CheckCircle2 className="h-6 w-6 text-[#146C3B]" />}
          title={issues.length === 0 ? 'No issues detected by performed analysis' : 'No matching issues'}
          description={
            issues.length === 0
              ? 'Static and runtime checks identified no findings in this snapshot. Note: absence of findings does not prove scientific correctness or full reproducibility.'
              : 'Adjust your severity, category, or search filters to view findings.'
          }
        />
      ) : (
        <div className="grid gap-5 lg:grid-cols-12">
          {/* Issue List */}
          <div className="space-y-2.5 lg:col-span-5">
            {filteredIssues.map((iss) => {
              const isSelected = selectedIssue?.issue_id === iss.issue_id;
              return (
                <button
                  key={iss.issue_id}
                  type="button"
                  onClick={() => setSelectedIssueId(iss.issue_id)}
                  className={`w-full text-left rounded-xl border p-4 transition-all cursor-pointer ${
                    isSelected
                      ? 'border-[#163E72] bg-white ring-1 ring-[#163E72]/25 shadow-sm'
                      : 'border-[#DED8C8] bg-[#FCFBF8] hover:border-[#B8AF99]'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-[#14181F]">
                      {displayCellNumber(iss.cell_index)}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <Badge tone={severityTone(iss.severity)}>
                        {SEVERITY_LABELS[iss.severity]}
                      </Badge>
                      <Badge tone={statusTone(iss.status)}>
                        {ISSUE_STATUS_LABELS[iss.status]}
                      </Badge>
                    </div>
                  </div>
                  <p className="mt-2 text-sm font-medium text-[#14181F]">{iss.message}</p>
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                    <span className="text-[#5D6675]">{CATEGORY_LABELS[iss.category]}</span>
                    <Badge tone={sourceTone(iss.source)}>
                      {iss.source === 'static' ? (
                        <Terminal className="h-3 w-3" />
                      ) : iss.source === 'runtime' ? (
                        <Cpu className="h-3 w-3" />
                      ) : null}
                      {ISSUE_SOURCE_LABELS[iss.source]}
                    </Badge>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Issue Inspector */}
          {selectedIssue ? (
            <Card className="lg:col-span-7 space-y-5 h-fit sticky top-20">
              <div className="border-b border-[#ECE8DC] pb-4 space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={severityTone(selectedIssue.severity)}>
                    {SEVERITY_LABELS[selectedIssue.severity]} Severity
                  </Badge>
                  <Badge tone={sourceTone(selectedIssue.source)}>
                    {ISSUE_SOURCE_LABELS[selectedIssue.source]}
                  </Badge>
                  <Badge tone={statusTone(selectedIssue.status)}>
                    {ISSUE_STATUS_LABELS[selectedIssue.status]}
                  </Badge>
                  <span className="ml-auto font-mono text-xs text-[#5D6675]">
                    {displayCellNumber(selectedIssue.cell_index)}
                  </span>
                </div>
                <h2 className="font-editorial text-xl font-semibold text-[#14181F]">
                  {selectedIssue.message}
                </h2>
                <div className="font-mono text-[11px] text-[#5D6675]">
                  Category: {CATEGORY_LABELS[selectedIssue.category]} · Issue ID:{' '}
                  {selectedIssue.issue_id}
                </div>
              </div>

              {/* Observed Evidence */}
              <div className="space-y-2">
                <h3 className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#5D6675]">
                  Observed Evidence (Static / Runtime)
                </h3>
                <ul className="ng-code-well space-y-1.5 rounded-lg p-3.5 font-mono text-xs">
                  {selectedIssue.evidence.map((ev, i) => (
                    <li key={i} className="break-words">
                      • {ev}
                    </li>
                  ))}
                </ul>
              </div>

              {/* Advisory Explanation */}
              <div className="space-y-2">
                <h3 className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#163E72]">
                  Contextual Explanation (Advisory — Not Verified)
                </h3>
                <div className="rounded-lg border border-[#C5D6F6] bg-[#EFF4FF]/70 p-3.5 text-xs leading-relaxed text-[#14181F]">
                  {selectedIssue.explanation ??
                    'No AI explanation generated (Agnes AI consent was skipped or unavailable).'}
                </div>
              </div>

              {/* Affected Cell Source */}
              {affectedCell ? (
                <div className="space-y-2">
                  <h3 className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#5D6675]">
                    Affected Cell Source ({displayCellNumber(affectedCell.cell_index)})
                  </h3>
                  <pre className="ng-code-well overflow-x-auto rounded-lg p-3.5 font-mono text-xs">
                    <code>{affectedCell.source}</code>
                  </pre>
                </div>
              ) : null}

              {/* Linked Repairs */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#ECE8DC] pt-4">
                <div className="text-xs text-[#5D6675]">
                  {selectedIssue.repair_ids.length > 0
                    ? `${selectedIssue.repair_ids.length} candidate repair proposal(s) linked`
                    : 'No automatic repair proposed (requires manual decision)'}
                </div>
                {selectedIssue.repair_ids.length > 0 ? (
                  <Link to={`/notebooks/${encodeURIComponent(activeNotebookId)}/review`}>
                    <Button variant="signal" size="sm" icon={<ArrowRight className="h-3.5 w-3.5" />}>
                      Review Fix in Diff Editor
                    </Button>
                  </Link>
                ) : null}
              </div>
            </Card>
          ) : null}
        </div>
      )}
    </div>
  );
}
