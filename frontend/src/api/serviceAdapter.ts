import { ENV_USE_MOCKS } from '../constants/config';
import { mockService } from '../mocks/mockService';
import type {
  Analysis,
  Cell,
  Execution,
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
import { apiDownloadBlob, apiRequest } from './client';
import type {
  AnalyzeRequest,
  ApplyRepairsRequest,
  DownloadArtifactParams,
  ExecuteRequest,
  ReanalyzeRequest,
  ReviewRepairRequest,
} from './requests';

const MOCK_MODE_STORAGE_KEY = 'notebookguard.useMocks';

export function getUseMocksPreference(): boolean {
  if (typeof window === 'undefined') return ENV_USE_MOCKS;
  const saved = window.localStorage.getItem(MOCK_MODE_STORAGE_KEY);
  if (saved === 'true') return true;
  if (saved === 'false') return false;
  return ENV_USE_MOCKS;
}

export function setUseMocksPreference(enabled: boolean): void {
  if (typeof window === 'undefined') return;
  window.localStorage.setItem(MOCK_MODE_STORAGE_KEY, String(enabled));
}

export const notebookGuardApi = {
  async getHealth(signal?: AbortSignal): Promise<HealthResponse> {
    if (getUseMocksPreference()) return mockService.getHealth();
    return apiRequest<HealthResponse>('/health', { signal });
  },

  async listNotebooks(signal?: AbortSignal): Promise<{ notebooks: Notebook[] }> {
    if (getUseMocksPreference()) return mockService.listNotebooks();
    return apiRequest<{ notebooks: Notebook[] }>('/notebooks', { signal });
  },

  async getNotebook(notebookId: ID, signal?: AbortSignal): Promise<Notebook> {
    if (getUseMocksPreference()) return mockService.getNotebook(notebookId);
    return apiRequest<Notebook>(`/notebooks/${encodeURIComponent(notebookId)}`, { signal });
  },

  async uploadNotebook(
    notebookFile: File,
    supportingFiles: File[],
    signal?: AbortSignal,
  ): Promise<Notebook> {
    if (getUseMocksPreference()) {
      return mockService.uploadNotebook(notebookFile, supportingFiles);
    }
    const formData = new FormData();
    formData.append('notebook', notebookFile);
    for (const file of supportingFiles) {
      formData.append('files', file);
    }
    return apiRequest<Notebook>('/notebooks', {
      method: 'POST',
      formData,
      signal,
    });
  },

  async getCells(notebookId: ID, versionId: ID, signal?: AbortSignal): Promise<{ cells: Cell[] }> {
    if (getUseMocksPreference()) return mockService.getCells(notebookId, versionId);
    return apiRequest<{ cells: Cell[] }>(
      `/notebooks/${encodeURIComponent(notebookId)}/cells?version_id=${encodeURIComponent(versionId)}`,
      { signal },
    );
  },

  async analyzeNotebook(
    notebookId: ID,
    payload: AnalyzeRequest,
    signal?: AbortSignal,
  ): Promise<Job> {
    if (getUseMocksPreference()) return mockService.analyzeNotebook(notebookId, payload);
    return apiRequest<Job>(`/notebooks/${encodeURIComponent(notebookId)}/analyze`, {
      method: 'POST',
      body: payload,
      signal,
    });
  },

  async getJob(jobId: ID, signal?: AbortSignal): Promise<Job> {
    if (getUseMocksPreference()) return mockService.getJob(jobId);
    return apiRequest<Job>(`/jobs/${encodeURIComponent(jobId)}`, { signal });
  },

  async getAnalysis(
    notebookId: ID,
    analysisId: ID,
    signal?: AbortSignal,
  ): Promise<Analysis> {
    if (getUseMocksPreference()) return mockService.getAnalysis(notebookId, analysisId);
    return apiRequest<Analysis>(
      `/notebooks/${encodeURIComponent(notebookId)}/analysis?analysis_id=${encodeURIComponent(analysisId)}`,
      { signal },
    );
  },

  async getIssues(
    notebookId: ID,
    analysisId: ID,
    signal?: AbortSignal,
  ): Promise<{ issues: Issue[] }> {
    if (getUseMocksPreference()) return mockService.getIssues(notebookId, analysisId);
    return apiRequest<{ issues: Issue[] }>(
      `/notebooks/${encodeURIComponent(notebookId)}/issues?analysis_id=${encodeURIComponent(analysisId)}`,
      { signal },
    );
  },

  async getRepairs(
    notebookId: ID,
    analysisId: ID,
    signal?: AbortSignal,
  ): Promise<{ repairs: Repair[] }> {
    if (getUseMocksPreference()) return mockService.getRepairs(notebookId, analysisId);
    return apiRequest<{ repairs: Repair[] }>(
      `/notebooks/${encodeURIComponent(notebookId)}/repairs?analysis_id=${encodeURIComponent(analysisId)}`,
      { signal },
    );
  },

  async reviewRepair(
    repairId: ID,
    payload: ReviewRepairRequest,
    signal?: AbortSignal,
  ): Promise<Repair> {
    if (getUseMocksPreference()) return mockService.reviewRepair(repairId, payload);
    return apiRequest<Repair>(`/repairs/${encodeURIComponent(repairId)}`, {
      method: 'PATCH',
      body: payload,
      signal,
    });
  },

  async applyRepairs(
    notebookId: ID,
    payload: ApplyRepairsRequest,
    signal?: AbortSignal,
  ): Promise<Version> {
    if (getUseMocksPreference()) return mockService.applyRepairs(notebookId, payload);
    return apiRequest<Version>(
      `/notebooks/${encodeURIComponent(notebookId)}/apply-repairs`,
      {
        method: 'POST',
        body: payload,
        signal,
      },
    );
  },

  async executeVersion(
    notebookId: ID,
    payload: ExecuteRequest,
    signal?: AbortSignal,
  ): Promise<Job> {
    if (getUseMocksPreference()) return mockService.executeVersion(notebookId, payload);
    return apiRequest<Job>(`/notebooks/${encodeURIComponent(notebookId)}/execute`, {
      method: 'POST',
      body: payload,
      signal,
    });
  },

  async getExecution(executionId: ID, signal?: AbortSignal): Promise<Execution> {
    if (getUseMocksPreference()) return mockService.getExecution(executionId);
    return apiRequest<Execution>(`/executions/${encodeURIComponent(executionId)}`, {
      signal,
    });
  },

  async reanalyzeNotebook(
    notebookId: ID,
    payload: ReanalyzeRequest,
    signal?: AbortSignal,
  ): Promise<Job> {
    if (getUseMocksPreference()) return mockService.reanalyzeNotebook(notebookId, payload);
    return apiRequest<Job>(`/notebooks/${encodeURIComponent(notebookId)}/reanalyze`, {
      method: 'POST',
      body: payload,
      signal,
    });
  },

  async getVerification(
    notebookId: ID,
    executionId: ID,
    analysisId: ID,
    signal?: AbortSignal,
  ): Promise<Verification> {
    if (getUseMocksPreference()) {
      return mockService.getVerification(notebookId, executionId, analysisId);
    }
    const qs = new URLSearchParams({
      execution_id: executionId,
      analysis_id: analysisId,
    });
    return apiRequest<Verification>(
      `/notebooks/${encodeURIComponent(notebookId)}/verification?${qs.toString()}`,
      { signal },
    );
  },

  async getReport(
    notebookId: ID,
    executionId: ID,
    analysisId: ID,
    signal?: AbortSignal,
  ): Promise<Report> {
    if (getUseMocksPreference()) {
      return mockService.getReport(notebookId, executionId, analysisId);
    }
    const qs = new URLSearchParams({
      execution_id: executionId,
      analysis_id: analysisId,
    });
    return apiRequest<Report>(
      `/notebooks/${encodeURIComponent(notebookId)}/report?${qs.toString()}`,
      { signal },
    );
  },

  async getHistory(notebookId: ID, signal?: AbortSignal): Promise<NotebookHistory> {
    if (getUseMocksPreference()) return mockService.getHistory(notebookId);
    return apiRequest<NotebookHistory>(
      `/notebooks/${encodeURIComponent(notebookId)}/history`,
      { signal },
    );
  },

  async downloadArtifact(
    notebookId: ID,
    params: DownloadArtifactParams,
    signal?: AbortSignal,
  ): Promise<{ blob: Blob; filename: string }> {
    if (getUseMocksPreference()) {
      return mockService.downloadArtifact(notebookId, params);
    }
    const qs = new URLSearchParams({ artifact: params.artifact });
    let fallback = 'download';
    if (params.artifact === 'notebook') {
      qs.set('version_id', params.version_id);
      fallback = `notebook_${params.version_id}.ipynb`;
    } else {
      qs.set('execution_id', params.execution_id);
      qs.set('analysis_id', params.analysis_id);
      fallback = params.artifact === 'report' ? 'report.html' : 'package.zip';
    }
    return apiDownloadBlob(
      `/notebooks/${encodeURIComponent(notebookId)}/download?${qs.toString()}`,
      fallback,
      signal,
    );
  },
};
