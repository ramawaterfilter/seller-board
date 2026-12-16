export type BadgeTone = 'success' | 'warning' | 'danger' | 'info' | 'neutral';

export interface BadgeProps {
  tone: BadgeTone;
  label: string;
  className?: string;
}
