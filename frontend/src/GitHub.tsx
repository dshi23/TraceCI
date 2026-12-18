import { useState } from 'react';
import { AlertCircle, ArrowUpRight, CheckCircle2, FolderGit2, GitBranch, Github, Search } from 'lucide-react';
import { api } from './api';
import type { Investigation } from './api';

type Run = {
  id: number; sha: string; title: string; branch: string; conclusion: string; attempt: number; created: string;
};
type Details = {
  run: Run; jobs: { id: number; name: string; steps: string[] }[];
  warning: string; log: string; files: string[];
};

export function GitHub({ incoming }: { incoming: Investigation | null }) {
  const [input, setInput] = useState(incoming?.repository || localStorage.getItem('traceci.repo') || '');
  const [repo, setRepo] = useState('');
  const [runs, setRuns] = useState<Run[]>([]);
  const [inspection, setInspection] = useState<Details>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function load(name: string, id?: number) {
    setError(''); setBusy(true); setInspection(undefined);
    try {
      const params = '?repo=' + encodeURIComponent(name);
      if (id) {
        setInspection(await api<Details>('/github/runs/' + id + params));
        if (repo !== name) setRuns([]);
      } else {
        setRuns(await api<Run[]>('/github/runs' + params));
      }
      setRepo(name);
      localStorage.setItem('traceci.repo', name);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <>
    <div className="page-heading"><div><div className="eyebrow">GITHUB ACTIONS</div>
      <h1>Repository checks</h1><p>Inspect a failed run at the exact commit that triggered it.</p>
    </div></div>
    <section className="info-card source-connect">
      <div className="info-heading"><Github size={20}/><h2>Public repository</h2></div>
      <form className="repo-form" onSubmit={e => {e.preventDefault(); void load(input.trim());}}>
        <input aria-label="Repository" value={input} required placeholder="owner/repository" disabled={busy}
          onChange={e => setInput(e.target.value)} />
        <button className="button primary" disabled={busy}><Search size={16}/> {busy ? 'Loading…' : 'Find workflows'}</button>
      </form>
      {incoming && input === incoming.repository && /^\d+$/.test(incoming.scenario) &&
        <button className="text-button incoming" disabled={busy} onClick={() => void load(input, Number(incoming.scenario))}>
          Inspect webhook run #{incoming.scenario} <ArrowUpRight size={15}/></button>}
      {error && <p role="alert" className="p0-error">{error}</p>}
    </section>
    {repo && <div className="repo-grid">
      <section className="info-card">
        <div className="info-heading"><FolderGit2 size={19}/><h2>{repo}</h2></div>
        <p>Latest 30 completed runs · select a failure to inspect</p>
        <div className="gh-runs">{runs.map(run => {
          const failed = ['failure','timed_out'].includes(run.conclusion);
          return <button key={run.id} disabled={!failed || busy} aria-pressed={inspection?.run.id === run.id}
            className="gh-run" onClick={() => void load(repo, run.id)}>
            {failed ? <AlertCircle color="#bb522d" size={17}/> : <CheckCircle2 size={17}/>}
            <span><strong>{run.title}</strong><small>{run.conclusion} · {run.sha.slice(0,7)} · {new Date(run.created).toLocaleDateString()}</small></span>
          </button>;
        })}</div>
        {!runs.length && <p>{inspection ? 'Use Find workflows to list other runs.' : 'No completed workflows found.'}</p>}
      </section>
      <section className="info-card">
        {!inspection ? <div className="empty-state compact"><GitBranch/><h3>Failure details</h3><p>Select a failed run to see its jobs, logs and Python files.</p></div> :
          <div className="p0-detail">
            <a target="_blank" rel="noreferrer" className="text-button" href={'https://github.com/' + repo + '/actions/runs/' + inspection.run.id}>
              Run #{inspection.run.id} · attempt {inspection.run.attempt}<ArrowUpRight size={15}/></a>
            <h2>{inspection.run.title}</h2>
            <p>{inspection.run.branch} · {inspection.run.sha.slice(0, 12)}</p>
            {inspection.jobs.map(job => <div className="gh-job" key={job.id}><strong>{job.name}</strong><p>{job.steps.join(' / ') || 'Failed job'}</p></div>)}
            {inspection.warning && <p>{inspection.warning}</p>}
            {inspection.log && <details><summary>First failure log · last 12,000 characters</summary><pre className="config-code">{inspection.log}</pre></details>}
            <p>{inspection.files.length} Python files available at this commit.</p>
          </div>}
      </section>
    </div>}
  </>;
}
