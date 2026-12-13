import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  Cpu,
  FileCode2,
  FileSpreadsheet,
  Info,
  Play,
  Replace,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { notebookGuardApi } from '../api/serviceAdapter';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';
import { Card } from '../components/common/Card';
import { ErrorBanner } from '../components/common/ErrorBanner';
import { UPLOAD_LIMITS } from '../constants/config';
import { useWorkspace } from '../context/WorkspaceContext';
import { formatBytes } from '../utils/formatters';
import { getStagedRelativePath, validateUploadBatch } from '../utils/validators';

export function UploadPage() {
  const navigate = useNavigate();
  const { selectNotebook, setActiveJobId } = useWorkspace();

  const [notebookFile, setNotebookFile] = useState<File | null>(null);
  const [supportingFiles, setSupportingFiles] = useState<File[]>([]);
  const [dragActive, setDragActive] = useState(false);

  // Section 7 / BACKEND.md invariant: both consent controls default to disabled (false)
  const [allowAi, setAllowAi] = useState(false);
  const [runBaseline, setRunBaseline] = useState(false);

  const [submitting, setSubmitting] = useState<'inspect' | 'analyze' | null>(null);
  const [apiError, setApiError] = useState<unknown>(null);

  const validation = validateUploadBatch(notebookFile, supportingFiles);

  const handleNotebookInput = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setApiError(null);
    const nb = Array.from(files).find((f) => f.name.toLowerCase().endsWith('.ipynb')) ?? files[0];
    setNotebookFile(nb);
  };

  const handleSupportingInput = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setApiError(null);
    const next = [...supportingFiles];
    for (const f of Array.from(files)) {
      if (!next.some((existing) => existing.name === f.name && existing.size === f.size)) {
        next.push(f);
      }
    }
    setSupportingFiles(next);
  };

  const handleCombinedDrop = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setApiError(null);
    let nextNb = notebookFile;
    const nextSup = [...supportingFiles];
    for (const f of Array.from(files)) {
      if (f.name.toLowerCase().endsWith('.ipynb')) {
        nextNb = f;
      } else if (!nextSup.some((ex) => ex.name === f.name && ex.size === f.size)) {
        nextSup.push(f);
      }
    }
    setNotebookFile(nextNb);
    setSupportingFiles(nextSup);
  };

  const performUpload = async (startAnalysisImmediately: boolean) => {
    if (!validation.valid || !notebookFile || submitting) return;
    setSubmitting(startAnalysisImmediately ? 'analyze' : 'inspect');
    setApiError(null);

    try {
      const created = await notebookGuardApi.uploadNotebook(notebookFile, supportingFiles);
      selectNotebook(created.notebook_id, created.current_version_id);

      if (startAnalysisImmediately) {
        const job = await notebookGuardApi.analyzeNotebook(created.notebook_id, {
          version_id: created.current_version_id,
          run_baseline: runBaseline,
          allow_ai: allowAi,
        });
        setActiveJobId(job.job_id);
        toast.success(`Uploaded ${created.filename} and queued analysis`);
        navigate(`/notebooks/${encodeURIComponent(created.notebook_id)}/analysis`);
      } else {
        toast.success(`Uploaded ${created.filename} (${created.total_cells} cells)`);
        navigate(`/notebooks/${encodeURIComponent(created.notebook_id)}`);
      }
    } catch (err) {
      setApiError(err);
      toast.error(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setSubmitting(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="border-b border-[#DED8C8] pb-5">
        <div className="font-mono text-[11px] font-medium uppercase tracking-widest text-[#163E72]">
          Step 01 · Notebook Intake
        </div>
        <h1 className="mt-1 font-editorial text-3xl font-medium text-[#14181F]">
          Upload Notebook &amp; Supporting Resources
        </h1>
        <p className="mt-1 text-sm text-[#5D6675]">
          Provide a Python Jupyter notebook (<code className="font-mono">.ipynb</code>, nbformat v4)
          and any datasets or <code className="font-mono">requirements.txt</code> it expects. Your
          original file bytes remain immutable.
        </p>
      </div>

      {apiError ? <ErrorBanner error={apiError} title="Notebook upload rejected" /> : null}

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-8">
          {/* Primary Notebook Upload (Visually distinct from optional supporting files) */}
          <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-[#14181F]">
                  1. Primary Notebook (<code className="font-mono">.ipynb</code>)
                </h2>
                <p className="text-xs text-[#5D6675]">
                  Required · Max {UPLOAD_LIMITS.MAX_NOTEBOOK_MB} MB · Up to {UPLOAD_LIMITS.MAX_CELLS} cells
                </p>
              </div>
              <Badge tone="crimson">Required</Badge>
            </div>

            {notebookFile ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#B6E7CB] bg-[#ECFDF3]/70 p-4">
                <div className="flex items-center gap-3 min-w-0">
                  <FileCode2 className="h-5 w-5 text-[#146C3B] shrink-0" />
                  <div className="min-w-0">
                    <div className="truncate text-sm font-semibold text-[#14181F]">
                      {notebookFile.name}
                    </div>
                    <div className="font-mono text-[11px] text-[#333B48]">
                      {formatBytes(notebookFile.size)} · Ready for intake
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#D4CDBA] bg-white px-2.5 py-1.5 text-xs font-medium text-[#14181F] hover:bg-[#F3F0E8]">
                    <Replace className="h-3.5 w-3.5" />
                    Replace
                    <input
                      type="file"
                      accept=".ipynb"
                      onChange={(e) => handleNotebookInput(e.target.files)}
                      className="sr-only"
                    />
                  </label>
                  <button
                    type="button"
                    onClick={() => setNotebookFile(null)}
                    className="rounded-md border border-[#FECACA] bg-white p-1.5 text-[#991B1B] hover:bg-[#FEF2F2] cursor-pointer"
                    aria-label="Remove notebook file"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ) : (
              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragActive(true);
                }}
                onDragLeave={() => setDragActive(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragActive(false);
                  handleCombinedDrop(e.dataTransfer.files);
                }}
                className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors ${
                  dragActive
                    ? 'border-[#163E72] bg-[#EFF4FF]'
                    : 'border-[#C8C0AC] bg-[#FCFBF8] hover:border-[#163E72]'
                }`}
              >
                <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl border border-[#DED8C8] bg-white text-[#163E72]">
                  <UploadCloud className="h-5 w-5" />
                </div>
                <p className="text-sm font-semibold text-[#14181F]">
                  Drop your <code className="font-mono text-[#163E72]">.ipynb</code> notebook here
                </p>
                <p className="mt-1 text-xs text-[#5D6675]">
                  Or click to select from disk (you may also drop supporting datasets together)
                </p>
                <input
                  type="file"
                  accept=".ipynb"
                  onChange={(e) => handleNotebookInput(e.target.files)}
                  className="sr-only"
                />
              </label>
            )}
          </Card>

          {/* Optional Supporting Files */}
          <Card className="space-y-4 bg-[#FCFBF8]">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-[#14181F]">
                  2. Optional Supporting Resources
                </h2>
                <p className="text-xs text-[#5D6675]">
                  Datasets ({UPLOAD_LIMITS.ALLOWED_SUPPORTING_EXTS.join(', ')}) staged under{' '}
                  <code className="font-mono">data/&lt;filename&gt;</code> or{' '}
                  <code className="font-mono">requirements.txt</code> at workspace root.
                </p>
              </div>
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#D4CDBA] bg-white px-3 py-1.5 text-xs font-medium text-[#14181F] hover:bg-[#ECE8DC]">
                <FileSpreadsheet className="h-3.5 w-3.5 text-[#163E72]" />
                Add Files
                <input
                  type="file"
                  multiple
                  accept=".csv,.tsv,.json,.txt,.parquet,.npy"
                  onChange={(e) => handleSupportingInput(e.target.files)}
                  className="sr-only"
                />
              </label>
            </div>

            {supportingFiles.length === 0 ? (
              <p className="rounded-lg border border-[#ECE8DC] bg-white px-4 py-3 text-xs text-[#5D6675]">
                No supporting files attached.
              </p>
            ) : (
              <ul className="divide-y divide-[#ECE8DC] rounded-lg border border-[#DED8C8] bg-white">
                {supportingFiles.map((f, idx) => (
                  <li
                    key={`${f.name}-${idx}`}
                    className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-[#14181F]">{f.name}</div>
                      <div className="font-mono text-[11px] text-[#5D6675]">
                        Staged as: {getStagedRelativePath(f.name)} · {formatBytes(f.size)}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setSupportingFiles((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="rounded p-1.5 text-[#5D6675] hover:bg-[#FEF2F2] hover:text-[#991B1B] cursor-pointer"
                      aria-label={`Remove ${f.name}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {notebookFile && !validation.valid ? (
              <div className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] p-3.5 space-y-1.5">
                {validation.errors.map((err, i) => (
                  <div key={i} className="flex items-start gap-2 text-xs text-[#991B1B]">
                    <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>
                      <strong>{err.filename}:</strong> {err.message}
                    </span>
                  </div>
                ))}
              </div>
            ) : null}
          </Card>

          {/* Analysis Configuration & Explicit Consent Controls */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[#14181F]">
                3. Analysis Configuration &amp; Consent
              </h2>
              <Badge tone="neutral">Defaults Off</Badge>
            </div>

            <div className="grid gap-3.5 sm:grid-cols-2">
              <label className="flex items-start gap-3 rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-3.5 cursor-pointer hover:border-[#163E72]">
                <input
                  type="checkbox"
                  checked={allowAi}
                  onChange={(e) => setAllowAi(e.target.checked)}
                  disabled={submitting !== null}
                  className="mt-0.5 h-4 w-4 accent-[#163E72]"
                />
                <div className="text-xs space-y-1">
                  <div className="font-semibold text-[#14181F]">Allow AI-assisted analysis</div>
                  <p className="text-[#5D6675] leading-relaxed">
                    Minimized notebook code and metadata may be transferred to Agnes AI for
                    explanations and candidate repairs. Raw datasets are never transferred.
                  </p>
                </div>
              </label>

              <label className="flex items-start gap-3 rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-3.5 cursor-pointer hover:border-[#163E72]">
                <input
                  type="checkbox"
                  checked={runBaseline}
                  onChange={(e) => setRunBaseline(e.target.checked)}
                  disabled={submitting !== null}
                  className="mt-0.5 h-4 w-4 accent-[#163E72]"
                />
                <div className="text-xs space-y-1">
                  <div className="font-semibold text-[#14181F] flex items-center gap-1.5">
                    <Cpu className="h-3.5 w-3.5 text-[#146C3B]" />
                    Run original notebook
                  </div>
                  <p className="text-[#5D6675] leading-relaxed">
                    Executes the original notebook in an isolated, network-disabled container to
                    establish a baseline execution result before any repairs.
                  </p>
                </div>
              </label>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#ECE8DC] pt-4">
              <span className="font-mono text-[11px] text-[#5D6675]">
                Batch: {formatBytes(validation.totalBytes)} / {UPLOAD_LIMITS.MAX_UPLOAD_MB} MB
              </span>

              <div className="flex flex-wrap items-center gap-2.5">
                <Button
                  variant="secondary"
                  loading={submitting === 'inspect'}
                  disabled={!validation.valid || submitting !== null}
                  onClick={() => void performUpload(false)}
                  icon={<ArrowRight className="h-4 w-4" />}
                >
                  Upload &amp; Inspect First
                </Button>
                <Button
                  variant="signal"
                  loading={submitting === 'analyze'}
                  disabled={!validation.valid || submitting !== null}
                  onClick={() => void performUpload(true)}
                  icon={<Play className="h-4 w-4" />}
                >
                  Upload &amp; Begin Analysis
                </Button>
              </div>
            </div>
          </Card>
        </div>

        {/* Limits & Rules */}
        <div className="space-y-4 lg:col-span-4">
          <Card className="space-y-3 bg-[#FCFBF8]">
            <div className="flex items-center gap-2 text-sm font-semibold text-[#14181F]">
              <Info className="h-4 w-4 text-[#163E72]" />
              Configured Intake Limits
            </div>
            <dl className="divide-y divide-[#ECE8DC] text-xs">
              <div className="flex justify-between py-2">
                <dt className="text-[#5D6675]">Format</dt>
                <dd className="font-mono text-[#14181F]">nbformat v4 (.ipynb)</dd>
              </div>
              <div className="flex justify-between py-2">
                <dt className="text-[#5D6675]">Max notebook size</dt>
                <dd className="font-mono text-[#14181F]">{UPLOAD_LIMITS.MAX_NOTEBOOK_MB} MB</dd>
              </div>
              <div className="flex justify-between py-2">
                <dt className="text-[#5D6675]">Max cell count</dt>
                <dd className="font-mono text-[#14181F]">{UPLOAD_LIMITS.MAX_CELLS}</dd>
              </div>
              <div className="flex justify-between py-2">
                <dt className="text-[#5D6675]">Max total upload</dt>
                <dd className="font-mono text-[#14181F]">{UPLOAD_LIMITS.MAX_UPLOAD_MB} MB</dd>
              </div>
            </dl>
          </Card>

          <Card className="space-y-2">
            <h3 className="text-sm font-semibold text-[#14181F]">No Silent Execution</h3>
            <p className="text-xs leading-relaxed text-[#5D6675]">
              Uploading never executes notebook code on your host machine or inside a container
              without explicit authorization. Static AST parsing inspects notebook structure
              safely without running cells.
            </p>
          </Card>
        </div>
      </div>
    </div>
  );
}
