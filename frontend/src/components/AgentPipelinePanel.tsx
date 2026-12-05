import { useState } from 'react';
import { Bot, Bug, Play, ShieldCheck } from 'lucide-react';
import { api } from '../api';
import type { ProjectRecord } from '../types';

interface Props {
  ownerId: string;
  project: ProjectRecord;
  onUpdated: (project: ProjectRecord) => void;
}

export function AgentPipelinePanel({ ownerId, project, onUpdated }: Props) {
  const [resuming, setResuming] = useState(false);

  const handleResume = async () => {
    setResuming(true);
    try {
      const updated = await api.resumeProject(project.id, ownerId);
      onUpdated(updated);
    } finally {
      setResuming(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {project.stage === 'paused_model_unavailable' && (
        <div
          className="card"
          style={{
            borderColor: 'rgba(245, 158, 11, 0.6)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 12,
            flexWrap: 'wrap',
          }}
        >
          <div>
            <strong style={{ color: '#fbbf24' }}>Workflow Paused — Task State Preserved</strong>
            <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 4 }}>
              {project.error_message}
            </div>
          </div>
          <button type="button" className="btn btn-primary" disabled={resuming} onClick={handleResume}>
            <Play size={15} />
            {resuming ? 'Resuming...' : 'Resume Preserved Workflow'}
          </button>
        </div>
      )}

      {project.stage === 'failed' && project.error_message && (
        <div className="card" style={{ borderColor: 'rgba(239, 68, 68, 0.5)' }}>
          <strong style={{ color: '#f87171' }}>Execution Halted: </strong>
          <span style={{ fontSize: '0.85rem' }}>{project.error_message}</span>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            <Bot size={18} color="#38bdf8" />
            3. Google ADK Multi-Agent Engineering Tasks
          </h2>
          <span className="pill blue">{project.tasks.length} tasks</span>
        </div>

        {project.tasks.length === 0 ? (
          <div style={{ color: 'var(--text-dim)', fontSize: '0.84rem' }}>
            Approve the plan above to dispatch tasks to the Engineering Manager, Coding Agent, and Analytics Agent.
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Task</th>
                <th>Assigned Role</th>
                <th>Status</th>
                <th>Model Used</th>
                <th>Summary</th>
              </tr>
            </thead>
            <tbody>
              {project.tasks.map((t) => (
                <tr key={t.id}>
                  <td>
                    <strong>{t.title}</strong>
                  </td>
                  <td>
                    <span className="pill purple">{t.assigned_role}</span>
                  </td>
                  <td>
                    <span
                      className={`pill ${
                        t.status === 'completed'
                          ? 'green'
                          : t.status === 'running'
                            ? 'blue'
                            : t.status === 'paused'
                              ? 'amber'
                              : 'red'
                      }`}
                    >
                      {t.status}
                    </span>
                  </td>
                  <td className="mono">{t.last_model_used ?? '—'}</td>
                  <td style={{ color: 'var(--text-muted)', maxWidth: 320 }}>
                    {t.output_summary ? `${t.output_summary.slice(0, 120)}...` : 'Pending'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <Bug size={18} color="#f59e0b" />
              Independent QA Reports (gemini-3.8-flash)
            </h2>
            <span className="pill amber">{project.qa_reports.length} runs</span>
          </div>
          {project.qa_reports.length === 0 ? (
            <div style={{ color: 'var(--text-dim)', fontSize: '0.84rem' }}>
              QA runs independently after Coding completes.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {project.qa_reports.map((qa) => (
                <div
                  key={qa.report_id}
                  style={{
                    background: 'var(--bg-inset)',
                    border: '1px solid var(--border)',
                    borderRadius: 8,
                    padding: 10,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                    <strong>Attempt #{qa.attempt}</strong>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <span className="pill mono">{qa.model_used}</span>
                      <span className={`pill ${qa.passed ? 'green' : 'red'}`}>
                        {qa.passed ? 'PASSED' : 'FAILED -> REPAIR'}
                      </span>
                    </div>
                  </div>
                  <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>{qa.summary}</div>
                  {qa.issues.length > 0 && (
                    <ul style={{ margin: '6px 0 0 18px', fontSize: '0.78rem', color: '#fca5a5' }}>
                      {qa.issues.map((i, idx) => (
                        <li key={idx}>
                          [{i.severity}] {i.file ? `${i.file}: ` : ''}
                          {i.description}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <ShieldCheck size={18} color="#22c55e" />
              Security Manager Reviews (gemini-4-carbon)
            </h2>
            <span className="pill green">{project.security_reports.length} reviews</span>
          </div>
          {project.security_reports.length === 0 ? (
            <div style={{ color: 'var(--text-dim)', fontSize: '0.84rem' }}>
              Security review executes once Independent QA passes.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {project.security_reports.map((sec) => (
                <div
                  key={sec.report_id}
                  style={{
                    background: 'var(--bg-inset)',
                    border: '1px solid var(--border)',
                    borderRadius: 8,
                    padding: 10,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                    <strong>Review #{sec.attempt}</strong>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <span className="pill mono">{sec.model_used}</span>
                      <span className={`pill ${sec.approved ? 'green' : 'red'}`}>
                        {sec.approved ? 'APPROVED' : 'BLOCKED'}
                      </span>
                    </div>
                  </div>
                  <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>{sec.summary}</div>
                  {sec.findings.length > 0 && (
                    <ul style={{ margin: '6px 0 0 18px', fontSize: '0.78rem', color: '#fca5a5' }}>
                      {sec.findings.map((f, idx) => (
                        <li key={idx}>
                          [{f.severity}] {f.category}: {f.description}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
