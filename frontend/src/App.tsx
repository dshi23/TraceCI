import { PatchReview } from './PatchReview';
import { useTrace } from './useTrace';
import { Evaluations } from './Evaluations';
import { GitHub } from './GitHub';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Activity, ArrowDown, ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, Check, CheckCheck, ChevronDown, ChevronRight, Circle, CircleCheck, CircleDashed, Clock3, Code2, Copy, ExternalLink, FileCode2, FlaskConical, FolderGit2, GitBranch, GitCommitHorizontal, LayoutDashboard, LoaderCircle, Play, Plus, Radio, RefreshCw, Search, Settings2, ShieldCheck, Sparkles, Square, Terminal, Workflow, X, XCircle, Zap } from 'lucide-react';
import { api, providerLabel } from './api';
import type { Health, Investigation, Mode, RunEvent, Scenario, Status } from './api';

type Page = 'eval' | 'github' | 'overview' | 'investigations' | 'guide' | 'settings';
type Tab = 'activity' | 'patch' | 'tests';
const names: Record<Status, string> = { queued: 'Queued', running: 'Investigating', succeeded: 'Verified', failed: 'Needs attention', cancelled: 'Cancelled' };
const modeLabel = (run: Investigation) => run.source === 'evaluation' ? (run.mode === 'model' ? 'AI eval' : 'Baseline eval') : run.phase === 'blocked' ? 'GitHub event' : run.source === 'github' ? 'GitHub repair' : run.mode === 'model' ? 'Model agent' : 'Offline demo';
const active = (run: Investigation) => run.status === 'queued' || run.status === 'running';
const date = (value: string) => new Date(value).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
function elapsed(run?: Investigation) {
  if (!run) return '—';
  const seconds = active(run) ? Math.max(0, (Date.now() - new Date(run.created_at).getTime()) / 1000) : run.metrics?.duration_seconds ?? Math.max(0, (new Date(run.updated_at).getTime() - new Date(run.created_at).getTime()) / 1000);
  return seconds < 60 ? `${seconds.toFixed(1)}s` : `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
}
function StatusIcon({ status, size = 15 }: { status: Status; size?: number }) {
  if (status === 'running') return <LoaderCircle size={size} className="spin" />;
  if (status === 'succeeded') return <CircleCheck size={size} />;
  if (status === 'failed') return <XCircle size={size} />;
  if (status === 'cancelled') return <Square size={size} />;
  return <Clock3 size={size} />;
}
function Badge({ run }: { run: Investigation }) {
  return <span className={`status-badge ${run.status}`}><StatusIcon status={run.status} />{run.phase === 'blocked' ? 'Blocked' : names[run.status]}</span>;
}

export default function App({ login }: { login: string | null }) {
  const [incoming, setIncoming] = useState<Investigation | null>(null);
  const [page, setPage] = useState<Page>('overview');
  const [health, setHealth] = useState<Health | null>(null);
  const [runs, setRuns] = useState<Investigation[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [modal, setModal] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<Tab>('activity');
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const [toast, setToast] = useState('');
  const [busy, setBusy] = useState(false);
  const closeModal = useCallback(() => setModal(false), []);
  const selectedRef = useRef(selectedId);
  selectedRef.current = selectedId;

  const refresh = useCallback(async () => {
    try {
      const [nextHealth, nextRuns, nextScenarios] = await Promise.all([
        api<Health>('/health'), api<Investigation[]>('/investigations'), api<Scenario[]>('/scenarios'),
      ]);
      setHealth(nextHealth); setRuns(nextRuns); setScenarios(nextScenarios); setError('');
      if (!selectedRef.current && nextRuns.length) setSelectedId(nextRuns[0].id);
    } catch (e) { setError(e instanceof Error ? e.message : 'Unable to connect to the API'); setHealth(null); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void refresh(); const timer = setInterval(() => void refresh(), 2500); return () => clearInterval(timer); }, [refresh]);
  const { detail, setDetail, connection } = useTrace(selectedId, refresh, setToast);
  const listedReview = runs.find(run => run.id === selectedId)?.review_status;
  useEffect(() => {
    if (detail?.review_status !== 'pending' || !listedReview || listedReview === 'pending') return;
    let stale = false;
    void api<Investigation>(`/investigations/${detail.id}`).then(run => {
      if (!stale) setDetail(run);
    }).catch(() => setToast('Unable to refresh the review.'));
    return () => { stale = true; };
  }, [listedReview, detail?.id, detail?.review_status, setDetail]);
  useEffect(() => { if (!toast) return; const timer = setTimeout(() => setToast(''), 4500); return () => clearTimeout(timer); }, [toast]);

  const select = (run: Investigation) => { setSelectedId(run.id); setTab('activity'); };
  const launch = async (scenario: string, mode: Mode) => {
    setBusy(true);
    try {
      const run = await api<Investigation>('/investigations', { method: 'POST', body: JSON.stringify({ scenario, mode }) });
      setSelectedId(run.id); setDetail(run); setFilter('all'); setQuery(''); setModal(false); setPage('investigations'); setTab('activity'); await refresh();
    } catch (e) { setToast(e instanceof Error ? e.message : 'Unable to start investigation'); }
    finally { setBusy(false); }
  };
  const action = async (kind: 'cancel' | 'retry') => {
    if (!detail) return;
    setBusy(true);
    try {
      const run = await api<Investigation>(`/investigations/${detail.id}/${kind}`, { method: 'POST' });
      if (kind === 'retry') { setFilter('all'); setQuery(''); }
      setSelectedId(run.id); setDetail(run); setTab('activity'); await refresh();
    } catch (e) { setToast(e instanceof Error ? e.message : 'Action failed'); }
    finally { setBusy(false); }
  };
  const copy = async (value: string) => {
    try { await navigator.clipboard.writeText(value); setToast('Copied to clipboard'); }
    catch { setToast('Clipboard access is unavailable. Select and copy the text instead.'); }
  };
  const verified = runs.filter(r => r.status === 'succeeded').length;
  const inProgress = runs.filter(active).length;
  const completed = runs.filter(r => r.status === 'succeeded' || r.status === 'failed');
  const durations = completed.map(r => r.metrics?.duration_seconds).filter((x): x is number => typeof x === 'number');
  const average = durations.length ? `${(durations.reduce((a, b) => a + b, 0) / durations.length).toFixed(1)}s` : '—';
  const visibleRuns = runs.filter(r => (filter === 'all' || r.status === filter || r.review_status === filter) && `${r.title} ${r.repository} ${r.commit_sha} ${r.id}`.toLowerCase().includes(query.toLowerCase()));

  return <div className="app-shell">
    <aside className="sidebar">
      <a className="brand" href="#" onClick={e => { e.preventDefault(); setPage('overview'); }} aria-label="TraceCI overview"><span className="brand-icon"><Activity size={25} strokeWidth={2.5} /></span><span>trace<span className="brand-ci">ci</span><span className="brand-dot">.</span></span></a>
      <div className="workspace-switch"><span className="workspace-avatar">W</span><div><strong>{login || 'My workspace'}</strong><span>{login ? 'GitHub account' : 'Local development'}</span></div><ChevronDown size={14} /></div>
      <div className="nav-label">WORKSPACE</div>
      <nav aria-label="Main navigation">
        <Nav active={page === 'overview'} icon={<LayoutDashboard size={18} />} onClick={() => setPage('overview')}>Overview</Nav>
        <Nav active={page === 'investigations'} icon={<Workflow size={18} />} onClick={() => setPage('investigations')}>Investigations <span className="nav-count">{runs.length}</span></Nav>
        <Nav active={page === 'github'} icon={<FolderGit2 size={18} />} onClick={() => {setIncoming(null); setPage('github');}}>GitHub</Nav>
        <Nav active={page === 'eval'} icon={<FlaskConical size={18} />} onClick={() => setPage('eval')}>Evaluations</Nav>
        <Nav active={page === 'guide'} icon={<BookOpen size={18} />} onClick={() => setPage('guide')}>How it works</Nav>
        <Nav active={page === 'settings'} icon={<Settings2 size={18} />} onClick={() => setPage('settings')}>Configuration</Nav>
      </nav>
      <div className="sidebar-note"><div className="sidebar-note-icon"><Terminal size={18} /></div><strong>Your next green build.</strong><p>Trace the failure. Inspect the evidence. Review the fix.</p><button onClick={() => setPage('guide')}>Explore the workflow <ArrowUpRight size={14} /></button></div>
      <div className="sidebar-footer"><span className={`connection-dot ${health?.worker_alive ? 'connected' : ''}`} /><div><strong>{health ? health.worker_alive ? 'Worker connected' : 'Worker stopped' : loading ? 'Connecting…' : 'API disconnected'}</strong><span>TraceCI / {health?.queue === 'redis' ? 'Redis queue' : 'local instance'}</span></div><span className="version">v0.2</span></div>
    </aside>

    <div className="main-shell">
      <header className="topbar"><div className="breadcrumb"><span>Workspace</span><ChevronRight size={13} /><strong>{({ eval: 'Evaluations', github: 'GitHub', overview: 'Overview', investigations: 'Investigations', guide: 'How it works', settings: 'Configuration' })[page]}</strong></div><div className="topbar-right"><span className="local-chip"><span />LOCAL ENVIRONMENT</span>{login ? <button className="session-exit" onClick={async () => {
        try { await api('/auth/logout', { method: 'POST' }); location.replace('/'); }
        catch { setToast('Could not sign out. Try again.'); }
      }}>@{login} · Sign out</button> : <span className="user-avatar">TC</span>}</div></header>
      <main>
        {error && <div className="error-banner" role="alert"><XCircle size={17} /><span>Cannot reach the API. {error}. Start the backend on port 8000.</span><button onClick={() => void refresh()}>Reconnect <RefreshCw size={13} /></button></div>}
        {(page === 'overview' || page === 'investigations') && <>
          <div className="page-heading"><div><div className="eyebrow">BUILD CONFIDENCE</div><h1>{page === 'overview' ? 'Every failure leaves a trace.' : 'Investigations'}</h1><p>{page === 'overview' ? 'Turn failed builds into evidence-backed, test-verified patches.' : 'Follow every investigation from the first failure to the verified fix.'}</p></div><button className="button primary" disabled={!health} onClick={() => setModal(true)}><Plus size={17} />New investigation</button></div>
          {page === 'overview' && <>
            <section className="intro-banner"><div className="intro-copy"><div className="banner-eyebrow"><Sparkles size={14} />YOUR FIRST INVESTIGATION STARTS HERE</div><h2>A red build. A clear way forward.</h2><p>Run a real failing test, follow the investigation, and review a verified patch. No API key needed for the demo.</p><button className="button ink" onClick={() => void launch('discount', 'demo')} disabled={!health || busy}>{busy ? <LoaderCircle size={15} className="spin" /> : <Play size={14} fill="currentColor" />}Run demo investigation<ArrowRight size={15} /></button></div><div className="flow-illustration" aria-hidden="true"><div className="flow-grid" /><div className="flow-node failure"><X size={18} /><span>BUILD FAILED</span></div><div className="flow-connect"><span /><span /></div><div className="flow-node agent"><Activity size={24} /><span>TRACE</span></div><div className="flow-connect second"><span /><span /></div><div className="flow-node success"><CheckCheck size={19} /><span>PATCH VERIFIED</span></div><span className="flow-caption">reproduce → investigate → verify</span></div></section>
            <section className="stats-grid" aria-label="Investigation metrics"><Stat icon={<Workflow size={17} />} label="Total investigations" value={String(runs.length)} note="Latest 100 recorded runs" /><Stat icon={<CircleCheck size={17} />} label="Verified patches" value={String(verified)} note="Passing the complete fixture suite" green /><Stat icon={<Radio size={17} />} label="In progress" value={String(inProgress)} note={inProgress ? 'Worker is investigating' : 'Ready for your next run'} /><Stat icon={<Clock3 size={17} />} label="Avg. completed duration" value={average} note="Measured across completed runs" /></section>
          </>}
          <section className="investigations-section">
            <div className="section-heading"><h2>{page === 'overview' ? 'Recent investigations' : 'All investigations'} <span>{runs.length}</span></h2><div className="section-tools"><span className="live-label"><span />LIVE UPDATES</span><button className="icon-button" aria-label="Refresh investigations" onClick={() => void refresh()}><RefreshCw size={15} /></button></div></div>
            <div className="filterbar"><div className="search-field"><Search size={15} /><input aria-label="Search investigations" placeholder="Search investigations…" value={query} onChange={e => setQuery(e.target.value)} />{query && <button aria-label="Clear search" onClick={() => setQuery('')}><X size={13} /></button>}</div><select aria-label="Filter by status" value={filter} onChange={e => setFilter(e.target.value)}><option value="all">All statuses</option><option value="running">Investigating</option><option value="queued">Queued</option><option value="succeeded">Verified</option><option value="pending">Awaiting review</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="failed">Needs attention</option><option value="cancelled">Cancelled</option></select></div>
            {loading ? <div className="empty-state"><LoaderCircle className="spin" size={28} /><h3>Connecting to your workspace</h3><p>Loading investigations and worker status.</p></div> : !runs.length ? <div className="empty-state"><div className="empty-art"><span /><Workflow size={29} /><span /></div><h3>Your next green build starts here.</h3><p>Launch a demo to watch TraceCI reproduce a bug,<br />find the cause, and verify the fix against real tests.</p><button className="button secondary" disabled={!health || busy} onClick={() => setModal(true)}><Plus size={15} />Start an investigation</button><div className="empty-footnote"><ShieldCheck size={13} />Bundled fixtures · Local execution · No credentials required</div></div> : !visibleRuns.length ? <div className="empty-state compact"><Search size={25} /><h3>No matching investigations</h3><p>Try another search or status filter.</p><button className="text-button" onClick={() => { setQuery(''); setFilter('all'); }}>Clear filters</button></div> : <div className="investigation-layout">
              <div className="run-list" aria-label="Investigations">{visibleRuns.map(run => <button key={run.id} className={`run-item ${selectedId === run.id ? 'selected' : ''}`} onClick={() => select(run)}><div className="run-top"><span className={`run-status-icon ${run.status}`}><StatusIcon status={run.status} size={17} /></span><span className="run-title">{run.title || 'CI investigation'}</span><ChevronRight size={14} /></div><div className="run-repo"><FolderGit2 size={13} />{run.repository || 'Bundled fixture'}</div><div className="run-bottom"><Badge run={run} /><span>{date(run.created_at)}</span></div><div className="run-identifiers"><GitCommitHorizontal size={12} />{run.commit_sha?.slice(0, 7) || 'fixture'}<span>·</span>{modeLabel(run)}{run.review_status && <span className={`review-mark ${run.review_status}`}>{{pending: 'Awaiting review', approved: 'Approved', rejected: 'Rejected'}[run.review_status]}</span>}</div></button>)}</div>
              <div className="run-detail">{detail && detail.id === selectedId ? <>
                <div className="detail-heading"><div className="detail-overline"><span>INVESTIGATION</span><code>#{String(detail.id).slice(0, 8)}</code></div><div className="detail-title-row"><h3>{detail.title || 'CI investigation'}</h3><Badge run={detail} /></div><div className="detail-meta"><span><GitBranch size={13} />{detail.branch || 'demo'}</span><button title="Copy commit SHA" onClick={() => void copy(detail.commit_sha || '')}><GitCommitHorizontal size={13} /><code>{detail.commit_sha?.slice(0, 7) || 'fixture'}</code><Copy size={11} /></button><span><Clock3 size={13} />{elapsed(detail)}</span><span className="mode-label">{modeLabel(detail)}</span></div></div>
                <div className="detail-tabs" role="tablist" aria-label="Investigation details"><button role="tab" aria-selected={tab === 'activity'} className={tab === 'activity' ? 'active' : ''} onClick={() => setTab('activity')}><Activity size={14} />Activity<span>{detail.events?.length ?? 0}</span></button><button role="tab" aria-selected={tab === 'patch'} className={tab === 'patch' ? 'active' : ''} onClick={() => setTab('patch')}><FileCode2 size={14} />Patch{detail.review_status === 'pending' && <span className="tiny-dot" />}</button><button role="tab" aria-selected={tab === 'tests'} className={tab === 'tests' ? 'active' : ''} onClick={() => setTab('tests')}><FlaskConical size={14} />Test output</button></div>
                <div className="tab-panel" role="tabpanel">
                  {tab === 'activity' && <>{detail.diagnosis && <div className={`diagnosis ${detail.status === 'failed' ? 'attention' : ''}`}><div><Sparkles size={16} /><strong>{detail.status === 'succeeded' ? 'Root cause identified' : 'Investigation findings'}</strong></div><p>{detail.diagnosis}</p>{detail.status === 'succeeded' && <span><ShieldCheck size={12} />The recorded tests passed. See Patch for the review decision.</span>}</div>}{detail.error && <div className="inline-error"><XCircle size={16} /><p>{detail.error}</p></div>}<div className="timeline">{detail.events?.length ? detail.events.map((event, index) => <Event key={event.id || index} event={event} last={index === (detail.events?.length ?? 0) - 1} />) : <div className="waiting"><Clock3 size={18} /><p>Waiting for the worker to pick up this investigation.</p></div>}{active(detail) && <div className="timeline-working"><LoaderCircle size={16} className="spin" /><span>{connection} · {detail.phase ? detail.phase.replaceAll('_', ' ') : 'Investigation in progress'}<span className="ellipsis">…</span></span></div>}</div></>}
                  {tab === 'patch' && (detail.patch ? <PatchReview key={detail.id} run={detail} copy={copy} onUpdate={updated => {
                    if (selectedRef.current === updated.id) setDetail(updated);
                    void refresh();
                  }} /> : <TabEmpty icon={<FileCode2 size={27} />} title="No patch yet" text={active(detail) ? 'The worker is still investigating. A patch will appear here if a repair is found.' : 'This investigation has no proposed patch. Check the activity log for details.'} />)}
                  {tab === 'tests' && <div className="test-panels"><TestOutput title="Before patch" text={detail.tests_before} kind="before" /><TestOutput title="After patch" text={detail.tests_after} kind="after" /></div>}
                </div>
                <div className="detail-footer"><span><ShieldCheck size={13} />{detail.phase === 'blocked' ? 'GitHub event · Pending review' : detail.review_status ? {pending: 'Verified · Awaiting review', approved: 'Approved for download', rejected: 'Rejected · Download blocked'}[detail.review_status] : detail.mode === 'demo' ? 'Trusted local fixture · Deterministic demo repair' : 'Model-generated repair · Review required'}</span>{active(detail) ? <button className="button small secondary" disabled={busy} onClick={() => void action('cancel')}><Square size={12} />Cancel run</button> : detail.source === 'evaluation' ? <button className="button small secondary" onClick={() => setPage('eval')}>Evaluations</button> : detail.source === 'github' ? <button className="button small secondary" onClick={() => {setIncoming(detail);setPage('github');}}><FolderGit2 size={12} />Inspect on GitHub tab</button> : <button className="button small secondary" disabled={busy} onClick={() => void action('retry')}><RefreshCw size={12} />Run again</button>}</div>
              </> : <div className="empty-state compact"><LoaderCircle size={25} className="spin" /><p>Loading investigation…</p></div>}</div>
            </div>}
          </section>
          <div className="page-footnote"><span><ShieldCheck size={13} />Every result is backed by an execution trace.</span><button onClick={() => setPage('guide')}>Understand the workflow <ArrowUpRight size={13} /></button></div>
        </>}
        {page === 'github' && <GitHub incoming={incoming} health={health} onStart={item => {
          setSelectedId(item.id); setDetail(item); setPage('investigations'); setTab('activity');
          setFilter('all'); setQuery(''); void refresh();
        }} />}
        {page === 'eval' && <Evaluations health={health} onInspect={id => {
          setSelectedId(id); setPage('investigations'); setTab('tests'); setQuery(''); setFilter('all'); void refresh();
        }} />}
        {page === 'guide' && <Guide onStart={() => setModal(true)} disabled={!health} />}
        {page === 'settings' && <Configuration health={health} />}
      </main>
      <footer className="app-footer"><span>TraceCI<span className="footer-dot">·</span>Less guesswork. More green builds.</span><span>Built for developers, with evidence.</span></footer>
    </div>
    {modal && <NewRun scenarios={scenarios} health={health} busy={busy} onClose={closeModal} onLaunch={(scenario, mode) => void launch(scenario, mode)} />}
    {toast && <div className="toast" role="status"><CircleCheck size={17} /><span>{toast}</span><button aria-label="Dismiss notification" onClick={() => setToast('')}><X size={14} /></button></div>}
  </div>;
}

function Nav({ active: selected, icon, children, onClick }: { active: boolean; icon: ReactNode; children: ReactNode; onClick: () => void }) { return <button className={`nav-item ${selected ? 'active' : ''}`} onClick={onClick}>{icon}<span>{children}</span>{selected && <span className="nav-active-dot" />}</button>; }
function Stat({ icon, label, value, note, green }: { icon: ReactNode; label: string; value: string; note: string; green?: boolean }) { return <div className={`stat-card ${green ? 'green' : ''}`}><div className="stat-label">{label}{icon}</div><strong>{value}</strong><p>{note}</p></div>; }
function Event({ event, last }: { event: RunEvent; last: boolean }) {
  const failed = /error|fail/.test(event.kind);
  const tool = /tool/.test(event.kind);
  return <div className={`timeline-event ${failed ? 'error' : ''} ${last ? 'last' : ''}`}><span className="timeline-icon">{failed ? <X size={12} /> : tool ? <Terminal size={12} /> : <Check size={12} />}</span><div className="event-body"><div className="event-header"><strong>{event.title}</strong><time>{new Date(event.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</time></div>{event.detail && <details className="event-details"><summary>{tool ? 'Tool output' : 'View details'}<ChevronDown size={12} /></summary><pre>{event.detail}</pre></details>}</div></div>;
}
function TabEmpty({ icon, title, text }: { icon: ReactNode; title: string; text: string }) { return <div className="empty-state compact">{icon}<h3>{title}</h3><p>{text}</p></div>; }
function TestOutput({ title, text, kind }: { title: string; text?: string; kind: string }) { return <section className="test-output"><div><span className={`terminal-dot ${kind}`} /><strong>{title}</strong><Terminal size={14} /></div><pre>{text || 'No test output recorded yet.'}</pre></section>; }

function NewRun({ scenarios, health, busy, onClose, onLaunch }: { scenarios: Scenario[]; health: Health | null; busy: boolean; onClose: () => void; onLaunch: (scenario: string, mode: Mode) => void }) {
  const [scenario, setScenario] = useState(scenarios[0]?.id || 'discount');
  const [mode, setMode] = useState<Mode>('demo');
  const closeRef = useRef<HTMLButtonElement>(null);
  const modalRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null; closeRef.current?.focus();
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) onClose();
      if (event.key !== 'Tab') return;
      const elements = modalRef.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input, select, [tabindex="0"]');
      if (!elements?.length) return;
      const first = elements[0], last = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', key); const overflow = document.body.style.overflow; document.body.style.overflow = 'hidden';
    return () => { document.removeEventListener('keydown', key); document.body.style.overflow = overflow; previous?.focus(); };
  }, [onClose, busy]);
  return <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !busy) onClose(); }}><div className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title" ref={modalRef}><div className="modal-top"><span className="modal-icon"><Workflow size={22} /></span><button className="icon-button" aria-label="Close dialog" onClick={onClose} disabled={busy} ref={closeRef}><X size={19} /></button></div><div className="eyebrow">FOLLOW THE EVIDENCE</div><h2 id="modal-title">New investigation</h2><p className="modal-description">Choose a failing build. Watch the worker reproduce, repair, and verify it.</p><label className="field-label" htmlFor="scenario">Failing build</label><div className="scenario-options">{scenarios.map(item => <label className={`scenario-option ${scenario === item.id ? 'chosen' : ''}`} key={item.id}><input type="radio" id={item.id === scenarios[0]?.id ? 'scenario' : undefined} name="scenario" checked={scenario === item.id} onChange={() => setScenario(item.id)} /><div><strong>{item.name}</strong><p>{item.description}</p></div><FileCode2 size={18} /></label>)}</div><label className="field-label" htmlFor="mode">Investigation mode</label><select id="mode" className="mode-select" value={mode} onChange={e => setMode(e.target.value as Mode)}><option value="demo">Offline demo — no API key needed</option><option value="model" disabled={!health?.model_configured}>Model agent{!health?.model_configured ? ' — configure key, model, and Docker first' : ' — ' + health.model_name}</option></select><div className="modal-notice"><ShieldCheck size={16} /><p>{mode === 'demo' ? 'Runs real tests on a trusted bundled fixture. The repair is deterministic, not AI-generated. Nothing is pushed to GitHub.' : 'The model uses bounded diagnostic tools on a bundled fixture. Model calls use your configured API key and may incur provider charges.'}</p></div><div className="modal-actions"><button className="button secondary" onClick={onClose} disabled={busy}>Cancel</button><button className="button primary" disabled={busy || !health || !scenarios.length} onClick={() => onLaunch(scenario, mode)}>{busy ? <LoaderCircle size={16} className="spin" /> : <Play size={14} fill="currentColor" />}{busy ? 'Starting…' : 'Start investigation'}</button></div></div></div>;
}

function Guide({ onStart, disabled }: { onStart: () => void; disabled: boolean }) {
  const steps = [
    { icon: <FolderGit2 size={22} />, title: 'Capture the failure', text: 'Choose a bundled Python task or inspect a public GitHub Actions failure. Review the module and tests at the pinned commit before approving a repair.' },
    { icon: <Terminal size={22} />, title: 'Reproduce and investigate', text: 'The worker runs the failing test and records actual output. In model mode, the agent inspects files and runs bounded diagnostic tools to identify the cause.' },
    { icon: <Code2 size={22} />, title: 'Prepare a focused patch', text: 'Offline demos use a known fix. A model can propose an edit to the selected module in a temporary workspace. The original tests stay unchanged.' },
    { icon: <FlaskConical size={22} />, title: 'Verify, then review', text: 'The worker reruns the tests. Evaluations add separate edge cases after the last edit. Inspect the execution trace, compare before and after output, and approve or reject the patch. Approval unlocks download.' },
  ];
  return <><div className="page-heading"><div><div className="eyebrow">THE WORKFLOW</div><h1>From failure to a verified fix.</h1><p>Four steps. A complete execution trace. You stay in control.</p></div><button className="button primary" disabled={disabled} onClick={onStart}><Play size={15} />Try an investigation</button></div><section className="guide-steps">{steps.map((step, i) => <article key={step.title}><span className="step-number">0{i + 1}</span><div className="step-icon">{step.icon}</div><h2>{step.title}</h2><p>{step.text}</p>{i < 3 && <ArrowRight className="step-arrow" size={19} />}</article>)}</section><div className="guide-columns"><section className="info-card"><div className="info-heading"><Sparkles size={19} /><h2>Two modes, clearly separated.</h2></div><h3>Offline demo</h3><p>Real failing tests, real patches, and real verification. Repair logic is deterministic so the project works without a model account.</p><h3>Model agent</h3><p>A configured model selects diagnostic tools, inspects evidence, and proposes a repair. An unsuccessful investigation remains visible as a failure.</p></section><section className="info-card"><div className="info-heading"><ShieldCheck size={19} /><h2>Designed for review.</h2></div><p>Verified means the recorded test suite passed after the patch. It does not establish complete business correctness or guarantee a production-safe change.</p><ul><li>Every diagnostic step is recorded.</li><li>Jobs persist across API restarts.</li><li>Cancel an active investigation at any time.</li><li>Changes are never automatically pushed or merged.</li></ul></section></div></>;
}
function Configuration({ health }: { health: Health | null }) {
  return <><div className="page-heading"><div><div className="eyebrow">LOCAL INSTANCE</div><h1>Your investigation workspace.</h1><p>Runtime status and the configuration behind your local worker.</p></div></div><div className="settings-grid"><section className="info-card"><div className="info-heading"><Activity size={19} /><h2>Runtime status</h2></div><dl className="settings-list"><div><dt>API connection</dt><dd className={health ? 'text-green' : ''}>{health ? 'Connected' : 'Disconnected'}</dd></div><div><dt>Execution mode</dt><dd>{health?.execution_mode || 'Unavailable'}</dd></div><div><dt>Database</dt><dd>{!health ? 'Unavailable' : health.database === 'postgresql' ? 'PostgreSQL' : 'SQLite'}</dd></div><div><dt>Task queue</dt><dd>{!health ? 'Unavailable' : health.queue === 'redis' ? 'Redis · external worker' : 'Embedded worker'}</dd></div><div><dt>Provider</dt><dd>{providerLabel(health)}</dd></div><div><dt>Model configuration</dt><dd>{health?.model_configured ? health.model_name : 'Not configured'}</dd></div><div><dt>Execution logs</dt><dd>Server-sent events</dd></div><div><dt>Overview refresh</dt><dd>Every 2.5 seconds</dd></div></dl></section><section className="info-card"><div className="info-heading"><Settings2 size={19} /><h2>Enable model investigations</h2></div><p>Set DeepSeek, OpenAI or Anthropic credentials in your backend environment, start Docker, and pull the configured image before restarting the API. Secrets stay on the server.</p><pre className="config-code">TRACE_PROVIDER={health?.provider || 'deepseek'}<br />{(health?.provider || 'deepseek').toUpperCase()}_API_KEY=your-key<br />{(health?.provider || 'deepseek').toUpperCase()}_MODEL={health?.model_name || 'your-model-id'}<br /><br />docker pull python:3.12-slim</pre><p className="small-copy">See the project README for supported settings, GitHub webhook setup, and execution limits. Configuration is intentionally managed outside the browser.</p></section><section className="info-card wide"><div className="info-heading"><FolderGit2 size={19} /><h2>GitHub integration</h2></div><p>Signed failure notifications wait for your review at <code>/api/webhooks/github</code>. For sign-in, set GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET and GITHUB_OWNER_ID together. For event intake, set GITHUB_WEBHOOK_SECRET on the server and in GitHub. Use the GitHub tab to inspect public workflows, failed steps and commit metadata.</p><div className="muted-callout"><ShieldCheck size={17} /><span>Demo mode runs trusted local fixtures. Model mode requires Docker and a locally available image. A GitHub repair requires a trusted repository on the server allowlist and explicit approval of the selected files.</span></div></section></div></>;
}
