import { Layers3 } from 'lucide-react';

export function EmptyState({ title, detail }: { title: string; detail: string }) {
  return <div className="empty-state"><div className="empty-icon"><Layers3 size={27} /></div>
    <h3>{title}</h3><p>{detail}</p></div>;
}
