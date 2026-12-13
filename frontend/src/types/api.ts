/**
 * Canonical API DTOs and envelope types matching BACKEND.md (sections 3 & 4).
 *
 * Member 1 owns frontend consumption; any breaking change must be coordinated
 * with BACKEND.md and backend/app/schemas/dtos.py.
 */

export type ID = string;

export type CellType = 'code' | 'markdown' | 'raw';

export type Cell = {
  cell_id: ID;
  cell_index: number;
  cell_type: CellType;
  source: string;
  execution_count: number | null;
  saved_outputs: unknown[];
};

export type FileInfo = {
  file_id: ID;
  relative_path: string;
  size_bytes: number;
  sha256: string;
};

export type Version = {
  version_id: ID;
  notebook_id: ID;
  parent_version_id: ID | null;
  sha256: string;
  created_at: string;
};

export type Notebook = {
  notebook_id: ID;
  filename: string;
  original_version_id: ID;
  current_version_id: ID;
  total_cells: number;
  code_cells: number;
  markdown_cells: number;
  created_at: string;
  files: FileInfo[];
};

export type IssueCategory =
  | 'undefined_variable'
  | 'execution_order'
  | 'execution_count'
  | 'hardcoded_path'
  | 'missing_dependency'
  | 'missing_resource'
  | 'randomness'
  | 'external_resource'
  | 'unsupported_syntax'
  | 'other';

export type Severity = 'low' | 'medium' | 'high';

export type IssueStatus =
  | 'potential'
  | 'confirmed_failure'
  | 'resolved'
  | 'unresolved'
  | 'not_tested';

export type IssueSource = 'static' | 'ai' | 'runtime';

export type Issue = {
  issue_id: ID;
  analysis_id: ID;
  version_id: ID;
  category: IssueCategory;
  cell_id: ID | null;
  cell_index: number | null;
  severity: Severity;
  status: IssueStatus;
  source: IssueSource;
  message: string;
  evidence: string[];
  explanation: string | null;
  repair_ids: ID[];
};

export type ReplaceCellOperation = {
  op: 'replace_cell';
  cell_id: ID;
  expected_source_sha256: string;
  replacement_source: string;
};

export type MoveCellOperation = {
  op: 'move_cell';
  cell_id: ID;
  before_cell_id: ID;
  expected_source_sha256: string;
};

export type Operation = ReplaceCellOperation | MoveCellOperation;

export type RepairDecision = 'pending' | 'accepted' | 'rejected' | 'edited';

export type Repair = {
  repair_id: ID;
  issue_id: ID;
  version_id: ID;
  operations: Operation[];
  explanation: string;
  assumptions: string[];
  decision: RepairDecision;
  applied_version_id: ID | null;
};

export type Environment = {
  image_id: string;
  python_version: string;
  platform: string;
  packages: Record<string, string>;
  network_enabled: boolean;
  resource_hashes: Record<string, string>;
};

export type CellExecutionStatus = 'passed' | 'failed' | 'not_run';

export type CellResult = {
  cell_id: ID;
  status: CellExecutionStatus;
  duration_ms: number | null;
  error: string | null;
  output_excerpt: string | null;
};

export type ExecutionStatus =
  | 'queued'
  | 'running'
  | 'passed'
  | 'failed'
  | 'timeout'
  | 'blocked'
  | 'error';

export type Execution = {
  execution_id: ID;
  version_id: ID;
  status: ExecutionStatus;
  duration_ms: number | null;
  total_code_cells: number;
  completed_code_cells: number;
  failed_cell_id: ID | null;
  error: string | null;
  cells: CellResult[];
  environment: Environment | null;
};

export type CheckStatus = 'passed' | 'failed' | 'not_tested';

export type Check = {
  check_id: ID;
  issue_id: ID | null;
  name: string;
  status: CheckStatus;
  evidence: string[];
};

export type Verification = {
  version_id: ID;
  execution_id: ID;
  baseline_execution_id: ID | null;
  execution_reproducibility: CheckStatus;
  scientific_result_reproducibility: CheckStatus;
  checks: Check[];
};

export type AIStatus = 'completed' | 'unavailable' | 'skipped' | 'invalid_response';

export type Analysis = {
  analysis_id: ID;
  version_id: ID;
  baseline_execution_id: ID | null;
  ai_status: AIStatus;
  warnings: string[];
};

export type JobStatus = 'queued' | 'running' | 'completed' | 'failed';

export type Job = {
  job_id: ID;
  status: JobStatus;
  stage: string;
  result: { analysis_id?: ID; execution_id?: ID } | null;
  error: { code: string; message: string } | null;
};

export type Report = {
  notebook_id: ID;
  version_id: ID;
  analysis_id: ID;
  baseline: Execution | null;
  execution: Execution;
  verification: Verification;
  issues: Issue[];
  repairs: Repair[];
  limitations: string[];
  summary: string;
  artifacts: string[];
};

export type ApiError = {
  code: string;
  message: string;
};

export type ApiResponse<T> =
  | { success: true; data: T; error: null }
  | { success: false; data: null; error: ApiError };

export type HealthResponse = {
  status: 'ok';
  sandbox_available: boolean;
  ai_configured: boolean;
};

export type NotebookHistory = {
  versions: Version[];
  analyses: Analysis[];
  executions: Execution[];
};
