/**
 * Shared HTTP API client for NotebookGuard (Owner: Member 1).
 * Handles JSON envelopes { success, data, error }, FormData uploads,
 * AbortSignal cancellation, timeouts, and binary downloads.
 */

import { API_BASE_URL as CONFIG_API_BASE_URL, POLLING_CONFIG } from '../constants/config';
import type { ApiResponse } from '../types/api';

export const API_BASE_URL = CONFIG_API_BASE_URL;

export class NotebookGuardApiError extends Error {
  public readonly status: number;
  public readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'NotebookGuardApiError';
    this.status = status;
    this.code = code;
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  body?: unknown;
  formData?: FormData;
  signal?: AbortSignal;
  timeoutMs?: number;
}

function combineSignals(
  externalSignal: AbortSignal | undefined,
  timeoutMs: number,
): { signal: AbortSignal; cleanup: () => void } {
  const controller = new AbortController();
  const timer = window.setTimeout(() => {
    controller.abort(new DOMException('Request timed out', 'TimeoutError'));
  }, timeoutMs);

  const onExternalAbort = () => {
    controller.abort(externalSignal?.reason);
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }

  return {
    signal: controller.signal,
    cleanup: () => {
      window.clearTimeout(timer);
      externalSignal?.removeEventListener('abort', onExternalAbort);
    },
  };
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = 'GET',
    body,
    formData,
    signal: externalSignal,
    timeoutMs = POLLING_CONFIG.REQUEST_TIMEOUT_MS,
  } = options;

  const { signal, cleanup } = combineSignals(externalSignal, timeoutMs);
  const headers: Record<string, string> = {};
  let payload: BodyInit | undefined;

  if (formData) {
    // Let browser set multipart boundary automatically
    payload = formData;
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: payload,
      signal,
    });

    const contentType = response.headers.get('content-type') ?? '';
    if (!contentType.includes('application/json')) {
      if (!response.ok) {
        throw new NotebookGuardApiError(
          response.status,
          'HTTP_ERROR',
          `Request failed with status ${response.status}.`,
        );
      }
      throw new NotebookGuardApiError(
        response.status,
        'INVALID_RESPONSE',
        'Expected JSON envelope from backend API.',
      );
    }

    const envelope = (await response.json()) as ApiResponse<T>;
    if (!response.ok || !envelope.success || envelope.data === null) {
      const errCode = envelope.error?.code ?? `HTTP_${response.status}`;
      const errMsg =
        envelope.error?.message ?? `Request failed with status ${response.status}.`;
      throw new NotebookGuardApiError(response.status, errCode, errMsg);
    }

    return envelope.data;
  } catch (err) {
    if (err instanceof NotebookGuardApiError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err;
    }
    if (err instanceof DOMException && err.name === 'TimeoutError') {
      throw new NotebookGuardApiError(
        408,
        'REQUEST_TIMEOUT',
        'Backend request timed out. Check if the Flask server is responsive.',
      );
    }
    throw new NotebookGuardApiError(
      0,
      'NETWORK_ERROR',
      err instanceof Error
        ? `Unable to reach backend (${err.message}).`
        : 'Unable to reach backend server.',
    );
  } finally {
    cleanup();
  }
}

export async function apiDownloadBlob(
  path: string,
  fallbackFilename: string,
  externalSignal?: AbortSignal,
): Promise<{ blob: Blob; filename: string }> {
  const { signal, cleanup } = combineSignals(
    externalSignal,
    POLLING_CONFIG.REQUEST_TIMEOUT_MS,
  );

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'GET',
      signal,
    });

    const contentType = response.headers.get('content-type') ?? '';
    if (!response.ok || contentType.includes('application/json')) {
      if (contentType.includes('application/json')) {
        const envelope = (await response.json()) as ApiResponse<unknown>;
        if (!envelope.success && envelope.error) {
          throw new NotebookGuardApiError(
            response.status,
            envelope.error.code,
            envelope.error.message,
          );
        }
      }
      throw new NotebookGuardApiError(
        response.status,
        'DOWNLOAD_FAILED',
        `Failed to download artifact (HTTP ${response.status}).`,
      );
    }

    const disposition = response.headers.get('content-disposition') ?? '';
    const match = /filename\*?=(?:UTF-8'')?["']?([^"';\n]+)["']?/i.exec(disposition);
    const filename = match?.[1] ? decodeURIComponent(match[1]) : fallbackFilename;
    const blob = await response.blob();
    return { blob, filename };
  } catch (err) {
    if (err instanceof NotebookGuardApiError) throw err;
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    throw new NotebookGuardApiError(
      0,
      'NETWORK_ERROR',
      'Unable to download artifact from backend.',
    );
  } finally {
    cleanup();
  }
}
