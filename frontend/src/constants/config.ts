export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:5000/api/v1';

export const ENV_USE_MOCKS =
  String(import.meta.env.VITE_USE_MOCKS ?? 'false').toLowerCase() === 'true';

/** Normative limits from backend/app/config.py and BACKEND.md */
export const UPLOAD_LIMITS = {
  MAX_UPLOAD_MB: 50,
  MAX_NOTEBOOK_MB: 5,
  MAX_CELLS: 200,
  MAX_AI_REPAIR_ROUNDS: 2,
  ALLOWED_NOTEBOOK_EXT: '.ipynb',
  ALLOWED_SUPPORTING_EXTS: ['.csv', '.tsv', '.json', '.txt', '.parquet', '.npy'] as const,
  SPECIAL_ROOT_FILE: 'requirements.txt',
} as const;

export const POLLING_CONFIG = {
  DEFAULT_INTERVAL_MS: 1500,
  MAX_BACKOFF_MS: 8000,
  REQUEST_TIMEOUT_MS: 30000,
} as const;
