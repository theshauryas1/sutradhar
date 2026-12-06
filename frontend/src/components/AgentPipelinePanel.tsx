import { useState } from 'react';
import { AlertTriangle, Bot, CheckCircle2, Download, ExternalLink, FileCode2, Play, Terminal } from 'lucide-react';
import { api } from '../api';
import type { LiveCodingEntry, ProjectRecord } from '../types';

interface Props {
  ownerId: string;
  project: ProjectRecord;
  files?: string[];
  liveCodingLogs?: LiveCodingEntry[];
  onOpenFiles?: () => void;
  onUpdated: (project: ProjectRecord) => void;
}

export function AgentPipelinePanel({
  ownerId,
  project,
  files = [],
  liveCodingLogs = [],
  onOpenFiles,
  onUpdated,
}: Props) {
  const [resuming, setResuming] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (project.tasks.length === 0 && project.stage === 'awaiting_plan_approval') {
    return null;
  }

  const handleResume = async () => {
    setResuming(true);
    setErr(null);
    try {
      const updated = await api.resumeProject(project.id, ownerId);
      onUpdated(updated);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Resume failed');
    } finally {
      setResuming(false);
    }
  };

  const handleDownloadZip = async () => {
    setDownloading(true);
    setErr(null);
    try {
      await api.downloadZip(project.id, project.name, ownerId);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Download failed');
    } finally {
      setDownloading(false);
    }
  };

  const completedTasks = project.tasks.filter((t) => t.status === 'completed').length;
  const isBuilding = ['orchestrating', 'coding', 'qa_testing', 'security_review', 'deploying_preview'].includes(
    project.stage
  );
  const latestQa = project.qa_reports[project.qa_reports.length - 1];
  const latestSec = project.security_reports[project.security_reports.length - 1];
  const seriousBreak =
    project.stage === 'failed' ||
    (latestQa && !latestQa.passed && project.stage !== 'awaiting_deploy_approval') ||
    (latestSec && !latestSec.approved && project.stage !== 'awaiting_deploy_approval');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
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

      {/* Only surface QA/Security if something serious breaks */}
      {seriousBreak && (
        <div className="card" style={{ borderColor: 'rgba(239, 68, 68, 0.5)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <AlertTriangle size={16} color="#f87171" />
            <strong style={{ color: '#f87171' }}>
              {project.stage === 'failed' ? 'Build / Verification Issue' : 'Automated Repair In Progress'}
            </strong>
          </div>
          {project.error_message && (
            <div style={{ fontSize: '0.84rem', marginBottom: 6 }}>{project.error_message}</div>
          )}
          {latestQa && !latestQa.passed && (
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
              QA: {latestQa.summary}
            </div>
          )}
          {latestSec && !latestSec.approved && (
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
              Security: {latestSec.summary}
            </div>
          )}
        </div>
      )}

      {/* Build Progress / Result Card inside Chat */}
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            {project.preview ? (
              <CheckCircle2 size={18} color="#22c55e" />
            ) : (
              <Bot size={18} color="#38bdf8" />
            )}
            {project.preview
              ? `Build Ready — ${project.name}`
              : isBuilding
                ? `Building in Parallel (${completedTasks}/${project.tasks.length} tasks)...`
                : `Engineering Progress (${completedTasks}/${project.tasks.length})`}
          </h2>
          <span className={`pill ${project.preview ? 'green' : 'blue'}`}>
            {project.preview ? 'Preview Ready' : project.stage.replace(/_/g, ' ')}
          </span>
        </div>

        {project.tasks.length > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: project.preview ? 14 : 0 }}>
            {project.tasks.map((t) => (
              <div
                key={t.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 10,
                  background: 'var(--bg-inset)',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  padding: '8px 10px',
                  fontSize: '0.83rem',
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <strong>{t.title}</strong>
                  {t.output_summary && (
                    <div style={{ fontSize: '0.77rem', color: 'var(--text-muted)', marginTop: 2 }}>
                      {t.output_summary.slice(0, 140)}
                    </div>
                  )}
                </div>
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
              </div>
            ))}
          </div>
        )}

        {(isBuilding || liveCodingLogs.length > 0) && (
          <div
            style={{
              marginBottom: files.length > 0 || project.preview ? 14 : 6,
              background: 'var(--bg-inset)',
              border: '1px solid var(--border)',
              borderRadius: 8,
              padding: '8px 10px',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
              <Terminal size={13} color="#38bdf8" />
              <span style={{ fontSize: '0.76rem', fontWeight: 700, color: 'var(--text-muted)' }}>
                {isBuilding ? 'Live Coding Activity' : 'Recent Coding Activity'}
              </span>
              {isBuilding && (
                <span className="pill blue" style={{ fontSize: '0.68rem', padding: '1px 6px' }}>
                  live
                </span>
              )}
            </div>
            {liveCodingLogs.length === 0 ? (
              <div className="mono" style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                Waiting for coding agent tool calls...
              </div>
            ) : (
              <div
                className="mono"
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 3,
                  maxHeight: 150,
                  overflowY: 'auto',
                  fontSize: '0.74rem',
                }}
              >
                {liveCodingLogs.slice(-12).map((entry) => (
                  <div key={entry.id} style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
                    <span style={{ color: '#38bdf8', flexShrink: 0 }}>[{entry.role}]</span>
                    <span style={{ color: 'var(--text-primary)', wordBreak: 'break-word' }}>
                      {entry.detail}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {files.length > 0 && (
          <div style={{ marginBottom: project.preview ? 14 : 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <span style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--text-muted)' }}>
                Files Generated ({files.length})
              </span>
              {onOpenFiles && (
                <button
                  type="button"
                  className="btn"
                  style={{ padding: '2px 8px', fontSize: '0.72rem' }}
                  onClick={onOpenFiles}
                >
                  Inspect Files
                </button>
              )}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {files.map((f) => (
                <span key={f} className="pill mono" style={{ fontSize: '0.74rem', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <FileCode2 size={12} />
                  {f}
                </span>
              ))}
            </div>
          </div>
        )}

        {err && <div className="pill red" style={{ marginBottom: 10 }}>{err}</div>}

        {project.preview && (
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <a href={project.preview.url} target="_blank" rel="noreferrer" className="btn btn-success">
              <ExternalLink size={15} />
              Preview
            </a>
            <button
              type="button"
              className="btn btn-primary"
              disabled={downloading}
              onClick={handleDownloadZip}
            >
              <Download size={15} />
              {downloading ? 'Preparing ZIP...' : 'Download ZIP'}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
