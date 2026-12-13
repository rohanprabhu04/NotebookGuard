import DOMPurify from 'dompurify';

export interface SafeCellOutput {
  kind: 'text' | 'error' | 'image' | 'omitted';
  text?: string;
  mime?: string;
  dataUrl?: string;
  label?: string;
}

const ALLOWED_RASTER_MIMES = ['image/png', 'image/jpeg', 'image/webp'] as const;

export function sanitizeMarkdownInput(source: string): string {
  // Strip any raw HTML tags before handing to ReactMarkdown
  return DOMPurify.sanitize(source, { ALLOWED_TAGS: [], ALLOWED_ATTR: [] });
}

function joinLines(value: unknown): string {
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return value.map((v) => String(v)).join('');
  return '';
}

/**
 * Converts nbformat saved_outputs entries into safe display descriptors.
 * Never allows HTML, SVG, or script outputs (per FRONTEND.md security rules).
 */
export function parseSafeOutputs(savedOutputs: unknown[]): SafeCellOutput[] {
  if (!Array.isArray(savedOutputs) || savedOutputs.length === 0) return [];

  const results: SafeCellOutput[] = [];

  for (const raw of savedOutputs) {
    if (!raw || typeof raw !== 'object') continue;
    const out = raw as Record<string, unknown>;
    const outputType = typeof out.output_type === 'string' ? out.output_type : '';

    if (outputType === 'stream') {
      const text = joinLines(out.text);
      if (text) results.push({ kind: 'text', text, label: String(out.name ?? 'stdout') });
      continue;
    }

    if (outputType === 'error') {
      const ename = typeof out.ename === 'string' ? out.ename : 'Error';
      const evalue = typeof out.evalue === 'string' ? out.evalue : '';
      const tb = Array.isArray(out.traceback)
        ? out.traceback.map((l) => String(l)).join('\n')
        : '';
      results.push({
        kind: 'error',
        text: tb || `${ename}: ${evalue}`,
        label: ename,
      });
      continue;
    }

    if (outputType === 'execute_result' || outputType === 'display_data') {
      const data = out.data as Record<string, unknown> | undefined;
      if (!data || typeof data !== 'object') continue;

      let matchedImage = false;
      for (const mime of ALLOWED_RASTER_MIMES) {
        const b64 = data[mime];
        if (typeof b64 === 'string' && /^[A-Za-z0-9+/=\s]+$/.test(b64)) {
          results.push({
            kind: 'image',
            mime,
            dataUrl: `data:${mime};base64,${b64.replace(/\s+/g, '')}`,
          });
          matchedImage = true;
          break;
        }
      }
      if (matchedImage) continue;

      if (data['text/plain']) {
        results.push({ kind: 'text', text: joinLines(data['text/plain']), label: 'text/plain' });
        continue;
      }

      results.push({
        kind: 'omitted',
        label: 'Unsupported/unsafe output (HTML, SVG, or script) hidden by security policy',
      });
    }
  }

  return results;
}
