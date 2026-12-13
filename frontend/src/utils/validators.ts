import { UPLOAD_LIMITS } from '../constants/config';
import { formatBytes } from './formatters';

export interface FileValidationError {
  filename: string;
  message: string;
}

export function getStagedRelativePath(filename: string): string {
  const sanitized = filename.split(/[/\\]/).pop()?.trim() ?? filename;
  if (sanitized.toLowerCase() === UPLOAD_LIMITS.SPECIAL_ROOT_FILE) {
    return UPLOAD_LIMITS.SPECIAL_ROOT_FILE;
  }
  return `data/${sanitized}`;
}

export function validateNotebookFile(file: File): string | null {
  const nameLower = file.name.toLowerCase();
  if (!nameLower.endsWith(UPLOAD_LIMITS.ALLOWED_NOTEBOOK_EXT)) {
    return `Only ${UPLOAD_LIMITS.ALLOWED_NOTEBOOK_EXT} Jupyter notebooks are supported.`;
  }
  const maxBytes = UPLOAD_LIMITS.MAX_NOTEBOOK_MB * 1024 * 1024;
  if (file.size > maxBytes) {
    return `Notebook exceeds the ${UPLOAD_LIMITS.MAX_NOTEBOOK_MB} MB limit (${formatBytes(file.size)}).`;
  }
  if (file.size === 0) {
    return 'Notebook file cannot be empty.';
  }
  return null;
}

export function isSupportedSupportingFile(filename: string): boolean {
  const base = (filename.split(/[/\\]/).pop() ?? '').toLowerCase();
  if (base === UPLOAD_LIMITS.SPECIAL_ROOT_FILE) return true;
  return UPLOAD_LIMITS.ALLOWED_SUPPORTING_EXTS.some((ext) => base.endsWith(ext));
}

export function validateUploadBatch(
  notebookFile: File | null,
  supportingFiles: File[],
): { valid: boolean; errors: FileValidationError[]; totalBytes: number } {
  const errors: FileValidationError[] = [];

  if (!notebookFile) {
    errors.push({ filename: 'notebook', message: 'Select a .ipynb notebook file to upload.' });
  } else {
    const nbErr = validateNotebookFile(notebookFile);
    if (nbErr) errors.push({ filename: notebookFile.name, message: nbErr });
  }

  const seenPaths = new Set<string>();
  let totalBytes = notebookFile?.size ?? 0;

  for (const file of supportingFiles) {
    totalBytes += file.size;
    if (!isSupportedSupportingFile(file.name)) {
      errors.push({
        filename: file.name,
        message: `Unsupported file type. Allowed: ${UPLOAD_LIMITS.ALLOWED_SUPPORTING_EXTS.join(', ')} or ${UPLOAD_LIMITS.SPECIAL_ROOT_FILE}.`,
      });
      continue;
    }
    const stagedPath = getStagedRelativePath(file.name).toLowerCase();
    if (seenPaths.has(stagedPath)) {
      errors.push({
        filename: file.name,
        message: `Duplicate staged resource path "${stagedPath}".`,
      });
    }
    seenPaths.add(stagedPath);
  }

  const maxTotalBytes = UPLOAD_LIMITS.MAX_UPLOAD_MB * 1024 * 1024;
  if (totalBytes > maxTotalBytes) {
    errors.push({
      filename: 'Upload batch',
      message: `Total upload size (${formatBytes(totalBytes)}) exceeds the ${UPLOAD_LIMITS.MAX_UPLOAD_MB} MB limit.`,
    });
  }

  return {
    valid: errors.length === 0,
    errors,
    totalBytes,
  };
}
