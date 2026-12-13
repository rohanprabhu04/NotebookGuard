import React from 'react';

export interface CardProps {
  children: React.ReactNode;
  className?: string;
  interactive?: boolean;
  padding?: 'none' | 'sm' | 'md' | 'lg';
}

const PADDING_MAP = {
  none: '',
  sm: 'p-4',
  md: 'p-5',
  lg: 'p-6',
};

export function Card({
  children,
  className = '',
  interactive = false,
  padding = 'md',
}: CardProps) {
  return (
    <div
      className={`ng-surface rounded-xl ${interactive ? 'ng-surface-interactive' : ''} ${PADDING_MAP[padding]} ${className}`}
    >
      {children}
    </div>
  );
}
