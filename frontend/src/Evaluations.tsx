import { useEffect, useState } from 'react';
import { ArrowUpRight, Download, FlaskConical, Play } from 'lucide-react';
import { api } from './api';
import type { Health, Mode, Status } from './api';

type Trial = {
  investigation_id: string; scenario: string; status: Status; duration_seconds: number;
  tool_calls: number; heldout: number | null;
};
type Batch = {
  id: string; mode: Mode; model: string; complete: boolean; finished: number; total: number;
  created_at: string; verified: number; visible_only: number; p95_seconds: number | null;
  input_tokens: number | null; output_tokens: number | null; results: Trial[];
};

export function Evaluations({ health, onInspect }: {
  health: Health | null; onInspect: (id: string) => void;
}) {
  const [batches, setBatches] = useState<Batch[]>([]);
  const [mode, setMode] = useState<Mode>('demo');
  const [cost, setCost] = useState(false);
  const [posting, setPosting] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let stopped = false;
    let timer = 0;
    const reload = async () => {
      try {
        const data = await api<Batch[]>('/evaluations');
        if (!stopped) {
          setBatches(data);
          timer = window.setTimeout(reload, data.some(batch => !batch.complete) ? 1500 : 12000);
        }
      } catch (cause) {
        if (!stopped) setError((cause as Error).message);
      } finally { if (!stopped) setLoading(false); }
    };
    void reload();
    return () => { stopped = true; clearTimeout(timer); };
  }, [revision]);

  const launch = async () => {
    setPosting(true); setError('');
    try {
      await api<Batch>('/evaluations', {method:'POST', body:JSON.stringify({mode, confirm_cost:cost})});
      setRevision(n => n + 1); setCost(false);
    } catch (cause) { setError((cause as Error).message); }
    finally { setPosting(false); }
  };
  return <>
    <div className="page-heading"><div><div className="eyebrow">REPAIR QUALITY</div>
      <h1>Evaluations</h1><p>Compare patches on the same regressions, including edge cases withheld until verification.</p>
    </div></div>
    <section className="info-card eval-launch">
      <div className="info-heading"><FlaskConical size={18}/><h2>Python regression suite</h2></div>
      <p>3 tasks · discount calculation, shipping thresholds and pagination · 27 held-out cases</p>
      <div className="p0-actions">
        <select aria-label="Evaluation mode" className="p0-select" value={mode} disabled={posting}
          onChange={event => {setMode(event.target.value as Mode); setCost(false);}}>
          <option value="demo">Offline baseline</option><option value="model">{health?.provider === 'openai' ? 'OpenAI' : 'Anthropic'} model</option>
        </select>
        <button className="button primary" disabled={posting || !health?.worker_alive || (mode === 'model' && (!health.model_configured || !cost))}
          onClick={() => void launch()}><Play size={14}/>{posting ? 'Starting…' : 'Run evaluation'}</button>
      </div>
      {mode === 'demo' ? <p>Baseline runs apply known fixes. Only model runs measure AI repairs.</p> :
        !health?.model_configured ? <p>Configure OpenAI or Anthropic credentials and Docker in the backend to run this evaluation.</p> :
        <label className="approval"><input type="checkbox" checked={cost} onChange={e => setCost(e.target.checked)}/>
          Run all three tasks with {health.model_name}. This sends sample code and test output to {health.provider === 'openai' ? 'OpenAI' : 'Anthropic'} and may incur charges.</label>}
      {error && <p className="p0-error" role="alert">{error} <button onClick={() => {setError(''); setRevision(n => n+1);}}>Refresh</button></p>}
    </section>
    {!batches.length && !loading && !error && <div className="empty-state compact"><h3>No evaluations yet</h3>
      <p>Run the offline baseline to check the verification process.</p></div>}
    {batches.map(batch => <section key={batch.id} className="info-card eval-card">
      <div className="eval-heading">
        <div><h2>{batch.mode === 'demo' ? 'Offline baseline' : batch.model}</h2>
          <p>{new Date(batch.created_at).toLocaleString()} · {batch.complete ? 'Completed' : batch.finished + ' of ' + batch.total + ' finished'}</p></div>
        <a className="text-button" href={'/api/evaluations/' + batch.id} download={'evaluation-' + batch.id + '.json'}>
          <Download size={15}/> Report</a>
      </div>
      <dl className="eval-stats">
        <div><dt>Verified</dt><dd>{batch.verified} / {batch.total}</dd></div>
        <div><dt>Failed holdout</dt><dd>{batch.visible_only}</dd></div>
        <div><dt>P95 duration</dt><dd>{batch.p95_seconds === null ? '—' : batch.p95_seconds + 's'}</dd></div>
        <div><dt>Tokens in / out</dt><dd>{batch.input_tokens === null ? '—' : batch.input_tokens + ' / ' + batch.output_tokens}</dd></div>
      </dl>
      {batch.results.map(row => <button key={row.investigation_id} onClick={() => onInspect(row.investigation_id)} className="eval-row">
        <strong>{row.scenario}</strong>
        <span>{row.duration_seconds ? row.duration_seconds + 's' : '—'}</span>
        <span className={'status-badge ' + row.status}>{row.heldout === 0 ? 'Holdout failed' : row.status === 'succeeded' ? 'Verified' : row.status}</span>
        <ArrowUpRight size={16} />
      </button>)}
    </section>)}
  </>;
}
