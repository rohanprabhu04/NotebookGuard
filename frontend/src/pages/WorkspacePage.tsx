import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Download,
  FileCode2,
  FileSpreadsheet,
  GitBranch,
  History,
  Lock,
  PanelRightClose,
  PanelRightOpen,
} from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { NotebookRequiredState } from '../components/common/NotebookRequiredState';
import { NotebookWorkflowBar } from '../components/common/NotebookWorkflowBar';
import { Spinner } from '../components/common/Spinner';
import { CATEGORY_LABELS, SEVERITY_LABELS } from '../constants/labels';
import { useWorkspace } from '../context/WorkspaceContext';
import { useDownloadArtifact } from '../hooks/useDownloadArtifact';
import {
  useIssues,
  useNotebook,
  useNotebookCells,
  useNotebookHistory,
} from '../hooks/useNotebookWorkflow';
import {
  displayCellNumber,
  formatBytes,
  formatDateTime,
  shortHash,
} from '../utils/formatters';
import { parseSafeOutputs, sanitizeMarkdownInput } from '../utils/safeRender';

export function WorkspacePage() {
  const { notebookId: paramNbId } = useParams<{ notebookId: string }>();
  const {
    notebookId: ctxNbId,
    versionId,
    analysisId,
    selectNotebook,
    setVersionId,
    setAnalysisId,
    setExecutionId,
  } = useWorkspace();
  const { download, downloadingArtifact } = useDownloadArtifact();

  const activeNotebookId = paramNbId ?? ctxNbId;
  const notebookQuery = useNotebook(activeNotebookId);
  const historyQuery = useNotebookHistory(activeNotebookId);
  const notebook = notebookQuery.data;
  const activeVersionId = versionId ?? notebook?.current_version_id ?? null;

  const cellsQuery = useNotebookCells(activeNotebookId, activeVersionId);
  const issuesQuery = useIssues(activeNotebookId, analysisId);

  const [selectedCellId, setSelectedCellId] = useState<string | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(false);

  useEffect(() => {
    if (notebook && notebook.notebook_id !== ctxNbId) {
      selectNotebook(notebook.notebook_id, notebook.current_version_id);
    }
  }, [notebook, ctxNbId, selectNotebook]);

  useEffect(() => {
    const h = historyQuery.data;
    if (!h) return;
    if (h.analyses.length > 0) {
      setAnalysisId(h.analyses[h.analyses.length - 1].analysis_id);
    }
    if (h.executions.length > 0) {
      setExecutionId(h.executions[h.executions.length - 1].execution_id);
    }
  }, [historyQuery.data, setAnalysisId, setExecutionId]);

  const cells = cellsQuery.data?.cells ?? [];
  const issues = issuesQuery.data?.issues ?? [];

  const issuesByCellId = useMemo(() => {
    const map = new Map<string, typeof issues>();
    for (const iss of issues) {
      if (!iss.cell_id) continue;
      const list = map.get(iss.cell_id) ?? [];
      list.push(iss);
      map.set(iss.cell_id, list);
    }
    return map;
  }, [issues]);

  const selectedCell = useMemo(() => {
    if (!selectedCellId) return cells[0] ?? null;
    return cells.find((c) => c.cell_id === selectedCellId) ?? cells[0] ?? null;
  }, [cells, selectedCellId]);

  if (!activeNotebookId) {
    return <NotebookRequiredState stageName="Notebook Workspace" />;
  }

  if (notebookQuery.isLoading) {
    return <Spinner label="Loading notebook workspace..." />;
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

  const versions = historyQuery.data?.versions ?? [];
  const isViewingOriginal = activeVersionId === notebook.original_version_id;
  const selectedCellIssues = selectedCell
    ? issuesByCellId.get(selectedCell.cell_id) ?? []
    : [];

  return (
    <div className="space-y-5">
      <NotebookWorkflowBar notebookId={notebook.notebook_id} />

      {/* Notebook Context Header */}
      <div className="flex flex-col gap-4 border-b border-[#DED8C8] pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="font-editorial text-2xl font-medium text-[#14181F] sm:text-3xl">
              {notebook.filename}
            </h1>
            {isViewingOriginal ? (
              <Badge tone="neutral">
                <Lock className="h-3 w-3" />
                Original Preserved
              </Badge>
            ) : (
              <Badge tone="indigo">
                <GitBranch className="h-3 w-3" />
                Repaired Copy
              </Badge>
            )}
          </div>
          <p className="mt-1 font-mono text-[11px] text-[#5D6675]">
            id:{notebook.notebook_id} · {notebook.total_cells} cells ({notebook.code_cells} code,{' '}
            {notebook.markdown_cells} markdown) · Uploaded {formatDateTime(notebook.created_at)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {versions.length > 0 ? (
            <label className="flex items-center gap-2 rounded-lg border border-[#D4CDBA] bg-white px-3 py-1.5 text-xs text-[#333B48]">
              <span>Version:</span>
              <select
                value={activeVersionId ?? ''}
                onChange={(e) => setVersionId(e.target.value)}
                className="bg-transparent font-mono font-medium text-[#14181F] focus:outline-none"
                aria-label="Select notebook version"
              >
                {versions.map((v, idx) => (
                  <option key={v.version_id} value={v.version_id}>
                    v{idx + 1} ({shortHash(v.version_id, 10)})
                    {v.version_id === notebook.original_version_id ? ' [Original]' : ''}
                    {v.version_id === notebook.current_version_id ? ' [Current]' : ''}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          <Button
            variant="secondary"
            size="sm"
            onClick={() => setInspectorOpen((v) => !v)}
            icon={
              inspectorOpen ? (
                <PanelRightClose className="h-3.5 w-3.5" />
              ) : (
                <PanelRightOpen className="h-3.5 w-3.5" />
              )
            }
          >
            {inspectorOpen ? 'Hide Cell Context' : 'Cell Context'}
          </Button>

          <Button
            variant="secondary"
            size="sm"
            loading={downloadingArtifact === 'notebook'}
            onClick={() =>
              activeVersionId &&
              void download(notebook.notebook_id, {
                artifact: 'notebook',
                version_id: activeVersionId,
              })
            }
            icon={<Download className="h-3.5 w-3.5" />}
          >
            Download .ipynb
          </Button>

          <Link to={`/notebooks/${encodeURIComponent(notebook.notebook_id)}/analysis`}>
            <Button variant="signal" size="sm" icon={<Activity className="h-3.5 w-3.5" />}>
              Run Analysis
            </Button>
          </Link>
        </div>
      </div>

      {/* Historical Output Warning */}
      <div className="flex items-start gap-3 rounded-xl border border-[#F3D89B] bg-[#FEF7E6] px-4 py-3 text-xs text-[#7C4706]">
        <AlertTriangle className="h-4 w-4 text-[#B45309] shrink-0 mt-0.5" />
        <div>
          <strong>Historical outputs only:</strong> Saved execution counts and cell outputs shown
          below originate from the uploaded file and are <em>not</em> verified sandbox results.
        </div>
      </div>

      {/* Purpose-Built Multi-Pane Workspace */}
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Left Explorer: Cell Index & Supporting Resources */}
        <aside className="lg:col-span-3 space-y-4">
          <Card padding="sm" className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#5D6675]">
                Notebook Explorer
              </h2>
              <span className="font-mono text-[11px] text-[#5D6675]">{cells.length} cells</span>
            </div>

            <ul className="space-y-1 max-h-[380px] overflow-y-auto pr-1">
              {cells.map((cell) => {
                const cellIssues = issuesByCellId.get(cell.cell_id) ?? [];
                const isSelected = selectedCell?.cell_id === cell.cell_id;
                return (
                  <li key={cell.cell_id}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedCellId(cell.cell_id);
                        setInspectorOpen(true);
                        document
                          .getElementById(`cell-${cell.cell_id}`)
                          ?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                      }}
                      className={`w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors cursor-pointer ${
                        isSelected
                          ? 'bg-[#14181F] text-[#FCFBF8]'
                          : 'text-[#333B48] hover:bg-[#ECE8DC]'
                      }`}
                    >
                      <span className="flex items-center gap-2 min-w-0">
                        <span className="font-mono font-semibold shrink-0">
                          #{cell.cell_index + 1}
                        </span>
                        <span className="truncate opacity-80">{cell.cell_type}</span>
                      </span>
                      {cellIssues.length > 0 ? (
                        <span
                          className="inline-flex h-4 min-w-4 items-center justify-center rounded bg-[#B83B1D] px-1 font-mono text-[10px] font-semibold text-white"
                          title={`${cellIssues.length} finding(s) on this cell`}
                        >
                          {cellIssues.length}
                        </span>
                      ) : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          </Card>

          <Card padding="sm" className="space-y-2.5 bg-[#FCFBF8]">
            <h2 className="flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-[#5D6675]">
              <FileSpreadsheet className="h-3.5 w-3.5 text-[#163E72]" />
              Supporting Files ({notebook.files.length})
            </h2>
            {notebook.files.length === 0 ? (
              <p className="text-xs text-[#5D6675]">None attached.</p>
            ) : (
              <ul className="space-y-2">
                {notebook.files.map((f) => (
                  <li
                    key={f.file_id}
                    className="rounded-lg border border-[#ECE8DC] bg-white px-2.5 py-2 text-xs"
                  >
                    <div className="font-mono font-medium text-[#14181F] truncate">
                      {f.relative_path}
                    </div>
                    <div className="mt-0.5 font-mono text-[10px] text-[#5D6675]">
                      {formatBytes(f.size_bytes)} · {shortHash(f.sha256, 8)}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </aside>

        {/* Center Notebook Content */}
        <section
          className={`space-y-4 ${inspectorOpen ? 'lg:col-span-6' : 'lg:col-span-9'}`}
        >
          {cellsQuery.isLoading ? (
            <Spinner label="Loading notebook cells..." />
          ) : cellsQuery.isError ? (
            <ErrorBanner
              error={cellsQuery.error}
              title="Failed to load cells"
              onRetry={() => cellsQuery.refetch()}
            />
          ) : (
            cells.map((cell) => {
              const safeOutputs = parseSafeOutputs(cell.saved_outputs);
              const cellIssues = issuesByCellId.get(cell.cell_id) ?? [];
              const isSelected = selectedCell?.cell_id === cell.cell_id;

              return (
                <Card
                  key={cell.cell_id}
                  padding="none"
                  className={`overflow-hidden transition-colors ${
                    isSelected ? 'border-[#163E72] ring-1 ring-[#163E72]/25' : ''
                  }`}
                >
                  <div
                    id={`cell-${cell.cell_id}`}
                    onClick={() => {
                      setSelectedCellId(cell.cell_id);
                    }}
                    className="flex flex-wrap items-center justify-between gap-2 border-b border-[#ECE8DC] bg-[#FCFBF8] px-4 py-2.5 cursor-pointer"
                  >
                    <div className="flex items-center gap-2.5">
                      <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold text-[#14181F]">
                        <FileCode2 className="h-3.5 w-3.5 text-[#163E72]" />
                        {displayCellNumber(cell.cell_index)}
                      </span>
                      <Badge tone={cell.cell_type === 'code' ? 'sky' : 'neutral'}>
                        {cell.cell_type}
                      </Badge>
                      {cellIssues.length > 0 ? (
                        <Badge tone="crimson">{cellIssues.length} finding(s)</Badge>
                      ) : null}
                    </div>

                    {cell.cell_type === 'code' ? (
                      <div className="flex items-center gap-2 text-xs text-[#5D6675]">
                        <span className="font-mono">In [{cell.execution_count ?? ' '}]</span>
                        {safeOutputs.length > 0 ? (
                          <Badge tone="amber" title="Saved in uploaded file; unverified">
                            <History className="h-3 w-3" />
                            Historical Output
                          </Badge>
                        ) : null}
                      </div>
                    ) : null}
                  </div>

                  <div className="p-4 space-y-3">
                    {cell.cell_type === 'markdown' ? (
                      <div className="prose prose-sm max-w-none text-[#14181F]">
                        <ReactMarkdown>{sanitizeMarkdownInput(cell.source)}</ReactMarkdown>
                      </div>
                    ) : (
                      <pre className="ng-code-well overflow-x-auto rounded-lg p-3.5 font-mono text-xs leading-relaxed">
                        <code>{cell.source || '# (empty cell)'}</code>
                      </pre>
                    )}

                    {safeOutputs.length > 0 ? (
                      <div className="space-y-2 rounded-lg border border-[#E7C675] bg-[#FEF7E6]/50 p-3">
                        <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-[#92540A]">
                          Saved Historical Output (Unverified)
                        </div>
                        {safeOutputs.map((out, i) => {
                          if (out.kind === 'image' && out.dataUrl) {
                            return (
                              <img
                                key={i}
                                src={out.dataUrl}
                                alt={`Historical output from ${displayCellNumber(cell.cell_index)}`}
                                className="max-h-64 rounded border border-[#DED8C8] bg-white"
                              />
                            );
                          }
                          if (out.kind === 'omitted') {
                            return (
                              <div key={i} className="text-xs italic text-[#5D6675]">
                                {out.label}
                              </div>
                            );
                          }
                          return (
                            <pre
                              key={i}
                              className={`overflow-x-auto font-mono text-xs whitespace-pre-wrap ${
                                out.kind === 'error' ? 'text-[#991B1B]' : 'text-[#14181F]'
                              }`}
                            >
                              {out.text}
                            </pre>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                </Card>
              );
            })
          )}
        </section>

        {/* Right Contextual Drawer: Selected Cell Metadata & Findings (Progressive Disclosure) */}
        {inspectorOpen && selectedCell ? (
          <aside className="lg:col-span-3">
            <Card className="sticky top-20 space-y-4 bg-[#FCFBF8]">
              <div className="flex items-center justify-between border-b border-[#ECE8DC] pb-3">
                <h2 className="text-sm font-semibold text-[#14181F]">
                  {displayCellNumber(selectedCell.cell_index)} Context
                </h2>
                <button
                  type="button"
                  onClick={() => setInspectorOpen(false)}
                  className="rounded p-1 text-[#5D6675] hover:bg-[#ECE8DC] cursor-pointer"
                  aria-label="Close cell context panel"
                >
                  <PanelRightClose className="h-4 w-4" />
                </button>
              </div>

              <dl className="space-y-2 text-xs">
                <div className="flex justify-between">
                  <dt className="text-[#5D6675]">Cell ID</dt>
                  <dd className="font-mono text-[#14181F]">{selectedCell.cell_id}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-[#5D6675]">Type</dt>
                  <dd className="font-mono text-[#14181F]">{selectedCell.cell_type}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-[#5D6675]">Saved Count</dt>
                  <dd className="font-mono text-[#14181F]">
                    {selectedCell.execution_count ?? 'null'}
                  </dd>
                </div>
              </dl>

              <div className="border-t border-[#ECE8DC] pt-3 space-y-2">
                <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#5D6675]">
                  Linked Findings ({selectedCellIssues.length})
                </div>

                {selectedCellIssues.length === 0 ? (
                  <p className="text-xs text-[#5D6675]">
                    {analysisId
                      ? 'No findings attached to this cell.'
                      : 'Run analysis to inspect findings for this cell.'}
                  </p>
                ) : (
                  <ul className="space-y-2">
                    {selectedCellIssues.map((iss) => (
                      <li
                        key={iss.issue_id}
                        className="rounded-lg border border-[#DED8C8] bg-white p-2.5 text-xs space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-1">
                          <Badge tone={iss.severity === 'high' ? 'red' : 'amber'}>
                            {SEVERITY_LABELS[iss.severity]}
                          </Badge>
                          <span className="font-mono text-[10px] text-[#5D6675]">
                            {CATEGORY_LABELS[iss.category]}
                          </span>
                        </div>
                        <div className="font-medium text-[#14181F]">{iss.message}</div>
                        <Link
                          to={`/notebooks/${encodeURIComponent(notebook.notebook_id)}/findings`}
                          className="inline-flex items-center gap-1 font-mono text-[11px] text-[#163E72] hover:underline"
                        >
                          Inspect Issue <ArrowRight className="h-3 w-3" />
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </Card>
          </aside>
        ) : null}
      </div>
    </div>
  );
}
