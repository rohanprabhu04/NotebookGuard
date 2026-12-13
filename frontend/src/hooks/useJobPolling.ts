import { useEffect, useRef, useState } from 'react';
import { notebookGuardApi } from '../api/serviceAdapter';
import { POLLING_CONFIG } from '../constants/config';
import { useWorkspace } from '../context/WorkspaceContext';
import type { ID, Job } from '../types/api';

interface UseJobPollingResult {
  job: Job | null;
  error: Error | null;
  isPolling: boolean;
}

/**
 * Polls GET /jobs/{jobId} every 1-2s with exponential backoff on transient errors.
 * Automatically stops when status reaches 'completed' or 'failed', or on unmount.
 */
export function useJobPolling(
  jobId: ID | null,
  onTerminal?: (job: Job) => void,
): UseJobPollingResult {
  const { pollingIntervalMs } = useWorkspace();
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [isPolling, setIsPolling] = useState(false);

  const onTerminalRef = useRef(onTerminal);
  onTerminalRef.current = onTerminal;

  useEffect(() => {
    if (!jobId) {
      setJob(null);
      setError(null);
      setIsPolling(false);
      return;
    }

    let cancelled = false;
    let timerId: number | null = null;
    let errorStreak = 0;
    const controller = new AbortController();

    setIsPolling(true);
    setError(null);

    const pollOnce = async () => {
      if (cancelled) return;
      try {
        const nextJob = await notebookGuardApi.getJob(jobId, controller.signal);
        if (cancelled) return;
        errorStreak = 0;
        setJob(nextJob);
        setError(null);

        if (nextJob.status === 'completed' || nextJob.status === 'failed') {
          setIsPolling(false);
          onTerminalRef.current?.(nextJob);
          return;
        }

        timerId = window.setTimeout(pollOnce, pollingIntervalMs);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof DOMException && err.name === 'AbortError') return;
        errorStreak += 1;
        setError(err instanceof Error ? err : new Error('Failed to poll job status.'));
        const delay = Math.min(
          POLLING_CONFIG.MAX_BACKOFF_MS,
          pollingIntervalMs * Math.pow(2, errorStreak),
        );
        timerId = window.setTimeout(pollOnce, delay);
      }
    };

    void pollOnce();

    return () => {
      cancelled = true;
      controller.abort();
      if (timerId !== null) window.clearTimeout(timerId);
      setIsPolling(false);
    };
  }, [jobId, pollingIntervalMs]);

  return { job, error, isPolling };
}
