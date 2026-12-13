import { UPLOAD_LIMITS } from '../constants/config';
import type {
  Analysis,
  Cell,
  Check,
  Execution,
  FileInfo,
  HealthResponse,
  ID,
  Issue,
  Job,
  Notebook,
  NotebookHistory,
  Repair,
  Report,
  Verification,
  Version,
} from '../types/api';
import { getStagedRelativePath } from '../utils/validators';
import { NotebookGuardApiError } from '../api/client';
import type {
  AnalyzeRequest,
  ApplyRepairsRequest,
  DownloadArtifactParams,
  ExecuteRequest,
  ReanalyzeRequest,
  ReviewRepairRequest,
} from '../api/requests';
import {
  INITIAL_MOCK_BUNDLES,
  mockSandboxEnvironment,
  type MockNotebookBundle,
} from './fixtures';

interface InternalMockJob {
  job: Job;
  kind: 'analyze' | 'execute' | 'reanalyze';
  notebookId: ID;
  versionId: ID;
  runBaseline?: boolean;
  allowAi?: boolean;
  parentAnalysisId?: ID;
  failedExecutionId?: ID;
  stages: string[];
  stageIdx: number;
  pollCount: number;
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function makeId(prefix: string): string {
  return `${prefix}-${Math.random().toString(36).slice(2, 10)}`;
}

async function pseudoSha256(text: string): Promise<string> {
  if (typeof crypto !== 'undefined' && crypto.subtle) {
    const data = new TextEncoder().encode(text);
    const digest = await crypto.subtle.digest('SHA-256', data);
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  }
  let h = 0;
  for (let i = 0; i < text.length; i += 1) {
    h = (Math.imul(31, h) + text.charCodeAt(i)) | 0;
  }
  return Math.abs(h).toString(16).padStart(64, '0');
}

class MockNotebookGuardService {
  private bundles: Map<ID, MockNotebookBundle> = new Map();
  private jobs: Map<ID, InternalMockJob> = new Map();
  private executionsIndex: Map<ID, { notebookId: ID; execution: Execution }> = new Map();
  private repairsIndex: Map<ID, { notebookId: ID; analysisId: ID }> = new Map();
  private roundCountByAnalysis: Map<ID, number> = new Map();

  constructor() {
    this.reset();
  }

  reset(): void {
    this.bundles.clear();
    this.jobs.clear();
    this.executionsIndex.clear();
    this.repairsIndex.clear();
    this.roundCountByAnalysis.clear();

    for (const rawBundle of INITIAL_MOCK_BUNDLES) {
      const bundle = clone(rawBundle);
      this.bundles.set(bundle.notebook.notebook_id, bundle);
      for (const exec of bundle.executions) {
        this.executionsIndex.set(exec.execution_id, {
          notebookId: bundle.notebook.notebook_id,
          execution: exec,
        });
      }
      for (const [analysisId, repairs] of Object.entries(bundle.repairsByAnalysis)) {
        for (const repair of repairs) {
          this.repairsIndex.set(repair.repair_id, {
            notebookId: bundle.notebook.notebook_id,
            analysisId,
          });
        }
      }
    }
  }

  private getBundle(notebookId: ID): MockNotebookBundle {
    const bundle = this.bundles.get(notebookId);
    if (!bundle) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', `Notebook "${notebookId}" not found.`);
    }
    return bundle;
  }

  async getHealth(): Promise<HealthResponse> {
    return {
      status: 'ok',
      sandbox_available: true,
      ai_configured: true,
    };
  }

  async listNotebooks(): Promise<{ notebooks: Notebook[] }> {
    const notebooks = Array.from(this.bundles.values())
      .map((b) => clone(b.notebook))
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    return { notebooks };
  }

  async getNotebook(notebookId: ID): Promise<Notebook> {
    return clone(this.getBundle(notebookId).notebook);
  }

