import type { ID, Operation, RepairDecision } from '../types/api';

export interface AnalyzeRequest {
  version_id: ID;
  run_baseline: boolean;
  allow_ai: boolean;
}

export interface ReviewRepairRequest {
  decision: Exclude<RepairDecision, 'pending'>;
  operations?: Operation[];
}

export interface ApplyRepairsRequest {
  version_id: ID;
  repair_ids: ID[];
}

export interface ExecuteRequest {
  version_id: ID;
}

export interface ReanalyzeRequest {
  analysis_id: ID;
  execution_id: ID;
  allow_ai: true;
}

export type DownloadArtifactParams =
  | { artifact: 'notebook'; version_id: ID }
  | { artifact: 'report' | 'package'; execution_id: ID; analysis_id: ID };
