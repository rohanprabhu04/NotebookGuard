/**
 * Shared HTTP API client for NotebookGuard (Owner: Member 1).
 * Handles JSON envelopes { success, data, error }, FormData uploads,
 * AbortSignal cancellation, and binary downloads.
 */

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:5000/api/v1';
