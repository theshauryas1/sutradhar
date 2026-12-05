import { useState } from 'react';
import { CheckCircle2, Database, FileSpreadsheet, HelpCircle, Layers } from 'lucide-react';
import { api } from '../api';
import type { ProjectRecord } from '../types';

interface Props {
  ownerId: string;
  project: ProjectRecord;
  onUpdated: (project: ProjectRecord) => void;
}

export function ContextClarificationPanel({ ownerId, project, onUpdated }: Props) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (
    project.resources.length === 0 &&
    project.clarifications.length === 0 &&
    !project.unified_context
  ) {
    return null;
  }

  const awaiting = project.stage === 'awaiting_context_clarification';
  const unresolved = project.clarifications.filter((q) => !q.resolved);

  const handleSubmit = async () => {
    setBusy(true);
    setError(null);
    try {
      const updated = await api.clarifyContext(project.id, answers, ownerId);
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to apply clarifications');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card">
      <div className="card-header">
        <h2 className="card-title">
          <Layers size={18} color="#a78bfa" />
          Multimodal Input & Context Processing Pipeline
        </h2>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {project.unified_context && (
            <span className="pill blue">
              Languages: {project.unified_context.detected_languages.join(', ')}
            </span>
          )}
          <span className={`pill ${awaiting ? 'amber' : 'green'}`}>
            {awaiting
              ? `Clarification Needed (${unresolved.length})`
              : 'Unified Context Verified'}
          </span>
        </div>
      </div>

      {project.resources.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 14 }}>
          <strong style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
            Ingested Resources ({project.resources.length})
          </strong>
          {project.resources.map((res) => (
            <div
              key={res.resource_id}
              style={{
                background: 'var(--bg-inset)',
                border: '1px solid var(--border)',
                borderRadius: 8,
                padding: '9px 12px',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 600, fontSize: '0.84rem' }}>
                  {res.database_profile ? <Database size={14} color="#38bdf8" /> : <FileSpreadsheet size={14} color="#a78bfa" />}
                  {res.filename}
                </span>
                <div style={{ display: 'flex', gap: 6 }}>
                  <span className="pill purple">
                    {res.confirmed_category ?? res.detected_category}
                  </span>
                  <span className={`pill ${res.needs_clarification ? 'amber' : 'green'}`}>
                    {res.needs_clarification ? 'Uncertain' : 'Confirmed'}
                  </span>
                </div>
              </div>
              <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: 4 }}>
                {res.extracted_summary}
              </div>
              {res.dataset_profile?.quality_warnings && res.dataset_profile.quality_warnings.length > 0 && (
                <div style={{ fontSize: '0.75rem', color: '#fbbf24', marginTop: 4 }}>
                  Quality notes: {res.dataset_profile.quality_warnings.join(' | ')}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {unresolved.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {unresolved.map((q) => (
            <div
              key={q.question_id}
              style={{
                background: 'rgba(245, 158, 11, 0.08)',
                border: '1px solid rgba(245, 158, 11, 0.4)',
                borderRadius: 10,
                padding: 12,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600, fontSize: '0.86rem', color: '#fbbf24' }}>
                <HelpCircle size={15} />
                {q.question}
              </div>
              <div style={{ fontSize: '0.77rem', color: 'var(--text-muted)', marginTop: 4 }}>
                Reason: {q.uncertainty_reason}
              </div>

              {q.suggested_options.length > 0 && (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
                  {q.suggested_options.map((opt) => (
                    <button
                      key={opt}
                      type="button"
                      className={`tab-btn ${answers[q.question_id] === opt ? 'active' : ''}`}
                      style={{ padding: '5px 10px', fontSize: '0.76rem' }}
                      onClick={() =>
                        setAnswers((prev) => ({ ...prev, [q.question_id]: opt }))
                      }
                    >
                      {opt}
                    </button>
                  ))}
                </div>
              )}

              <input
                className="input"
                style={{ marginTop: 8 }}
                value={answers[q.question_id] ?? ''}
                onChange={(e) =>
                  setAnswers((prev) => ({ ...prev, [q.question_id]: e.target.value }))
                }
                placeholder="Or type a custom clarification (English / Hindi / Hinglish)..."
              />
            </div>
          ))}

          {error && <div className="pill red">{error}</div>}

          <div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={
                busy ||
                unresolved.some((q) => !(answers[q.question_id] ?? '').trim())
              }
              onClick={handleSubmit}
            >
              <CheckCircle2 size={15} />
              {busy ? 'Finalizing Unified Context & Planning...' : 'Confirm Purpose & Send to Planning Agent'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
