import { Loader2 } from 'lucide-react';

export function Spinner({ label = 'Loading...' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2.5 py-10 text-sm text-[#5D6675]">
      <Loader2 className="h-5 w-5 animate-spin text-[#163E72]" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}
