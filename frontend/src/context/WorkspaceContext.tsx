import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  getUseMocksPreference,
  setUseMocksPreference,
} from '../api/serviceAdapter';
import { POLLING_CONFIG } from '../constants/config';
import type { ID } from '../types/api';

interface SelectionState {
  notebookId: ID | null;
  versionId: ID | null;
  analysisId: ID | null;
  executionId: ID | null;
  activeJobId: ID | null;
}

interface WorkspaceContextValue extends SelectionState {
  mockMode: boolean;
  setMockMode: (enabled: boolean) => void;
  pollingIntervalMs: number;
  setPollingIntervalMs: (ms: number) => void;
  searchQuery: string;
  setSearchQuery: (q: string) => void;
  selectNotebook: (notebookId: ID | null, defaultVersionId?: ID | null) => void;
  setVersionId: (versionId: ID | null) => void;
  setAnalysisId: (analysisId: ID | null) => void;
  setExecutionId: (executionId: ID | null) => void;
  setActiveJobId: (jobId: ID | null) => void;
  resetSelection: () => void;
}

const SELECTION_STORAGE_KEY = 'notebookguard.selection';
const POLLING_STORAGE_KEY = 'notebookguard.pollingMs';

function loadInitialSelection(): SelectionState {
  if (typeof window === 'undefined') {
    return {
      notebookId: null,
      versionId: null,
      analysisId: null,
      executionId: null,
      activeJobId: null,
    };
  }
  try {
    const raw = window.localStorage.getItem(SELECTION_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<SelectionState>;
      return {
        notebookId: parsed.notebookId ?? null,
        versionId: parsed.versionId ?? null,
        analysisId: parsed.analysisId ?? null,
        executionId: parsed.executionId ?? null,
        activeJobId: null,
      };
    }
  } catch {
    // ignore corrupted local storage
  }
  return {
    notebookId: null,
    versionId: null,
    analysisId: null,
    executionId: null,
    activeJobId: null,
  };
}

const WorkspaceContext = createContext<WorkspaceContextValue | undefined>(undefined);

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [selection, setSelection] = useState<SelectionState>(loadInitialSelection);
  const [mockMode, setMockModeState] = useState<boolean>(getUseMocksPreference);
  const [searchQuery, setSearchQuery] = useState('');
  const [pollingIntervalMs, setPollingIntervalMsState] = useState<number>(() => {
    if (typeof window === 'undefined') return POLLING_CONFIG.DEFAULT_INTERVAL_MS;
    const saved = Number(window.localStorage.getItem(POLLING_STORAGE_KEY));
    return Number.isFinite(saved) && saved >= 1000 && saved <= 5000
      ? saved
      : POLLING_CONFIG.DEFAULT_INTERVAL_MS;
  });

  useEffect(() => {
    try {
      window.localStorage.setItem(
        SELECTION_STORAGE_KEY,
        JSON.stringify({
          notebookId: selection.notebookId,
          versionId: selection.versionId,
          analysisId: selection.analysisId,
          executionId: selection.executionId,
        }),
      );
    } catch {
      // ignore storage errors
    }
  }, [selection]);

  const setMockMode = useCallback(
    (enabled: boolean) => {
      setUseMocksPreference(enabled);
      setMockModeState(enabled);
      setSelection({
        notebookId: null,
        versionId: null,
        analysisId: null,
        executionId: null,
        activeJobId: null,
      });
      queryClient.clear();
    },
    [queryClient],
  );

  const setPollingIntervalMs = useCallback((ms: number) => {
    const clamped = Math.min(5000, Math.max(1000, ms));
    setPollingIntervalMsState(clamped);
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(POLLING_STORAGE_KEY, String(clamped));
    }
  }, []);

  const selectNotebook = useCallback(
    (notebookId: ID | null, defaultVersionId: ID | null = null) => {
      setSelection((prev) => {
        if (prev.notebookId === notebookId) {
          return {
            ...prev,
            versionId: defaultVersionId ?? prev.versionId,
          };
        }
        return {
          notebookId,
          versionId: defaultVersionId,
          analysisId: null,
          executionId: null,
          activeJobId: null,
        };
      });
    },
    [],
  );

  const setVersionId = useCallback((versionId: ID | null) => {
    setSelection((prev) => ({ ...prev, versionId }));
  }, []);

  const setAnalysisId = useCallback((analysisId: ID | null) => {
    setSelection((prev) => ({ ...prev, analysisId }));
  }, []);

  const setExecutionId = useCallback((executionId: ID | null) => {
    setSelection((prev) => ({ ...prev, executionId }));
  }, []);

  const setActiveJobId = useCallback((activeJobId: ID | null) => {
    setSelection((prev) => ({ ...prev, activeJobId }));
  }, []);

  const resetSelection = useCallback(() => {
    setSelection({
      notebookId: null,
      versionId: null,
      analysisId: null,
      executionId: null,
      activeJobId: null,
    });
  }, []);

  return (
    <WorkspaceContext.Provider
      value={{
        ...selection,
        mockMode,
        setMockMode,
        pollingIntervalMs,
        setPollingIntervalMs,
        searchQuery,
        setSearchQuery,
        selectNotebook,
        setVersionId,
        setAnalysisId,
        setExecutionId,
        setActiveJobId,
        resetSelection,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error('useWorkspace must be used inside WorkspaceProvider');
  }
  return ctx;
}
