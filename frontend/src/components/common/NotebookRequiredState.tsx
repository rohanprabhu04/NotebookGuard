import { Link } from 'react-router-dom';
import { FileCode2, UploadCloud } from 'lucide-react';
import { useWorkspace } from '../../context/WorkspaceContext';
import { useNotebooksList } from '../../hooks/useNotebookWorkflow';
import { formatDateTime } from '../../utils/formatters';
import { Button } from './Button';
import { Card } from './Card';
import { EmptyState } from './EmptyState';

export function NotebookRequiredState({ stageName }: { stageName: string }) {
  const { data } = useNotebooksList();
  const { selectNotebook } = useWorkspace();
  const notebooks = data?.notebooks ?? [];

  return (
    <div className="space-y-6">
      <EmptyState
        icon={<FileCode2 className="h-6 w-6 text-[#163E72]" />}
        title={`Select a notebook for ${stageName}`}
        description="Choose an existing notebook from your audit ledger below, or upload a new .ipynb file to begin."
        action={
          <Link to="/upload">
            <Button variant="signal" icon={<UploadCloud className="h-4 w-4" />}>
              Upload Notebook
            </Button>
          </Link>
        }
      />

      {notebooks.length > 0 ? (
        <Card>
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#5D6675] mb-3">
            Available Notebooks in Ledger
          </h2>
          <div className="divide-y divide-[#ECE8DC]">
            {notebooks.map((nb) => (
              <div
                key={nb.notebook_id}
                className="flex flex-wrap items-center justify-between gap-3 py-3"
              >
                <div>
                  <div className="font-medium text-[#14181F]">{nb.filename}</div>
                  <div className="text-xs text-[#5D6675]">
                    {nb.total_cells} cells ({nb.code_cells} code) · Uploaded{' '}
                    {formatDateTime(nb.created_at)}
                  </div>
                </div>
                <Link
                  to={`/notebooks/${encodeURIComponent(nb.notebook_id)}`}
                  onClick={() => selectNotebook(nb.notebook_id, nb.current_version_id)}
                >
                  <Button size="sm" variant="secondary">
                    Open Workspace
                  </Button>
                </Link>
              </div>
            ))}
          </div>
        </Card>
      ) : null}
    </div>
  );
}
