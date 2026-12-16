/** Join class names, skipping falsy parts: cx('a', on && 'b', undefined) -> 'a b'. */
// ponytail: no tailwind-merge; variants are typed Records that never set the same property twice.
export const cx = (...parts: (string | false | null | undefined)[]): string => parts.filter(Boolean).join(' ');
