import type { ReactNode } from 'react';

export function Table({ caption, head, children, className }: {
  caption: string; head: ReactNode; children: ReactNode; className?: string;
}) {
  return <div className={className ?? 'table-scroll'}>
    <table>
      <caption className="sr-only">{caption}</caption>
      <thead>{head}</thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}
