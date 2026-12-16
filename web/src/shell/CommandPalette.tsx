import { useEffect, useRef, useState } from 'react';
import { Dialog } from '../components/ui';
import { ROUTES, type ScreenId } from '../routes';
import { moduleTag, screenTitle, SEARCHABLE } from '../config/nav';

/** Screens matching every word of the query (id, title or register name). */
export function searchScreens(query: string): ScreenId[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return SEARCHABLE.filter(id => {
    const text = `${id} ${moduleTag(id)} ${screenTitle(id)} ${ROUTES[id].name}`.toLowerCase();
    return words.every(word => text.includes(word));
  });
}

export function CommandPalette({ open, onClose, onPick }: {
  open: boolean; onClose: () => void; onPick: (screen: ScreenId) => void;
}) {
  const [query, setQuery] = useState('');
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { if (open) { setQuery(''); input.current?.focus(); } }, [open]);
  const results = searchScreens(query);
  return <Dialog open={open} title="Search screens" onClose={onClose}>
    <div className="palette">
      <input ref={input} type="search" aria-label="Search screens" placeholder="Screen name, module or SCR id"
        value={query} onChange={e => setQuery(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter' && results[0]) onPick(results[0]); }} />
      <ul className="palette-list" aria-label={`${results.length} screens`}>
        {results.map(id => <li key={id}><button type="button" onClick={() => onPick(id)}>
          <span>{screenTitle(id)}</span><span className="tiny muted">{moduleTag(id)} · {id}</span></button></li>)}
      </ul>
      {!results.length && <p className="tiny">No screen matches “{query}”.</p>}
    </div>
  </Dialog>;
}
