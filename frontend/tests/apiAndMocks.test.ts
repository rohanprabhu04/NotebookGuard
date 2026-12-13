import { beforeEach, describe, expect, it } from 'vitest';
import { NotebookGuardApiError } from '../src/api/client';
import { mockService } from '../src/mocks/mockService';
import { displayCellNumber } from '../src/utils/formatters';
import { parseSafeOutputs } from '../src/utils/safeRender';
import { getStagedRelativePath, validateUploadBatch } from '../src/utils/validators';

describe('NotebookGuard invariants & mock backend alignment', () => {
  beforeEach(() => {
    mockService.reset();
  });

  it('displays 1-based cell numbers for 0-based cell_index', () => {
    expect(displayCellNumber(0)).toBe('Cell #1');
    expect(displayCellNumber(4)).toBe('Cell #5');
    expect(displayCellNumber(null)).toBe('Notebook-level');
  });

  it('stages supporting resources under data/<basename> and requirements.txt at root', () => {
    expect(getStagedRelativePath('sales.csv')).toBe('data/sales.csv');
    expect(getStagedRelativePath('requirements.txt')).toBe('requirements.txt');
  });

  it('rejects non-.ipynb notebooks and unsupported supporting files', () => {
    const badNb = new File(['hello'], 'script.py', { type: 'text/plain' });
    const badSupport = new File(['bin'], 'model.pkl', { type: 'application/octet-stream' });
    const res = validateUploadBatch(badNb, [badSupport]);
    expect(res.valid).toBe(false);
    expect(res.errors.length).toBeGreaterThanOrEqual(2);
  });

  it('strips unsafe HTML/SVG outputs while preserving safe stdout and PNG raster images', () => {
    const outputs = [
      { output_type: 'stream', name: 'stdout', text: 'Accuracy: 0.91\n' },
      {
        output_type: 'display_data',
        data: { 'text/html': '<script>alert(1)</script>' },
      },
      {
        output_type: 'display_data',
        data: { 'image/png': 'iVBORw0KGgo=' },
      },
    ];
    const safe = parseSafeOutputs(outputs);
    expect(safe[0]).toEqual({ kind: 'text', text: 'Accuracy: 0.91\n', label: 'stdout' });
    expect(safe[1].kind).toBe('omitted');
    expect(safe[2]).toEqual({
      kind: 'image',
      mime: 'image/png',
      dataUrl: 'data:image/png;base64,iVBORw0KGgo=',
    });
  });

  it('completes full hardcoded_path -> review -> apply -> clean sandbox verification flow', async () => {
    const nb = await mockService.getNotebook('nb-04-hardcoded-path');
    expect(nb.original_version_id).toBe('ver-04-v1');

    const repairsRes = await mockService.getRepairs(nb.notebook_id, 'ana-04-1');
    const pathRepair = repairsRes.repairs.find((r) => r.repair_id === 'rep-04-path')!;
    expect(pathRepair.decision).toBe('pending');

    await mockService.reviewRepair(pathRepair.repair_id, { decision: 'accepted' });

    const newVer = await mockService.applyRepairs(nb.notebook_id, {
      version_id: nb.current_version_id,
      repair_ids: [pathRepair.repair_id],
    });
    expect(newVer.parent_version_id).toBe('ver-04-v1');

    // Verify original version remains unchanged and repaired version clears outputs
    const origCells = await mockService.getCells(nb.notebook_id, nb.original_version_id);
    const newCells = await mockService.getCells(nb.notebook_id, newVer.version_id);
    expect(origCells.cells[2].source).toContain('C:\\Users');
    expect(newCells.cells[2].source).toContain('data/sales_2025.csv');
    expect(newCells.cells[4].saved_outputs).toEqual([]);

    // Execute new version in simulated sandbox
    const job = await mockService.executeVersion(nb.notebook_id, {
      version_id: newVer.version_id,
    });
    let polled = await mockService.getJob(job.job_id);
    while (polled.status !== 'completed') {
      polled = await mockService.getJob(job.job_id);
    }

    const execId = polled.result!.execution_id!;
    const exec = await mockService.getExecution(execId);
    expect(exec.status).toBe('passed');

    const verification = await mockService.getVerification(
      nb.notebook_id,
      execId,
      'ana-04-1',
    );
    expect(verification.execution_reproducibility).toBe('passed');
    expect(verification.scientific_result_reproducibility).toBe('not_tested');
  });

  it('enforces expected_source_sha256 preservation on repair edit and MAX_AI_REPAIR_ROUNDS=2', async () => {
    await expect(
      mockService.reviewRepair('rep-04-path', {
        decision: 'edited',
        operations: [
          {
            op: 'replace_cell',
            cell_id: 'c-04-2',
            expected_source_sha256: 'tampered-hash',
            replacement_source: 'df = pd.read_csv("data/sales_2025.csv")',
          },
        ],
      }),
    ).rejects.toBeInstanceOf(NotebookGuardApiError);

    // 2 allowed reanalyze rounds, 3rd returns 409 REPAIR_LIMIT
    await mockService.reanalyzeNotebook('nb-04-hardcoded-path', {
      analysis_id: 'ana-04-1',
      execution_id: 'exec-04-baseline',
      allow_ai: true,
    });
    await mockService.reanalyzeNotebook('nb-04-hardcoded-path', {
      analysis_id: 'ana-04-1',
      execution_id: 'exec-04-baseline',
      allow_ai: true,
    });
    await expect(
      mockService.reanalyzeNotebook('nb-04-hardcoded-path', {
        analysis_id: 'ana-04-1',
        execution_id: 'exec-04-baseline',
        allow_ai: true,
      }),
    ).rejects.toMatchObject({ code: 'REPAIR_LIMIT', status: 409 });
  });
});
