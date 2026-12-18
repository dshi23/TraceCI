import { useEffect, useState } from 'react';
import { api } from './api';
import type { Investigation } from './api';

export function useTrace(id: string | null, refresh: () => Promise<void>, warn: (message: string) => void) {
  const [detail, setDetail] = useState<Investigation | null>(null);
  const [connection, setConnection] = useState('Connecting');

  useEffect(() => {
    setDetail(null);
    if (!id) return;
    const path = `/investigations/${id}`;
    let closed = false;
    let stream: EventSource | undefined;
    let timer: number | undefined;
    let failures = 0;

    function receive(message: MessageEvent) {
      if (closed) return;
      const delta = JSON.parse(message.data) as Partial<Investigation>;
      setDetail(current => {
        if (current?.id !== id || current.status === 'cancelled') return current;
        const events = current.events || [];
        const last = Number(events.at(-1)?.id ?? 0);
        const fresh = (delta.events || []).filter(event => Number(event.id) > last);
        return { ...current, ...delta, events: [...events, ...fresh] };
      });
      if (message.type === 'done') {
        stream?.close();
        void refresh();
      }
    }

    async function load(poll = false) {
      try {
        const run = await api<Investigation>(path);
        if (closed) return;
        setDetail(run);
        if (run.status !== 'running' && run.status !== 'queued') {
          if (poll) void refresh();
          return;
        }
        if (poll || !('EventSource' in window)) {
          setConnection('Polling');
          timer = window.setTimeout(() => void load(true), 1500);
          return;
        }
        const cursor = run.events?.at(-1)?.id ?? 0;
        stream = new EventSource(`/api${path}/events?after=${cursor}`);
        stream.onopen = () => { failures = 0; setConnection('Live'); };
        stream.addEventListener('trace', receive);
        stream.addEventListener('done', receive);
        stream.onerror = () => {
          if (closed) return;
          // Native reconnect carries Last-Event-ID. Fall back on blocked streams.
          if (stream?.readyState === EventSource.CLOSED || ++failures >= 3) {
            stream?.close();
            void load(true);
          } else {
            setConnection('Reconnecting');
          }
        };
      } catch (error) {
        if (closed) return;
        warn(error instanceof Error ? error.message : 'Unable to load investigation');
        timer = window.setTimeout(() => void load(poll), 2500);
      }
    }

    setConnection('Connecting');
    void load();
    return () => {
      closed = true;
      stream?.close();
      window.clearTimeout(timer);
    };
  }, [id, refresh, warn]);

  return { detail, setDetail, connection };
}
