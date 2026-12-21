import { useEffect, useState } from 'react';

/** The phone layout's breakpoint: below it, wide tables and charts switch to a narrow form. */
export const NARROW_QUERY = '(max-width: 640px)';

export function isNarrow() {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(NARROW_QUERY).matches;
}

/** True on a phone-sized screen; follows rotation and window resizes. */
export function useNarrow() {
  const [narrow, setNarrow] = useState(isNarrow);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined;
    const mq = window.matchMedia(NARROW_QUERY);
    const on = () => setNarrow(mq.matches);
    on();
    mq.addEventListener?.('change', on);
    return () => mq.removeEventListener?.('change', on);
  }, []);
  return narrow;
}
