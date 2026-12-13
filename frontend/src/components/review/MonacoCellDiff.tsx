import { DiffEditor, Editor } from '@monaco-editor/react';

interface MonacoCellDiffProps {
  originalSource: string;
  modifiedSource: string;
  isEditing: boolean;
  onEditChange: (value: string) => void;
}

export function MonacoCellDiff({
  originalSource,
  modifiedSource,
  isEditing,
  onEditChange,
}: MonacoCellDiffProps) {
  if (isEditing) {
    return (
      <div className="space-y-2">
        <div className="flex items-center justify-between text-xs text-[#5D6675]">
          <span className="font-medium text-[#14181F]">
            Editing Replacement Cell Source (Python)
          </span>
          <span className="font-mono text-[11px] text-[#92540A]">
            expected_source_sha256 preserved from server
          </span>
        </div>
        <div className="overflow-hidden rounded-lg border-2 border-[#B45309] bg-[#11151c]">
          <Editor
            height="240px"
            defaultLanguage="python"
            theme="vs-dark"
            value={modifiedSource}
            onChange={(val) => onEditChange(val ?? '')}
            options={{
              minimap: { enabled: false },
              fontSize: 13,
              fontFamily: 'IBM Plex Mono, monospace',
              scrollBeyondLastLine: false,
              wordWrap: 'on',
              padding: { top: 12, bottom: 12 },
            }}
          />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 px-1 font-mono text-[11px] font-medium text-[#5D6675]">
        <span>Original Cell Source (Preserved)</span>
        <span>Proposed Replacement Source</span>
      </div>
      <div className="overflow-hidden rounded-lg border border-[#242B38] bg-[#11151c]">
        <DiffEditor
          height="240px"
          language="python"
          theme="vs-dark"
          original={originalSource}
          modified={modifiedSource}
          options={{
            readOnly: true,
            renderSideBySide: true,
            minimap: { enabled: false },
            fontSize: 13,
            fontFamily: 'IBM Plex Mono, monospace',
            scrollBeyondLastLine: false,
            wordWrap: 'on',
            padding: { top: 10, bottom: 10 },
          }}
        />
      </div>
    </div>
  );
}
