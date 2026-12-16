/* Layer: organisms > ScreenContractDrawer. Purpose: the "Screen contract" button and its dialog:
   register name, route, release, work packages, features, requirements and calculations. */
import { useState, type ReactNode } from 'react';
import { FileSearch } from 'lucide-react';
import { Dialog } from '../Dialog';
import { Button } from '../../atoms/Button';
import { ROUTES } from '../../../routes';
import { SCREEN_CONTRACTS } from '../../../screenContracts.generated';
import { pathFor, releaseTag } from '../../../config/nav';
import type { ScreenContractDrawerProps } from './ScreenContractDrawer.Types';

const Row = ({ term, children }: { term: string; children: ReactNode }) => <>
  <dt className="text-muted">{term}</dt><dd className="m-0 mb-3 wrap-anywhere sm:col-span-3 sm:mb-0">{children}</dd></>;

export function ScreenContractDrawer({ screen }: ScreenContractDrawerProps) {
  const [open, setOpen] = useState(false);
  const meta = SCREEN_CONTRACTS[screen];
  if (!meta) return null;
  return <>
    <Button variant="secondary" icon={<FileSearch size={16} aria-hidden="true" />} onClick={() => setOpen(true)}>
      Screen contract</Button>
    <Dialog open={open} title={`Screen contract · ${screen}`} onClose={() => setOpen(false)}>
      <div className="flex flex-col gap-3 px-5 pb-5">
        <dl className="m-0 grid grid-cols-1 gap-x-4 gap-y-2 text-sm text-text sm:grid-cols-4">
          <Row term="Register name">{ROUTES[screen].name}</Row>
          <Row term="Route"><code className="font-code">{pathFor(screen)}</code></Row>
          <Row term="Release">{releaseTag(screen) || '—'}</Row>
          <Row term="Work packages">{meta.wps.join(', ') || '—'}</Row>
          <Row term="Features">{meta.features.map(f => meta.conditional.includes(f) ? `${f} (conditional)` : f).join(', ') || '—'}</Row>
          <Row term="Requirements">{meta.reqs.join(', ') || '—'}</Row>
          <Row term="Calculations">{meta.calcs.join(', ') || '—'}</Row>
        </dl>
        <p className="m-0 text-xs text-muted">All requirements remain unaccepted until their work package passes its gates.</p>
      </div>
    </Dialog></>;
}
