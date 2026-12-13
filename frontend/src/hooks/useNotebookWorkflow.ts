import { useQuery } from '@tanstack/react-query';
import { notebookGuardApi } from '../api/serviceAdapter';
import { useWorkspace } from '../context/WorkspaceContext';
import type { ID } from '../types/api';

export function useNotebooksList() {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['notebooks', mockMode],
    queryFn: ({ signal }) => notebookGuardApi.listNotebooks(signal),
  });
}

export function useNotebook(notebookId: ID | null) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['notebook', mockMode, notebookId],
    queryFn: ({ signal }) => notebookGuardApi.getNotebook(notebookId!, signal),
    enabled: Boolean(notebookId),
  });
}

export function useNotebookCells(notebookId: ID | null, versionId: ID | null) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['cells', mockMode, notebookId, versionId],
    queryFn: ({ signal }) => notebookGuardApi.getCells(notebookId!, versionId!, signal),
    enabled: Boolean(notebookId && versionId),
  });
}

export function useNotebookHistory(notebookId: ID | null) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['history', mockMode, notebookId],
    queryFn: ({ signal }) => notebookGuardApi.getHistory(notebookId!, signal),
    enabled: Boolean(notebookId),
  });
}

export function useAnalysis(notebookId: ID | null, analysisId: ID | null) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['analysis', mockMode, notebookId, analysisId],
    queryFn: ({ signal }) =>
      notebookGuardApi.getAnalysis(notebookId!, analysisId!, signal),
    enabled: Boolean(notebookId && analysisId),
  });
}

export function useIssues(notebookId: ID | null, analysisId: ID | null) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['issues', mockMode, notebookId, analysisId],
    queryFn: ({ signal }) =>
      notebookGuardApi.getIssues(notebookId!, analysisId!, signal),
    enabled: Boolean(notebookId && analysisId),
  });
}

export function useRepairs(notebookId: ID | null, analysisId: ID | null) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['repairs', mockMode, notebookId, analysisId],
    queryFn: ({ signal }) =>
      notebookGuardApi.getRepairs(notebookId!, analysisId!, signal),
    enabled: Boolean(notebookId && analysisId),
  });
}

export function useExecution(executionId: ID | null) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['execution', mockMode, executionId],
    queryFn: ({ signal }) => notebookGuardApi.getExecution(executionId!, signal),
    enabled: Boolean(executionId),
  });
}

export function useVerification(
  notebookId: ID | null,
  executionId: ID | null,
  analysisId: ID | null,
) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['verification', mockMode, notebookId, executionId, analysisId],
    queryFn: ({ signal }) =>
      notebookGuardApi.getVerification(notebookId!, executionId!, analysisId!, signal),
    enabled: Boolean(notebookId && executionId && analysisId),
  });
}

export function useReport(
  notebookId: ID | null,
  executionId: ID | null,
  analysisId: ID | null,
) {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['report', mockMode, notebookId, executionId, analysisId],
    queryFn: ({ signal }) =>
      notebookGuardApi.getReport(notebookId!, executionId!, analysisId!, signal),
    enabled: Boolean(notebookId && executionId && analysisId),
  });
}
