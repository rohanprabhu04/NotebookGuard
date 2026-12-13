import { useQuery } from '@tanstack/react-query';
import { notebookGuardApi } from '../api/serviceAdapter';
import { useWorkspace } from '../context/WorkspaceContext';

export function useHealth() {
  const { mockMode } = useWorkspace();
  return useQuery({
    queryKey: ['health', mockMode],
    queryFn: ({ signal }) => notebookGuardApi.getHealth(signal),
    retry: 1,
    refetchInterval: 30000,
    staleTime: 10000,
  });
}
