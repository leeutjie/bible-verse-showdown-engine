import { useEffect, useRef, useState } from 'react';
import { ApiError, errorMessage } from './api';

export function useAction(onUnauthorized?: () => void) {
  const running = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function run(action: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401 && onUnauthorized) {
        onUnauthorized();
      } else {
        setError(errorMessage(failure));
      }
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  return { busy, error, run };
}

export function useResource<T>(load: (signal: AbortSignal) => Promise<T>, onUnauthorized?: () => void) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    setData(undefined);
    setError('');
    load(request.signal).then((value) => {
      if (!request.signal.aborted) setData(value);
    }).catch((failure) => {
      if (request.signal.aborted) return;
      if (failure instanceof ApiError && failure.status === 401 && onUnauthorized) {
        onUnauthorized();
      } else {
        setError(errorMessage(failure));
      }
    });
    return () => request.abort();
  }, [load, attempt, onUnauthorized]);

  return { data, error, retry: () => setAttempt((value) => value + 1) };
}

export function ErrorNotice({ error }: { error: string }) {
  return error && <p className="notice notice-error" role="alert">{error}</p>;
}

export function Loading({ error, retry }: { error: string; retry?: () => void }) {
  if (!error) return <p role="status" className="muted">Loading…</p>;
  return <div><ErrorNotice error={error} />{retry && <button className="button secondary" onClick={retry}>Try again</button>}</div>;
}
