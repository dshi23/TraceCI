import { useRef, useState } from 'react';
import { Check, Copy, Download, FileCode2, ShieldCheck, X } from 'lucide-react';
import { api } from './api';
import type { Decision, Investigation } from './api';

type Props = {
  run: Investigation;
  copy: (value: string) => Promise<void>;
  onUpdate: (run: Investigation) => void;
};

function diffClass(line: string) {
  if (line.startsWith('+++') || line.startsWith('---')) return 'diff-file';
  if (line.startsWith('+')) return 'diff-added';
  if (line.startsWith('-')) return 'diff-removed';
  if (line.startsWith('@@')) return 'diff-hunk';
  return '';
}

export function PatchReview({ run, copy, onUpdate }: Props) {
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const note = useRef<HTMLTextAreaElement>(null);
  const path = `/investigations/${run.id}`;
  const review = run.review;
  const approved = review?.decision === 'approved' && review.sha256 === run.patch_sha256;

  async function submit(decision: Decision) {
    if (busy) return;
    if (decision === 'rejected' && !comment.trim()) {
      setError('Add a note explaining what needs to change.');
      note.current?.focus();
      return;
    }
    setError('');
    setBusy(true);
    try {
      const updated = await api<Investigation>(path + '/review', {
        method: 'POST',
        body: JSON.stringify({ decision, sha256: run.patch_sha256, comment: comment.trim() }),
      });
      onUpdate(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to submit this review.');
      // A second browser may have submitted a decision first.
      const current = await api<Investigation>(path).catch(() => null);
      if (current?.review) onUpdate(current);
    } finally {
      setBusy(false);
    }
  }

  return <>
    <div className="patch-toolbar">
      <span><FileCode2 size={14} />{approved ? 'Approved changes' : 'Proposed changes'}</span>
      {approved && <div>
        <button className="text-button" onClick={() => void copy(run.patch!)}><Copy size={13} />Copy</button>
        <a className="text-button" href={`/api${path}/patch`} download><Download size={13} />Download</a>
      </div>}
    </div>
    <pre className="diff-view">{run.patch!.split('\n').map((line, i) =>
      <div key={i} className={diffClass(line)}>
        <span className="line-number">{i + 1}</span><span>{line || ' '}</span>
      </div>)}</pre>
    {!run.patch_sha256 ? <p className="patch-note"><ShieldCheck size={14} />
      {run.status === 'running' || run.status === 'queued' ? 'Verification in progress.' : 'Only verified patches can be reviewed.'}
    </p> : <section className={`review-panel ${run.review_status}`} aria-label="Patch review">
      <div className="review-heading">
        <h4>{review?.decision === 'rejected' ? <X size={16} /> : <ShieldCheck size={16} />}
          {review ? approved ? 'Patch approved' : 'Patch rejected' : 'Review patch'}
        </h4>
        <code title={run.patch_sha256}>SHA-256 {run.patch_sha256.slice(0, 10)}</code>
      </div>
      {review ? <>
        <p>{review.reviewer} · {new Date(review.reviewed_at).toLocaleString()}</p>
        {review.comment && <blockquote>{review.comment}</blockquote>}
        <p>{approved ? 'Ready to download. No repository changes were made.' : 'Download blocked. Start a new investigation to review another patch.'}</p>
      </> : <>
        <p>Check the diff and test output. Approval unlocks download. Both decisions are final for this run.</p>
        <label htmlFor="review-comment">Review note <span>Required for rejection</span></label>
        <textarea id="review-comment" ref={note} rows={2} maxLength={1000} disabled={busy}
          value={comment} onChange={e => { setComment(e.target.value); setError(''); }} />
        {error && <p role="alert">{error}</p>}
        <div className="review-actions">
          <button className="button secondary" disabled={busy} onClick={() => void submit('rejected')}><X size={14} />Reject</button>
          <button className="button primary" disabled={busy} onClick={() => void submit('approved')}><Check size={14} />Approve patch</button>
        </div>
      </>}
    </section>}
  </>;
}
