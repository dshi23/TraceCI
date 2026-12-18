import { useEffect, useState } from 'react';
import { Github, Workflow } from 'lucide-react';
import { api } from './api';
import App from './App';

export default function Session() {
  const [user, setUser] = useState<{enabled: boolean; login: string | null}>();
  const [error, setError] = useState('');
  useEffect(() => {
    api<{enabled: boolean; login: string | null}>('/auth/session')
      .then(setUser).catch(() => setError('Unable to connect to TraceCI.'));
  }, []);
  if (user && (!user.enabled || user.login)) return <App login={user.login} />;
  const problem = new URLSearchParams(window.location.search).get('auth');
  const reason = problem === 'denied' ? 'This GitHub account does not own the workspace.'
    : problem === 'expired' ? 'Sign-in expired or was cancelled. Please try again.'
    : problem ? 'GitHub sign-in failed. Check your OAuth settings.' : '';
  return <main className="login-page">
    <section className="login-card">
      <div className="brand-icon"><Workflow size={24}/></div>
      <div className="eyebrow">TRACECI / PRIVATE WORKSPACE</div>
      <h1>Sign in to TraceCI</h1>
      <p>Review failing builds, inspect patches and compare test results.</p>
      {(reason || error) && <p role="alert">{reason || error}</p>}
      {user ? <a href="/api/auth/login" className="button primary"><Github size={17}/>Continue with GitHub</a>
        : error ? <button className="button secondary" onClick={() => location.reload()}>Reconnect</button> : <p>Checking session…</p>}
    </section>
  </main>;
}
