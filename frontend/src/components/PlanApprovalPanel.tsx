import { useState } from 'react';
import { CheckCircle2, ClipboardList, Download, RefreshCw } from 'lucide-react';
import { api } from '../api';
import type { ProjectRecord } from '../types';

interface Props {
  ownerId: string;
  project: ProjectRecord;
  onUpdated: (project: ProjectRecord) => void;
}

export function PlanApprovalPanel({ ownerId, project, onUpdated }: Props) {
  const [feedback, setFeedback] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (!project.plan) {
    return null;
  }

  const { plan } = project;
  const awaitingApproval = project.stage === 'awaiting_plan_approval';

  const handleApprove = async () => {
    setBusy(true);
    setErr(null);
    try {
      const updated = await api.approvePlan(project.id, ownerId);
      onUpdated(updated);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Approval failed');
    } finally {
      setBusy(false);
    }
  };

  const handleRevise = async () => {
    if (!feedback.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const updated = await api.revisePlan(project.id, feedback, ownerId);
      setFeedback('');
      onUpdated(updated);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Revision failed');
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadArchitecture = () => {
    const lines = [
      `# ${plan.app_name} — Architecture Plan (v${plan.version})`,
      '',
      '## Summary',
      plan.summary,
      '',
      '## Tech Stack',
      ...Object.entries(plan.tech_stack).map(([k, v]) => `- **${k}:** ${v}`),
      '',
      '## Modules',
      ...plan.modules.map((m) => `- **${m.name}** (${m.owner_agent}): ${m.summary}`),
      '',
      '## Execution Tasks',
      ...plan.tasks.map((t, idx) => `${idx + 1}. **${t.title}** (${t.assigned_role}) — ${t.description}`),
      '',
      ...(plan.security_requirements.length > 0
        ? ['## Security Requirements', ...plan.security_requirements.map((s) => `- ${s}`)]
        : []),
    ];
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    const safe = plan.app_name.replace(/[^a-zA-Z0-9_-]+/g, '-').toLowerCase() || 'architecture';
    a.download = `${safe}-architecture.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="card">
      <div className="card-header">
        <h2 className="card-title">
          <ClipboardList size={18} color="#38bdf8" />
          Architecture Plan (v{plan.version}) — {plan.app_name}
        </h2>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <button type="button" className="btn" onClick={handleDownloadArchitecture} style={{ padding: '5px 10px', fontSize: '0.78rem' }}>
            <Download size={14} />
            Download Plan
          </button>
          <span className={`pill ${plan.approved ? 'green' : 'amber'}`}>
            {plan.approved ? 'Approved' : 'Awaiting Approval'}
          </span>
        </div>
      </div>

      <p style={{ marginTop: 0, color: 'var(--text-muted)', fontSize: '0.88rem' }}>{plan.summary}</p>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
        {Object.entries(plan.tech_stack).map(([k, v]) => (
          <span key={k} className="pill blue">
            {k}: {v}
          </span>
        ))}
      </div>

      <div className="grid-2" style={{ marginBottom: 14 }}>
        <div>
          <strong style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Planned Modules</strong>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6 }}>
            {plan.modules.map((m) => (
              <div
                key={m.name}
                style={{
                  background: 'var(--bg-inset)',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  padding: '8px 10px',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.83rem' }}>
                  <strong>{m.name}</strong>
                  <span className="pill">{m.owner_agent}</span>
                </div>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: 4 }}>
                  {m.summary}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div>
          <strong style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
            Execution Tasks ({plan.tasks.length})
          </strong>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6 }}>
            {plan.tasks.map((t) => (
              <div
                key={t.id}
                style={{
                  background: 'var(--bg-inset)',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  padding: '8px 10px',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.83rem' }}>
                  <strong>{t.title}</strong>
                  <span className="pill purple">{t.assigned_role}</span>
                </div>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: 4 }}>
                  {t.description}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {err && (
        <div className="pill red" style={{ marginBottom: 10 }}>
          {err}
        </div>
      )}

      {awaitingApproval && (
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <button type="button" className="btn btn-success" disabled={busy} onClick={handleApprove}>
            <CheckCircle2 size={16} />
            {busy ? 'Dispatching ADK Agents...' : 'Approve Plan & Start Build'}
          </button>
          <input
            className="input"
            style={{ flex: 1, minWidth: 240 }}
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
            placeholder="Optional: request architectural changes before approving..."
          />
          <button
            type="button"
            className="btn"
            disabled={busy || !feedback.trim()}
            onClick={handleRevise}
          >
            <RefreshCw size={15} />
            Revise Plan
          </button>
        </div>
      )}
    </div>
  );
}
