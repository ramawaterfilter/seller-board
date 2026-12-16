/* Layer: templates > ErrorState. Purpose: a screen-level error with an optional retry. */
import { RotateCw } from 'lucide-react';
import { Button } from '../../atoms/Button';
import { Notice } from '../../molecules/Notice';
import type { ErrorStateProps } from './ErrorState.Types';

export function ErrorState({ message, retry }: ErrorStateProps) {
  return <Notice tone="danger" action={retry && <Button variant="ghost" icon={<RotateCw size={16} aria-hidden="true" />}
    onClick={retry} className="-my-2">Try again</Button>}>{message}</Notice>;
}
