import type {
  AIStatus,
  CellExecutionStatus,
  CheckStatus,
  ExecutionStatus,
  IssueCategory,
  IssueSource,
  IssueStatus,
  RepairDecision,
  Severity,
} from '../types/api';

export const CATEGORY_LABELS: Record<IssueCategory, string> = {
  undefined_variable: 'Undefined Variable',
  execution_order: 'Execution Order',
  execution_count: 'Execution Count',
  hardcoded_path: 'Hardcoded Path',
  missing_dependency: 'Missing Dependency',
  missing_resource: 'Missing Resource',
  randomness: 'Unseeded Randomness',
  external_resource: 'External Resource',
  unsupported_syntax: 'Unsupported Syntax',
  other: 'Other',
};

export const SEVERITY_LABELS: Record<Severity, string> = {
  high: 'High',
  medium: 'Medium',
  low: 'Low',
};

export const ISSUE_STATUS_LABELS: Record<IssueStatus, string> = {
  potential: 'Potential Risk',
  confirmed_failure: 'Confirmed Failure',
  resolved: 'Verified Resolved',
  unresolved: 'Unresolved',
  not_tested: 'Not Tested',
};

export const ISSUE_SOURCE_LABELS: Record<IssueSource, string> = {
  static: 'Deterministic Static',
  ai: 'Agnes AI',
  runtime: 'Sandbox Runtime',
};

export const REPAIR_DECISION_LABELS: Record<RepairDecision, string> = {
  pending: 'Pending Review',
  accepted: 'Accepted',
  rejected: 'Rejected',
  edited: 'Edited',
};

export const EXECUTION_STATUS_LABELS: Record<ExecutionStatus, string> = {
  queued: 'Queued',
  running: 'Running',
  passed: 'Passed',
  failed: 'Failed',
  timeout: 'Timed Out',
  blocked: 'Blocked',
  error: 'Infrastructure Error',
};

export const CELL_EXEC_STATUS_LABELS: Record<CellExecutionStatus, string> = {
  passed: 'Passed',
  failed: 'Failed',
  not_run: 'Not Run',
};

export const CHECK_STATUS_LABELS: Record<CheckStatus, string> = {
  passed: 'Passed',
  failed: 'Failed',
  not_tested: 'Not Tested',
};

export const AI_STATUS_LABELS: Record<AIStatus, string> = {
  completed: 'Agnes AI Completed',
  unavailable: 'Agnes AI Unavailable',
  skipped: 'Agnes AI Skipped (Consent Off)',
  invalid_response: 'Agnes AI Invalid Response',
};

export const JOB_STAGE_LABELS: Record<string, string> = {
  queued: 'Queued for worker',
  parsing: 'Parsing notebook structure',
  static_analysis: 'Running deterministic static & dependency checks',
  baseline_execution: 'Executing original notebook in clean sandbox',
  ai_analysis: 'Generating contextual explanations & candidate fixes (Agnes AI)',
  executing: 'Executing selected version in clean sandbox',
  verifying: 'Running independent verification checks',
  completed: 'Completed',
  failed: 'Failed',
};

export const PIPELINE_STAGES_ANALYSIS = [
  'queued',
  'parsing',
  'static_analysis',
  'baseline_execution',
  'ai_analysis',
  'completed',
] as const;

export const PIPELINE_STAGES_EXECUTION = [
  'queued',
  'executing',
  'verifying',
  'completed',
] as const;
