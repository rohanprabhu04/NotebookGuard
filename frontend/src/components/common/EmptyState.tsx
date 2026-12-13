import React from 'react';
import { Card } from './Card';

export interface EmptyStateProps {
  icon: React.ReactNode;
  title: string;
  description: string;
  action?: React.ReactNode;
}

export function EmptyState({ icon, title, description, action }: EmptyStateProps) {
  return (
    <Card className="flex flex-col items-center justify-center py-12 px-6 text-center bg-[#FCFBF8]">
      <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-xl border border-[#DED8C8] bg-[#F6F4EE] text-[#333B48]">
        {icon}
      </div>
      <h3 className="font-editorial text-lg font-semibold text-[#14181F]">{title}</h3>
      <p className="mt-1.5 max-w-md text-sm text-[#5D6675] leading-relaxed">{description}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </Card>
  );
}
