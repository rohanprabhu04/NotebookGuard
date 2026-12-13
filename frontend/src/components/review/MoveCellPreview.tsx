import { ArrowRight, MoveVertical } from 'lucide-react';
import type { Cell, MoveCellOperation } from '../../types/api';
import { displayCellNumber } from '../../utils/formatters';

interface MoveCellPreviewProps {
  cells: Cell[];
  operation: MoveCellOperation;
}

export function MoveCellPreview({ cells, operation }: MoveCellPreviewProps) {
  const fromIdx = cells.findIndex((c) => c.cell_id === operation.cell_id);
  const beforeIdx = cells.findIndex((c) => c.cell_id === operation.before_cell_id);

  if (fromIdx === -1 || beforeIdx === -1) {
    return (
      <div className="rounded-lg border border-[#F3D89B] bg-[#FEF7E6] p-3 text-xs text-[#7C4706]">
        Move preview unavailable: target cell IDs are not present in the currently selected version.
      </div>
    );
  }

  const afterCells = [...cells];
  const [moved] = afterCells.splice(fromIdx, 1);
  const insertAt = afterCells.findIndex((c) => c.cell_id === operation.before_cell_id);
  afterCells.splice(insertAt, 0, moved);

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="rounded-lg border border-[#DED8C8] bg-[#FCFBF8] p-3.5 space-y-2">
        <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#5D6675]">
          Before (Current Order)
        </div>
        <ul className="space-y-1.5 font-mono text-xs">
          {cells.map((c) => {
            const isMoved = c.cell_id === operation.cell_id;
            return (
              <li
                key={c.cell_id}
                className={`rounded-md border px-2.5 py-2 ${
                  isMoved
                    ? 'border-[#FECACA] bg-[#FEF2F2] text-[#991B1B]'
                    : 'border-[#ECE8DC] bg-white text-[#333B48]'
                }`}
              >
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-semibold">{displayCellNumber(c.cell_index)}</span>
                  {isMoved ? <span className="font-semibold">Moving ↑</span> : null}
                </div>
                <div className="mt-1 truncate opacity-80">
                  {c.source.split('\n')[0] || '(empty)'}
                </div>
              </li>
            );
          })}
        </ul>
      </div>

      <div className="rounded-lg border border-[#B6E7CB] bg-[#ECFDF3]/50 p-3.5 space-y-2">
        <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-[#146C3B]">
          <MoveVertical className="h-3.5 w-3.5" />
          After (Proposed Order)
        </div>
        <ul className="space-y-1.5 font-mono text-xs">
          {afterCells.map((c, newIdx) => {
            const isMoved = c.cell_id === operation.cell_id;
            return (
              <li
                key={c.cell_id}
                className={`rounded-md border px-2.5 py-2 ${
                  isMoved
                    ? 'border-[#86EFAC] bg-[#DCFCE7] text-[#146C3B]'
                    : 'border-[#ECE8DC] bg-white text-[#333B48]'
                }`}
              >
                <div className="flex items-center justify-between text-[11px]">
                  <span className="flex items-center gap-1 font-semibold">
                    {displayCellNumber(newIdx)}
                    {isMoved ? (
                      <>
                        <ArrowRight className="h-3 w-3" /> moved from #{c.cell_index + 1}
                      </>
                    ) : null}
                  </span>
                </div>
                <div className="mt-1 truncate opacity-80">
                  {c.source.split('\n')[0] || '(empty)'}
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