  async getCells(notebookId: ID, versionId: ID): Promise<{ cells: Cell[] }> {
    const bundle = this.getBundle(notebookId);
    const cells = bundle.cellsByVersion[versionId];
    if (!cells) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', `Version "${versionId}" not found.`);
    }
    return { cells: clone(cells) };
  }

  async uploadNotebook(notebookFile: File, files: File[]): Promise<Notebook> {
    const rawText = await notebookFile.text();
    let parsed: {
      nbformat?: number;
      cells?: Array<{
        id?: string;
        cell_type?: string;
        source?: string | string[];
        execution_count?: number | null;
        outputs?: unknown[];
      }>;
      metadata?: { kernelspec?: { language?: string } };
    };

    try {
      parsed = JSON.parse(rawText);
    } catch {
      throw new NotebookGuardApiError(
        400,
        'INVALID_NOTEBOOK',
        'Uploaded file is not valid JSON.',
      );
    }

    if (parsed.nbformat !== 4 || !Array.isArray(parsed.cells)) {
      throw new NotebookGuardApiError(
        400,
        'UNSUPPORTED_NOTEBOOK',
        'Only nbformat v4 Jupyter notebooks are supported.',
      );
    }

    if (parsed.cells.length > UPLOAD_LIMITS.MAX_CELLS) {
      throw new NotebookGuardApiError(
        400,
        'INVALID_NOTEBOOK',
        `Notebook exceeds maximum of ${UPLOAD_LIMITS.MAX_CELLS} cells.`,
      );
    }

    const kernelLang = parsed.metadata?.kernelspec?.language;
    if (kernelLang && kernelLang.toLowerCase() !== 'python') {
      throw new NotebookGuardApiError(
        400,
        'UNSUPPORTED_NOTEBOOK',
        `Unsupported kernel language "${kernelLang}". Only Python notebooks are supported.`,
      );
    }

    const notebookId = makeId('nb');
    const versionId = makeId('ver');
    const createdAt = new Date().toISOString();
    const nbSha = await pseudoSha256(rawText);

    const cells: Cell[] = parsed.cells.map((rawCell, idx) => {
      const source = Array.isArray(rawCell.source)
        ? rawCell.source.join('')
        : String(rawCell.source ?? '');
      const cellType =
        rawCell.cell_type === 'markdown' || rawCell.cell_type === 'raw'
          ? rawCell.cell_type
          : 'code';
      return {
        cell_id: rawCell.id ? String(rawCell.id) : `${notebookId}-c-${idx}`,
        cell_index: idx,
        cell_type: cellType,
        source,
        execution_count:
          cellType === 'code' && typeof rawCell.execution_count === 'number'
            ? rawCell.execution_count
            : null,
        saved_outputs: Array.isArray(rawCell.outputs) ? rawCell.outputs.slice(0, 10) : [],
      };
    });

    const fileInfos: FileInfo[] = await Promise.all(
      files.map(async (f) => ({
        file_id: makeId('file'),
        relative_path: getStagedRelativePath(f.name),
        size_bytes: f.size,
        sha256: await pseudoSha256(`${f.name}:${f.size}`),
      })),
    );

    const notebook: Notebook = {
      notebook_id: notebookId,
      filename: notebookFile.name,
      original_version_id: versionId,
      current_version_id: versionId,
      total_cells: cells.length,
      code_cells: cells.filter((c) => c.cell_type === 'code').length,
      markdown_cells: cells.filter((c) => c.cell_type === 'markdown').length,
      created_at: createdAt,
      files: fileInfos,
    };

    const version: Version = {
      version_id: versionId,
      notebook_id: notebookId,
      parent_version_id: null,
      sha256: nbSha,
      created_at: createdAt,
    };

    this.bundles.set(notebookId, {
      notebook,
      versions: [version],
      cellsByVersion: { [versionId]: cells },
      analyses: [],
      issuesByAnalysis: {},
      repairsByAnalysis: {},
      executions: [],
      verifications: [],
      reports: [],
    });

    return clone(notebook);
  }

  async analyzeNotebook(notebookId: ID, payload: AnalyzeRequest): Promise<Job> {
    const bundle = this.getBundle(notebookId);
    if (!bundle.cellsByVersion[payload.version_id]) {
      throw new NotebookGuardApiError(
        404,
        'NOT_FOUND',
        `Version "${payload.version_id}" not found.`,
      );
    }

    const stages: string[] = ['queued', 'parsing', 'static_analysis'];
    if (payload.run_baseline) stages.push('baseline_execution');
    if (payload.allow_ai) stages.push('ai_analysis');
    stages.push('completed');

    const jobId = makeId('job');
    const job: Job = {
      job_id: jobId,
      status: 'queued',
      stage: 'queued',
      result: null,
      error: null,
    };

    this.jobs.set(jobId, {
      job,
      kind: 'analyze',
      notebookId,
      versionId: payload.version_id,
      runBaseline: payload.run_baseline,
      allowAi: payload.allow_ai,
      stages,
      stageIdx: 0,
      pollCount: 0,
    });

    return clone(job);
  }

  async executeVersion(notebookId: ID, payload: ExecuteRequest): Promise<Job> {
    const bundle = this.getBundle(notebookId);
    if (!bundle.cellsByVersion[payload.version_id]) {
      throw new NotebookGuardApiError(
        404,
        'NOT_FOUND',
        `Version "${payload.version_id}" not found.`,
      );
    }

    const jobId = makeId('job');
    const job: Job = {
      job_id: jobId,
      status: 'queued',
      stage: 'queued',
      result: null,
      error: null,
    };

    this.jobs.set(jobId, {
      job,
      kind: 'execute',
      notebookId,
      versionId: payload.version_id,
      stages: ['queued', 'executing', 'verifying', 'completed'],
      stageIdx: 0,
      pollCount: 0,
    });

    return clone(job);
  }

  async reanalyzeNotebook(notebookId: ID, payload: ReanalyzeRequest): Promise<Job> {
    this.getBundle(notebookId);
    const execEntry = this.executionsIndex.get(payload.execution_id);
    if (!execEntry || execEntry.notebookId !== notebookId) {
      throw new NotebookGuardApiError(
        404,
        'NOT_FOUND',
        `Execution "${payload.execution_id}" not found for notebook.`,
      );
    }

    const prevRounds = this.roundCountByAnalysis.get(payload.analysis_id) ?? 0;
    if (prevRounds >= UPLOAD_LIMITS.MAX_AI_REPAIR_ROUNDS) {
      throw new NotebookGuardApiError(
        409,
        'REPAIR_LIMIT',
        `Maximum of ${UPLOAD_LIMITS.MAX_AI_REPAIR_ROUNDS} additional AI repair rounds reached for this analysis lineage.`,
      );
    }
    this.roundCountByAnalysis.set(payload.analysis_id, prevRounds + 1);

    const jobId = makeId('job');
    const job: Job = {
      job_id: jobId,
      status: 'queued',
      stage: 'queued',
      result: null,
      error: null,
    };

    this.jobs.set(jobId, {
      job,
      kind: 'reanalyze',
      notebookId,
      versionId: execEntry.execution.version_id,
      allowAi: true,
      parentAnalysisId: payload.analysis_id,
      failedExecutionId: payload.execution_id,
      stages: ['queued', 'ai_analysis', 'completed'],
      stageIdx: 0,
      pollCount: 0,
    });

    return clone(job);
  }

  async getJob(jobId: ID): Promise<Job> {
    const entry = this.jobs.get(jobId);
    if (!entry) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', `Job "${jobId}" not found.`);
    }

    entry.pollCount += 1;
    if (entry.job.status === 'completed' || entry.job.status === 'failed') {
      return clone(entry.job);
    }

    // Advance one stage per poll to mimic realistic backend worker progress
    if (entry.stageIdx < entry.stages.length - 1) {
      entry.stageIdx += 1;
    }
    const stage = entry.stages[entry.stageIdx];
    entry.job.stage = stage;

    if (stage === 'completed') {
      if (entry.kind === 'analyze' || entry.kind === 'reanalyze') {
        const analysisId = await this.finalizeAnalysis(entry);
        entry.job.status = 'completed';
        entry.job.result = { analysis_id: analysisId };
      } else {
        const executionId = this.finalizeExecution(entry);
        entry.job.status = 'completed';
        entry.job.result = { execution_id: executionId };
      }
    } else {
      entry.job.status = 'running';
    }

    return clone(entry.job);
  }

  private evaluateNotebookSimulation(
    bundle: MockNotebookBundle,
    versionId: ID,
  ): {
    execution: Execution;
    detectedIssues: Array<{
      category: Issue['category'];
      cell: Cell;
      severity: Issue['severity'];
      source: Issue['source'];
      status: Issue['status'];
      message: string;
      evidence: string[];
      explanation: string;
      replacementSource?: string;
      moveBeforeCellId?: ID;
    }>;
  } {
    const cells = bundle.cellsByVersion[versionId] ?? [];
    const codeCells = cells.filter((c) => c.cell_type === 'code');
    const execId = makeId('exec');

    const detectedIssues: Array<{
      category: Issue['category'];
      cell: Cell;
      severity: Issue['severity'];
      source: Issue['source'];
      status: Issue['status'];
      message: string;
      evidence: string[];
      explanation: string;
      replacementSource?: string;
      moveBeforeCellId?: ID;
    }> = [];

    let failedCellId: ID | null = null;
    let execError: string | null = null;
    let completedCount = 0;
    const cellResults = codeCells.map((c) => ({
      cell_id: c.cell_id,
      status: 'not_run' as 'passed' | 'failed' | 'not_run',
      duration_ms: null as number | null,
      error: null as string | null,
      output_excerpt: null as string | null,
    }));

    // Static + simulated runtime checks on cells in display order
    const definedVars = new Set<string>();
    const laterDefinedVars = new Map<string, Cell>();

    for (const c of codeCells) {
      if (/\bX_train\b\s*,/.test(c.source) || /^\s*X_train\s*=/m.test(c.source)) {
        laterDefinedVars.set('X_train', c);
      }
    }

    for (let i = 0; i < codeCells.length; i += 1) {
      const cell = codeCells[i];
      const src = cell.source;

      // Check missing dependency (xgboost)
      if (/\bimport\s+xgboost\b|\bfrom\s+xgboost\b/.test(src)) {
        if (!failedCellId) {
          failedCellId = cell.cell_id;
          execError = "ModuleNotFoundError: No module named 'xgboost'";
          cellResults[i] = {
            cell_id: cell.cell_id,
            status: 'failed',
            duration_ms: 42,
            error: execError,
            output_excerpt: null,
          };
        }
        detectedIssues.push({
          category: 'missing_dependency',
          cell,
          severity: 'high',
          source: 'static',
          status: 'potential',
          message: 'Package "xgboost" is not installed in the pinned sandbox environment',
          evidence: ['Import "xgboost" absent from notebookguard-sandbox:dev package manifest'],
          explanation:
            'NotebookGuard does not auto-install unverified packages. Add xgboost to a reviewed sandbox profile or revise the notebook.',
        });
        continue;
      }

      // Check hardcoded Windows or macOS/Linux user paths
      const pathMatch = src.match(/(['"])([A-Za-z]:\\[^'"]+|\/Users\/[^'"]+|\/home\/[^'"]+)\1/);
      if (pathMatch) {
        const rawPath = pathMatch[2];
        const basename = rawPath.split(/[/\\]/).pop() ?? 'dataset.csv';
        const matchingFile = bundle.notebook.files.find(
          (f) => f.relative_path.toLowerCase() === `data/${basename}`.toLowerCase(),
        );
        if (!failedCellId) {
          failedCellId = cell.cell_id;
          execError = `FileNotFoundError: [Errno 2] No such file or directory: '${rawPath}'`;
          cellResults[i] = {
            cell_id: cell.cell_id,
            status: 'failed',
            duration_ms: 38,
            error: execError,
            output_excerpt: null,
          };
        }
        detectedIssues.push({
          category: 'hardcoded_path',
          cell,
          severity: 'high',
          source: 'static',
          status: 'potential',
          message: `Hardcoded machine-specific path "${rawPath}"`,
          evidence: [`AST string literal: ${rawPath}`],
          explanation: matchingFile
            ? `Uploaded file "${matchingFile.relative_path}" matches the filename. Confirm it is the intended dataset.`
            : 'Absolute local file path is not portable; upload the dataset and reference data/<filename>.',
          replacementSource: matchingFile
            ? src.replace(pathMatch[0], `"${matchingFile.relative_path}"`).replace(/r"/g, '"')
            : undefined,
        });
        continue;
      }

      // Check wrong cell order for X_train
      if (/\bX_train\b/.test(src) && !/X_train\s*,/.test(src) && !definedVars.has('X_train')) {
        if (!failedCellId) {
          failedCellId = cell.cell_id;
          execError = "NameError: name 'X_train' is not defined";
          cellResults[i] = {
            cell_id: cell.cell_id,
            status: 'failed',
            duration_ms: 19,
            error: execError,
            output_excerpt: null,
          };
        }
        const defCell = laterDefinedVars.get('X_train');
        detectedIssues.push({
          category: 'execution_order',
          cell,
          severity: 'high',
          source: 'static',
          status: 'potential',
          message: 'Variable "X_train" used before definition in displayed notebook order',
          evidence: [
            defCell
              ? `Defined later in Cell #${defCell.cell_index + 1}`
              : 'Not defined in preceding cells',
          ],
          explanation: defCell
            ? `Move Cell #${defCell.cell_index + 1} before Cell #${cell.cell_index + 1} so variables are defined before use.`
            : 'Ensure train_test_split runs before model fitting.',
          moveBeforeCellId: defCell ? cell.cell_id : undefined,
        });
        continue;
      }

      if (/X_train\s*,/.test(src)) {
        definedVars.add('X_train');
      }

      // Check unseeded train_test_split
      if (/train_test_split\([^)]*\)/.test(src) && !/random_state\s*=/.test(src)) {
        detectedIssues.push({
          category: 'randomness',
          cell,
          severity: 'medium',
          source: 'static',
          status: 'potential',
          message: 'Unseeded train_test_split call may vary across runs',
          evidence: ['Call to train_test_split() omits random_state parameter'],
          explanation:
            'Adding random_state=42 ensures deterministic splitting across clean executions.',
          replacementSource: src.replace(
            /train_test_split\(([^)]+)\)/,
            'train_test_split($1, random_state=42)',
          ),
        });
      }

      if (!failedCellId) {
        completedCount += 1;
        cellResults[i] = {
          cell_id: cell.cell_id,
          status: 'passed',
          duration_ms: 210 + i * 95,
          error: null,
          output_excerpt: i === codeCells.length - 1 ? 'Completed cell cleanly' : null,
        };
      }
    }

    const resourceHashes: Record<string, string> = {};
    for (const f of bundle.notebook.files) {
      resourceHashes[f.relative_path] = f.sha256.slice(0, 32);
    }

    const execution: Execution = {
      execution_id: execId,
      version_id: versionId,
      status: failedCellId ? 'failed' : 'passed',
      duration_ms: cellResults.reduce((acc, c) => acc + (c.duration_ms ?? 0), 0) + 320,
      total_code_cells: codeCells.length,
      completed_code_cells: completedCount,
      failed_cell_id: failedCellId,
      error: execError,
      cells: cellResults,
      environment: {
        ...mockSandboxEnvironment,
        resource_hashes: resourceHashes,
      },
    };

    return { execution, detectedIssues };
  }

  private async finalizeAnalysis(jobEntry: InternalMockJob): Promise<ID> {
    const bundle = this.getBundle(jobEntry.notebookId);
    const { execution: simExec, detectedIssues } = this.evaluateNotebookSimulation(
      bundle,
      jobEntry.versionId,
    );

    let baselineExecId: ID | null = null;
    if (jobEntry.runBaseline) {
      bundle.executions.push(simExec);
      this.executionsIndex.set(simExec.execution_id, {
        notebookId: bundle.notebook.notebook_id,
        execution: simExec,
      });
      baselineExecId = simExec.execution_id;
    }

    const analysisId = makeId('ana');
    const warnings: string[] = [];
    if (!jobEntry.allowAi) {
      warnings.push('AI analysis skipped because external Agnes AI consent was not enabled.');
    }

    const analysis: Analysis = {
      analysis_id: analysisId,
      version_id: jobEntry.versionId,
      baseline_execution_id: baselineExecId,
      ai_status: jobEntry.allowAi ? 'completed' : 'skipped',
      warnings,
    };

    const issues: Issue[] = [];
    const repairs: Repair[] = [];
    const cells = bundle.cellsByVersion[jobEntry.versionId] ?? [];

    for (const item of detectedIssues) {
      const issueId = makeId('iss');
      const repairIds: ID[] = [];
      const isRuntimeFailed =
        Boolean(baselineExecId) && simExec.failed_cell_id === item.cell.cell_id;

      if (jobEntry.allowAi && (item.replacementSource || item.moveBeforeCellId)) {
        const repairId = makeId('rep');
        repairIds.push(repairId);
        const targetCell =
          item.moveBeforeCellId
            ? cells.find((c) => /\bX_train\s*,/.test(c.source)) ?? item.cell
            : item.cell;
        const sourceSha = await pseudoSha256(targetCell.source);

        const repair: Repair = {
          repair_id: repairId,
          issue_id: issueId,
          version_id: jobEntry.versionId,
          operations: item.moveBeforeCellId
            ? [
                {
                  op: 'move_cell',
                  cell_id: targetCell.cell_id,
                  before_cell_id: item.moveBeforeCellId,
                  expected_source_sha256: sourceSha,
                },
              ]
            : [
                {
                  op: 'replace_cell',
                  cell_id: item.cell.cell_id,
                  expected_source_sha256: sourceSha,
                  replacement_source: item.replacementSource!,
                },
              ],
          explanation: item.explanation,
          assumptions: ['Review generated diff carefully before approving.'],
          decision: 'pending',
          applied_version_id: null,
        };
        repairs.push(repair);
        this.repairsIndex.set(repairId, {
          notebookId: bundle.notebook.notebook_id,
          analysisId,
        });
      }

      issues.push({
        issue_id: issueId,
        analysis_id: analysisId,
        version_id: jobEntry.versionId,
        category: item.category,
        cell_id: item.cell.cell_id,
        cell_index: item.cell.cell_index,
        severity: item.severity,
        status: isRuntimeFailed ? 'confirmed_failure' : item.status,
        source: isRuntimeFailed ? 'runtime' : item.source,
        message: item.message,
        evidence: isRuntimeFailed
          ? [...item.evidence, `Runtime failure: ${simExec.error ?? 'Execution failed'}`]
          : item.evidence,
        explanation: jobEntry.allowAi ? item.explanation : null,
        repair_ids: repairIds,
      });
    }

    bundle.analyses.push(analysis);
    bundle.issuesByAnalysis[analysisId] = issues;
    bundle.repairsByAnalysis[analysisId] = repairs;

    return analysisId;
  }

  private finalizeExecution(jobEntry: InternalMockJob): ID {
    const bundle = this.getBundle(jobEntry.notebookId);
    const { execution } = this.evaluateNotebookSimulation(bundle, jobEntry.versionId);
    bundle.executions.push(execution);
    this.executionsIndex.set(execution.execution_id, {
      notebookId: bundle.notebook.notebook_id,
      execution,
    });
    return execution.execution_id;
  }

  async getAnalysis(notebookId: ID, analysisId: ID): Promise<Analysis> {
    const bundle = this.getBundle(notebookId);
    const analysis = bundle.analyses.find((a) => a.analysis_id === analysisId);
    if (!analysis) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', `Analysis "${analysisId}" not found.`);
    }
    return clone(analysis);
  }

  async getIssues(notebookId: ID, analysisId: ID): Promise<{ issues: Issue[] }> {
    const bundle = this.getBundle(notebookId);
    const issues = bundle.issuesByAnalysis[analysisId];
    if (!issues) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', `Analysis "${analysisId}" not found.`);
    }
    return { issues: clone(issues) };
  }

  async getRepairs(notebookId: ID, analysisId: ID): Promise<{ repairs: Repair[] }> {
    const bundle = this.getBundle(notebookId);
    const repairs = bundle.repairsByAnalysis[analysisId];
    if (!repairs) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', `Analysis "${analysisId}" not found.`);
    }
    return { repairs: clone(repairs) };
  }

  async reviewRepair(repairId: ID, payload: ReviewRepairRequest): Promise<Repair> {
    const loc = this.repairsIndex.get(repairId);
    if (!loc) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', `Repair "${repairId}" not found.`);
    }
    const bundle = this.getBundle(loc.notebookId);
    const repairs = bundle.repairsByAnalysis[loc.analysisId] ?? [];
    const repair = repairs.find((r) => r.repair_id === repairId);
    if (!repair) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', `Repair "${repairId}" not found.`);
    }
    if (repair.applied_version_id) {
      throw new NotebookGuardApiError(
        409,
        'REPAIR_CONFLICT',
        'Repair has already been applied to an immutable version.',
      );
    }

    if (payload.decision === 'edited') {
      if (!payload.operations || payload.operations.length === 0) {
        throw new NotebookGuardApiError(
          400,
          'INVALID_REQUEST',
          'Edited decision requires complete operations payload.',
        );
      }
      // Enforce expected_source_sha256 preservation invariant
      for (let i = 0; i < repair.operations.length; i += 1) {
        const orig = repair.operations[i];
        const edited = payload.operations[i];
        if (!edited || orig.expected_source_sha256 !== edited.expected_source_sha256) {
          throw new NotebookGuardApiError(
            409,
            'STALE_VERSION',
            'Operation expected_source_sha256 does not match server cell digest.',
          );
        }
      }
      repair.operations = clone(payload.operations);
    }

    repair.decision = payload.decision;
    return clone(repair);
  }

  async applyRepairs(notebookId: ID, payload: ApplyRepairsRequest): Promise<Version> {
    const bundle = this.getBundle(notebookId);
    if (payload.version_id !== bundle.notebook.current_version_id) {
      throw new NotebookGuardApiError(
        409,
        'STALE_VERSION',
        'Notebook current version changed. Refresh cells and re-review repairs.',
      );
    }
    if (!payload.repair_ids.length) {
      throw new NotebookGuardApiError(
        400,
        'INVALID_REQUEST',
        'At least one approved repair_id must be provided.',
      );
    }

    const baseCells = bundle.cellsByVersion[payload.version_id];
    if (!baseCells) {
      throw new NotebookGuardApiError(404, 'NOT_FOUND', 'Target version not found.');
    }

    const allRepairs = Object.values(bundle.repairsByAnalysis).flat();
    const targetRepairs: Repair[] = [];

    for (const rid of payload.repair_ids) {
      const rep = allRepairs.find((r) => r.repair_id === rid);
      if (!rep) {
        throw new NotebookGuardApiError(404, 'NOT_FOUND', `Repair "${rid}" not found.`);
      }
      if (rep.version_id !== payload.version_id) {
        throw new NotebookGuardApiError(
          409,
          'STALE_VERSION',
          `Repair "${rid}" targets an older version.`,
        );
      }
      if (rep.decision !== 'accepted' && rep.decision !== 'edited') {
        throw new NotebookGuardApiError(
          409,
          'REPAIR_CONFLICT',
          `Repair "${rid}" must be accepted or edited before applying.`,
        );
      }
      targetRepairs.push(rep);
    }

    // Clone cells and clear stale outputs & execution counts per BACKEND.md
    let nextCells: Cell[] = clone(baseCells).map((c) => ({
      ...c,
      execution_count: null,
      saved_outputs: [],
    }));

    const touchedReplaceCells = new Set<ID>();
    for (const rep of targetRepairs) {
      for (const op of rep.operations) {
        if (op.op === 'replace_cell') {
          if (touchedReplaceCells.has(op.cell_id)) {
            throw new NotebookGuardApiError(
              409,
              'REPAIR_CONFLICT',
              `Multiple repairs modify cell "${op.cell_id}".`,
            );
          }
          touchedReplaceCells.add(op.cell_id);
          const idx = nextCells.findIndex((c) => c.cell_id === op.cell_id);
          if (idx === -1) {
            throw new NotebookGuardApiError(409, 'STALE_VERSION', 'Target cell missing.');
          }
          nextCells[idx].source = op.replacement_source;
        } else if (op.op === 'move_cell') {
          const fromIdx = nextCells.findIndex((c) => c.cell_id === op.cell_id);
          const beforeIdx = nextCells.findIndex((c) => c.cell_id === op.before_cell_id);
          if (fromIdx === -1 || beforeIdx === -1) {
            throw new NotebookGuardApiError(409, 'STALE_VERSION', 'Move target cell missing.');
          }
          const [moved] = nextCells.splice(fromIdx, 1);
          const adjustedBeforeIdx = nextCells.findIndex((c) => c.cell_id === op.before_cell_id);
          nextCells.splice(adjustedBeforeIdx, 0, moved);
        }
      }
    }

    nextCells = nextCells.map((c, idx) => ({ ...c, cell_index: idx }));
    const newVersionId = makeId('ver');
    const newSha = await pseudoSha256(JSON.stringify(nextCells));
    const newVersion: Version = {
      version_id: newVersionId,
      notebook_id: notebookId,
      parent_version_id: payload.version_id,
      sha256: newSha,
      created_at: new Date().toISOString(),
    };

    bundle.versions.push(newVersion);
    bundle.cellsByVersion[newVersionId] = nextCells;
    bundle.notebook.current_version_id = newVersionId;
    for (const rep of targetRepairs) {
      rep.applied_version_id = newVersionId;
    }

    return clone(newVersion);
  }

  async getExecution(executionId: ID): Promise<Execution> {
    const entry = this.executionsIndex.get(executionId);
    if (!entry) {
      throw new NotebookGuardApiError(
        404,
        'NOT_FOUND',
        `Execution "${executionId}" not found.`,
      );
    }
    return clone(entry.execution);
  }

  private buildVerificationInternal(
    bundle: MockNotebookBundle,
    executionId: ID,
    analysisId: ID,
  ): Verification {
    const existing = bundle.verifications.find(
      (v) => v.execution_id === executionId && v.version_id === bundle.notebook.current_version_id,
    );
    const execution = bundle.executions.find((e) => e.execution_id === executionId);
    const analysis = bundle.analyses.find((a) => a.analysis_id === analysisId);

    if (!execution || !analysis) {
      throw new NotebookGuardApiError(
        404,
        'NOT_FOUND',
        'Matching execution or analysis not found for verification.',
      );
    }

    const issues = bundle.issuesByAnalysis[analysisId] ?? [];
    const checks: Check[] = [];

    const cleanPassed = execution.status === 'passed';
    checks.push({
      check_id: makeId('chk'),
      issue_id: null,
      name: 'Clean full-notebook execution',
      status:
        execution.status === 'passed'
          ? 'passed'
          : execution.status === 'blocked' || execution.status === 'error'
            ? 'not_tested'
            : 'failed',
      evidence: [
        `Completed ${execution.completed_code_cells}/${execution.total_code_cells} code cells in ${execution.environment?.python_version ?? 'sandbox'}`,
        ...(execution.error ? [execution.error] : ['All code cells returned exit code 0']),
      ],
    });

    for (const iss of issues) {
      const cellRes = execution.cells.find((c) => c.cell_id === iss.cell_id);
      let checkStatus: Check['status'] = 'not_tested';
      if (execution.status === 'blocked' || execution.status === 'error') {
        checkStatus = 'not_tested';
      } else if (iss.category === 'missing_dependency') {
        checkStatus = cleanPassed ? 'passed' : 'failed';
      } else if (cellRes) {
        checkStatus = cellRes.status === 'passed' ? 'passed' : cellRes.status === 'failed' ? 'failed' : 'not_tested';
      } else if (cleanPassed) {
        checkStatus = 'passed';
      }

      checks.push({
        check_id: makeId('chk'),
        issue_id: iss.issue_id,
        name: `${iss.category.replace(/_/g, ' ')} check (${iss.cell_index !== null ? `Cell #${iss.cell_index + 1}` : 'Notebook'})`,
        status: checkStatus,
        evidence:
          checkStatus === 'passed'
            ? [`Target cell completed cleanly in isolated container (${execution.execution_id})`]
            : [execution.error ?? 'Cell did not complete cleanly'],
      });
    }

    const verification: Verification = existing ?? {
      version_id: execution.version_id,
      execution_id: execution.execution_id,
      baseline_execution_id: analysis.baseline_execution_id,
      execution_reproducibility:
        execution.status === 'passed'
          ? 'passed'
          : execution.status === 'blocked' || execution.status === 'error'
            ? 'not_tested'
            : 'failed',
      scientific_result_reproducibility: 'not_tested',
      checks,
    };

    if (!existing) {
      bundle.verifications.push(verification);
    }

    return clone(verification);
  }

  async getVerification(
    notebookId: ID,
    executionId: ID,
    analysisId: ID,
  ): Promise<Verification> {
    const bundle = this.getBundle(notebookId);
    return this.buildVerificationInternal(bundle, executionId, analysisId);
  }

  async getReport(notebookId: ID, executionId: ID, analysisId: ID): Promise<Report> {
    const bundle = this.getBundle(notebookId);
    const execution = bundle.executions.find((e) => e.execution_id === executionId);
    const analysis = bundle.analyses.find((a) => a.analysis_id === analysisId);
    if (!execution || !analysis) {
      throw new NotebookGuardApiError(
        404,
        'NOT_FOUND',
        'Execution or analysis not found for report.',
      );
    }

    const baseline = analysis.baseline_execution_id
      ? bundle.executions.find((e) => e.execution_id === analysis.baseline_execution_id) ?? null
      : null;

    const verification = this.buildVerificationInternal(bundle, executionId, analysisId);
    const rawIssues = clone(bundle.issuesByAnalysis[analysisId] ?? []);
    const repairs = clone(bundle.repairsByAnalysis[analysisId] ?? []);

    // Derive current issue status strictly from verification checks
    const issues: Issue[] = rawIssues.map((iss) => {
      const linkedCheck = verification.checks.find((c) => c.issue_id === iss.issue_id);
      if (linkedCheck?.status === 'passed') {
        return { ...iss, status: 'resolved' };
      }
      if (linkedCheck?.status === 'failed') {
        return { ...iss, status: 'unresolved' };
      }
      return iss;
    });

    const resolvedCount = issues.filter((i) => i.status === 'resolved').length;

    const summary =
      verification.execution_reproducibility === 'passed'
        ? `Version ${execution.version_id} completed all ${execution.total_code_cells} code cells in the isolated CPU sandbox with network disabled. ${resolvedCount} of ${issues.length} flagged issues were verified resolved. Scientific numerical reproducibility remains not_tested.`
        : `Execution reproducibility is ${verification.execution_reproducibility} (${execution.completed_code_cells}/${execution.total_code_cells} cells completed). Inspect remaining unresolved issues and environment limitations below.`;

    const report: Report = {
      notebook_id: notebookId,
      version_id: execution.version_id,
      analysis_id: analysisId,
      baseline: baseline ? clone(baseline) : null,
      execution: clone(execution),
      verification,
      issues,
      repairs,
      limitations: [
        'Execution reproducibility verifies clean top-to-bottom completion in the pinned CPU container; it does not prove scientific correctness.',
        'Scientific numerical reproducibility is marked not_tested unless repeated numerical tolerances are evaluated.',
        'Container runs with network disabled and non-privileged user limits.',
      ],
      summary,
      artifacts: ['notebook', 'report', 'package'],
    };

    return report;
  }

  async getHistory(notebookId: ID): Promise<NotebookHistory> {
    const bundle = this.getBundle(notebookId);
    return {
      versions: clone(bundle.versions),
      analyses: clone(bundle.analyses),
      executions: clone(bundle.executions),
    };
  }

  async downloadArtifact(
    notebookId: ID,
    params: DownloadArtifactParams,
  ): Promise<{ blob: Blob; filename: string }> {
    const bundle = this.getBundle(notebookId);

    if (params.artifact === 'notebook') {
      const cells = bundle.cellsByVersion[params.version_id];
      if (!cells) {
        throw new NotebookGuardApiError(404, 'NOT_FOUND', 'Version not found.');
      }
      const ipynb = {
        nbformat: 4,
        nbformat_minor: 5,
        metadata: {
          kernelspec: { display_name: 'Python 3', language: 'python', name: 'python3' },
        },
        cells: cells.map((c) => ({
          id: c.cell_id,
          cell_type: c.cell_type,
          metadata: {},
          source: c.source.split('\n').map((line, i, arr) =>
            i < arr.length - 1 ? `${line}\n` : line,
          ),
          ...(c.cell_type === 'code'
            ? { execution_count: c.execution_count, outputs: c.saved_outputs }
            : {}),
        })),
      };
      const blob = new Blob([JSON.stringify(ipynb, null, 2)], {
        type: 'application/x-ipynb+json',
      });
      const base = bundle.notebook.filename.replace(/\.ipynb$/i, '');
      return { blob, filename: `${base}_${params.version_id}.ipynb` };
    }

    const report = await this.getReport(notebookId, params.execution_id, params.analysis_id);
    if (params.artifact === 'report') {
      const html = `<!doctype html><html><head><meta charset="utf-8"><title>NotebookGuard Report - ${bundle.notebook.filename}</title></head><body style="font-family:system-ui;max-width:860px;margin:40px auto;padding:0 20px;line-height:1.5"><h1>NotebookGuard Reproducibility Report</h1><p><strong>Notebook:</strong> ${bundle.notebook.filename} (Version ${report.version_id})</p><p><strong>Execution Reproducibility:</strong> ${report.verification.execution_reproducibility}</p><p><strong>Scientific Result Reproducibility:</strong> ${report.verification.scientific_result_reproducibility}</p><h2>Summary</h2><p>${report.summary}</p><h2>Checks (${report.verification.checks.length})</h2><ul>${report.verification.checks.map((c) => `<li><strong>${c.name}</strong>: ${c.status}</li>`).join('')}</ul></body></html>`;
      return {
        blob: new Blob([html], { type: 'text/html' }),
        filename: `${bundle.notebook.filename.replace(/\.ipynb$/i, '')}_report.html`,
      };
    }

    // Mock package export (JSON bundle representing package metadata in mock mode)
    const pkgManifest = {
      mock_package_notice:
        'Simulated package manifest in frontend MOCK MODE. Real backend returns a ZIP archive containing notebook, report.html, logs, and requirements.',
      notebook: bundle.notebook.filename,
      report,
    };
    return {
      blob: new Blob([JSON.stringify(pkgManifest, null, 2)], { type: 'application/zip' }),
      filename: `${bundle.notebook.filename.replace(/\.ipynb$/i, '')}_package.zip`,
    };
  }
}

export const mockService = new MockNotebookGuardService();
