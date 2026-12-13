/**
 * Mock fixtures matching BACKEND.md DTOs for parallel frontend development (Owner: Member 1).
 * Mock mode must be clearly labeled in UI and disabled for integrated demos.
 */

import type { Notebook, Issue, Repair, Execution, Verification, Job } from '../types/api';

export const mockNotebook: Notebook = {
  notebook_id: 'n1',
  filename: 'experiment.ipynb',
  original_version_id: 'v1',
  current_version_id: 'v1',
  total_cells: 3,
  code_cells: 2,
  markdown_cells: 1,
  created_at: '2026-12-13T00:00:00Z',
  files: [],
};

export const mockJobQueued: Job = {
  job_id: 'j1',
  status: 'queued',
  stage: 'queued',
  result: null,
  error: null,
};

export type { Issue, Repair, Execution, Verification };
