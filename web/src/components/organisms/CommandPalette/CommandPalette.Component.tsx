/* Layer: organisms > CommandPalette. Purpose: Ctrl K screen search over every routable register
   screen (config/nav SEARCHABLE), in a modal dialog; Enter opens the first match. */
import { useEffect, useRef, useState } from 'react';
import { Dialog } from '../Dialog';
import { CONTROL } from '../../atoms/Input';
import { ROUTES, type ScreenId } from '../../../routes';
import { moduleTag, screenTitle, SEARCHABLE, SHOW_REGISTER_IDS } from '../../../config/nav';
import type { CommandPaletteProps } from './CommandPalette.Types';

/** Screens matching every word of the query (id, title or register name). */
export function searchScreens(query: string): ScreenId[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return SEARCHABLE.filter(id => {
    const text = `${id} ${moduleTag(id)} ${screenTitle(id)} ${ROUTES[id].name}`.toLowerCase();
    return words.every(word => text.includes(word));
  });
}

export function CommandPalette({ open, onOpen, onClose, onPick }: CommandPaletteProps) {
  const [query, setQuery] = useState('');
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { if (open) { setQuery(''); input.current?.focus(); } }, [open]);
  useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); onOpen(); }
    };
    window.addEventListener('keydown', listen);
    return () => window.removeEventListener('keydown', listen);
  }, [onOpen]);
  const results = searchScreens(query);
  return <Dialog open={open} title="Search screens" onClose={onClose}>
    <div className="flex w-[min(35rem,86vw)] flex-col gap-3 px-5 pb-5">{/* arbitrary sizes: 560 px palette capped to the viewport; list scrolls past 55vh */}
      {/* Native input: the Input atom does not forward refs (React 18) and the palette focuses it. */}
      <input ref={input} type="search" className={CONTROL} aria-label="Search screens" placeholder="Screen name, module or SCR id"
        value={query} onChange={e => setQuery(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter' && results[0]) onPick(results[0]); }} />
      <ul aria-label={`${results.length} screens`} className="m-0 flex max-h-[55vh] list-none flex-col gap-1 overflow-y-auto p-0">
        {results.map(id => <li key={id}><button type="button" onClick={() => onPick(id)}
          className="flex min-h-11 w-full cursor-pointer items-center justify-between gap-3 rounded-md px-3 text-left text-md
            text-text transition-colors duration-150 ease-standard hover:bg-surface-alt focus-visible:bg-surface-alt
            focus-visible:outline-2 focus-visible:outline-accent">
          <span>{screenTitle(id)}</span>
          {SHOW_REGISTER_IDS && <span className="text-xs text-muted">{moduleTag(id)} · {id}</span>}</button></li>)}
      </ul>
      {!results.length && <p className="m-0 text-sm text-muted">No screen matches “{query}”.</p>}
    </div>
  </Dialog>;
}
