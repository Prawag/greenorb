import { useCallback, useEffect, useRef, useState } from 'react';
import { api, getToken } from '../api.js';

// Public overview data is kept in localStorage so a returning visitor sees the last numbers at
// once while fresh ones load (the free API server can take a while to wake up).
const CACHE_PREFIX = 'greenorb.cache:';
const CACHE_MAX_CHARS = 400_000;
const CACHE_MAX_AGE_MS = 7 * 24 * 3600 * 1000;

export function readCache(path) {
  try {
    const raw = localStorage.getItem(CACHE_PREFIX + path);
    if (!raw) return null;
    const { t, d } = JSON.parse(raw);
    if (!t || Date.now() - t > CACHE_MAX_AGE_MS) return null;
    return d;
  } catch {
    return null;
  }
}

export function writeCache(path, data) {
  try {
    const raw = JSON.stringify({ t: Date.now(), d: data });
    if (raw.length > CACHE_MAX_CHARS) return;
    localStorage.setItem(CACHE_PREFIX + path, raw);
  } catch {
    /* storage full or unavailable: skip caching */
  }
}

/**
 * Fetch JSON from the API with loading/error state; refetches when `path` changes.
 * `cache: true` shows the last stored copy immediately (public data only: skipped for reviewers).
 */
export function useApi(path, { poll = 0, enabled = true, cache = false } = {}) {
  const useCache = cache && !getToken();
  const [data, setData] = useState(() => (useCache && path ? readCache(path) : null));
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(Boolean(path && enabled));
  const [stale, setStale] = useState(() => Boolean(useCache && path && readCache(path)));
  const ctrl = useRef(null);
  const retry = useRef(null);
  const dataRef = useRef(data);
  useEffect(() => {
    dataRef.current = data;
  }, [data]);

  const load = useCallback(
    async (quiet = false) => {
      if (!path || !enabled) return;
      ctrl.current?.abort();
      const c = new AbortController();
      ctrl.current = c;
      if (!quiet) setLoading(true);
      try {
        const d = await api(path, { signal: c.signal });
        setData(d);
        setError(null);
        setStale(false);
        if (useCache) writeCache(path, d);
      } catch (e) {
        if (e.name === 'AbortError') return;
        if (e.transient && dataRef.current != null) {
          // Keep showing what we have (marked as not current) and try again shortly, instead of
          // replacing good figures with an error because the server was briefly busy.
          setStale(true);
          setError(null);
          clearTimeout(retry.current);
          if (!poll) retry.current = setTimeout(() => load(true), 30000);
        } else setError(e);
      } finally {
        if (ctrl.current === c) setLoading(false);
      }
    },
    [path, enabled, useCache, poll],
  );

  useEffect(() => {
    load();
    return () => {
      ctrl.current?.abort();
      clearTimeout(retry.current);
    };
  }, [load]);

  useEffect(() => {
    if (!poll) return undefined;
    const t = setInterval(() => load(true), poll);
    return () => clearInterval(t);
  }, [poll, load]);

  return { data, error, loading, stale, reload: load, setData };
}
