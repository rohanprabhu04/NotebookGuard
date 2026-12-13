import { useCallback, useState } from 'react';
import toast from 'react-hot-toast';
import type { DownloadArtifactParams } from '../api/requests';
import { notebookGuardApi } from '../api/serviceAdapter';
import type { ID } from '../types/api';

export function useDownloadArtifact() {
  const [downloadingArtifact, setDownloadingArtifact] = useState<string | null>(null);

  const download = useCallback(
    async (notebookId: ID, params: DownloadArtifactParams) => {
      setDownloadingArtifact(params.artifact);
      try {
        const { blob, filename } = await notebookGuardApi.downloadArtifact(
          notebookId,
          params,
        );
        const objectUrl = URL.createObjectURL(blob);
        try {
          const anchor = document.createElement('a');
          anchor.href = objectUrl;
          anchor.download = filename;
          document.body.appendChild(anchor);
          anchor.click();
          document.body.removeChild(anchor);
          toast.success(`Downloaded ${filename}`);
        } finally {
          window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
        }
      } catch (err) {
        const message =
          err instanceof Error ? err.message : 'Failed to download artifact.';
        toast.error(message);
      } finally {
        setDownloadingArtifact(null);
      }
    },
    [],
  );

  return { download, downloadingArtifact };
}
