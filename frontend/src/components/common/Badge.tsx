import React from 'react';

export type BadgeTone =
  | 'neutral'
  | 'crimson'
  | 'emerald'
  | 'amber'
  | 'red'
  | 'indigo'
  | 'sky';

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: 'bg-[#ECE8DC] text-[#333B48] border-[#D5CEBC]',
  crimson: 'bg-[#FDF0EC] text-[#9A2E14] border-[#ECC5B9]',
  emerald: 'bg-[#ECFDF3] text-[#146C3B] border-[#B6E7CB]',
  amber: 'bg-[#FEF7E6] text-[#92540A] border-[#F3D89B]',
  red: 'bg-[#FEF2F2] text-[#991B1B] border-[#FECACA]',
  indigo: 'bg-[#EFF4FF] text-[#163E72] border-[#C5D6F6]',
  sky: 'bg-[#F0F7FF] text-[#154D71] border-[#C4DDF4]',
};

export interface BadgeProps {
  children: React.ReactNode;
  tone?: BadgeTone;
  className?: string;
  title?: string;
}

export function Badge({ children, tone = 'neutral', className = '', title }: BadgeProps) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 font-mono text-[11px] font-medium tracking-tight ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
