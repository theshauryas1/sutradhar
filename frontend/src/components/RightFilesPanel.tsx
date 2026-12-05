import { useEffect, useState } from 'react';
import { api } from '../api';
import type { AuditLogEntry, ProjectRecord } from '../types';

interface Props {
  ownerId: string;
  project: ProjectRecord | null;
  files: string[];
  auditLogs: AuditLogEntry[];
}

export function RightFilesPanel({ ownerId, project, files, auditLogs }: Props) {
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [fileContent, setFileContent] = useState<string>('');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!project || files.length === 0) {
      setSelectedFile('');
      setFileContent('');
      return;
    }
    const target = files.includes(selectedFile) ? selectedFile : files[0];
    setSelectedFile(target);
    void api.readFile(project.id, target, ownerId).then(setFileContent).catch(() => {});
  }, [files, ownerId, project, selectedFile]);

  const handleSelectFile = async (rel: string) => {
    if (!project) return;
    setSelectedFile(rel);
    const content = await api.readFile(project.id, rel, ownerId);
    setFileContent(content);
  };

  const handleCopy = async () => {
    if (!fileContent) return;
    await navigator.clipboard.writeText(fileContent);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const handleDownloadFile = async (rel: string) => {
    if (!project) return;
    const content =
      rel === selectedFile && fileContent
        ? fileContent
        : await api.readFile(project.id, rel, ownerId);
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = rel.split('/').pop() || rel;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportAudit = () => {
    const blob = new Blob([JSON.stringify(auditLogs, null, 2)], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${project?.id ?? 'sutradhar'}-audit-logs.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <aside id="files-panel" className="glass-panel files-aside" aria-label="Generated code and artifacts">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {/* Header */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <h2 className="font-heading" style={{ margin: 0, fontSize: '1.1rem', fontWeight: 700 }}>
            Your Files
          </h2>
          <span className="pill purple mono">{files.length}</span>
        </div>

        {/* Live Preview Shortcut Card */}
        {project?.preview && (
          <div
            style={{
              borderRadius: 16,
              background: 'var(--bg)',
              border: '1px solid var(--border)',
              padding: 12,
              display: 'flex',
              flexDirection: 'column',
              gap: 8,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="font-heading" style={{ fontSize: '0.84rem', fontWeight: 700 }}>
                {project.preview.promoted_to_production ? 'Production Live' : 'Temporary Preview (24h)'}
              </span>
              <span className={`pill ${project.preview.promoted_to_production ? 'green' : 'amber'}`}>
                {project.preview.promoted_to_production ? 'LIVE' : 'PREVIEW'}
              </span>
            </div>
            <a
              href={
                project.preview.promoted_to_production && project.preview.production_url
                  ? project.preview.production_url
                  : project.preview.url
              }
              target="_blank"
              rel="noreferrer"
              className="btn btn-primary"
              style={{ width: '100%', padding: '7px 12px', fontSize: '0.8rem' }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                open_in_new
              </span>
              Open Live App
            </a>
          </div>
        )}

        {/* Code Viewer Card */}
        <section
          style={{
            borderRadius: 16,
            background: 'var(--bg)',
            border: '1px solid var(--border)',
            overflow: 'hidden',
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          <div
            style={{
              padding: '10px 14px',
              borderBottom: '1px solid var(--border)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
              <span
                className="material-symbols-outlined"
                style={{ fontSize: 18, color: 'var(--accent)' }}
                aria-hidden="true"
              >
                code
              </span>
              {files.length > 0 ? (
                <select
                  className="mono"
                  value={selectedFile}
                  onChange={(e) => void handleSelectFile(e.target.value)}
                  style={{
                    border: 'none',
                    background: 'transparent',
                    color: 'var(--text)',
                    fontWeight: 600,
                    fontSize: '0.8rem',
                    outline: 'none',
                    maxWidth: 190,
                  }}
                >
                  {files.map((f) => (
                    <option key={f} value={f} style={{ color: '#0f172a' }}>
                      {f}
                    </option>
                  ))}
                </select>
              ) : (
                <span className="font-heading" style={{ fontSize: '0.82rem', fontWeight: 600 }}>
                  No file generated yet
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => void handleCopy()}
              disabled={!fileContent}
              style={{
                border: 'none',
                background: 'transparent',
                color: 'var(--accent)',
                fontWeight: 600,
                fontSize: '0.8rem',
                cursor: 'pointer',
              }}
            >
              {copied ? 'Copied!' : 'Copy'}
            </button>
          </div>
          <pre className="code-viewer">
            <code>
              {fileContent ||
                '// Generated files, Dockerfiles, and tests\n// will appear here once Coding Agent runs.'}
            </code>
          </pre>
        </section>

        {/* Downloads / Artifacts List */}
        <section style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <h3
            className="font-heading"
            style={{ margin: 0, fontSize: '0.82rem', color: 'var(--text-muted)', fontWeight: 600 }}
          >
            Downloads &amp; Artifacts
          </h3>

          {files.length === 0 ? (
            <div style={{ fontSize: '0.8rem', color: 'var(--text-dim)' }}>
              Approve a project plan to generate downloadable artifacts.
            </div>
          ) : (
            files.slice(0, 6).map((f) => (
              <article
                key={f}
                style={{
                  borderRadius: 16,
                  background: 'var(--bg)',
                  border: '1px solid var(--border)',
                  padding: '10px 12px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 10,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                  <span
                    style={{
                      width: 38,
                      height: 38,
                      borderRadius: 12,
                      background: f.endsWith('.py') ? 'var(--purple-soft)' : 'var(--accent-soft)',
                      color: f.endsWith('.py') ? 'var(--purple)' : 'var(--accent)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      flexShrink: 0,
                    }}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
                      {f.endsWith('.html')
                        ? 'html'
                        : f.endsWith('.py')
                          ? 'terminal'
                          : 'description'}
                    </span>
                  </span>
                  <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
                    <span
                      className="font-heading"
                      style={{
                        fontWeight: 600,
                        fontSize: '0.84rem',
                        whiteSpace: 'nowrap',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                      }}
                    >
                      {f}
                    </span>
                    <span style={{ fontSize: '0.73rem', color: 'var(--text-muted)' }}>
                      Workspace artifact
                    </span>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void handleDownloadFile(f)}
                  style={{
                    minHeight: 36,
                    borderRadius: 10,
                    background: 'var(--accent-soft)',
                    border: '1px solid var(--border)',
                    padding: '6px 12px',
                    fontSize: '0.78rem',
                    fontWeight: 600,
                    color: 'var(--accent)',
                    cursor: 'pointer',
                    flexShrink: 0,
                  }}
                >
                  Download
                </button>
              </article>
            ))
          )}
        </section>
      </div>

      {/* Bottom Export Actions */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: '1fr 1fr',
          gap: 10,
          paddingTop: 14,
          borderTop: '1px solid var(--border)',
        }}
      >
        <button
          type="button"
          className="btn btn-primary"
          disabled={!selectedFile}
          onClick={() => selectedFile && void handleDownloadFile(selectedFile)}
          style={{ minHeight: 44 }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: 18 }} aria-hidden="true">
            download
          </span>
          <span>Download</span>
        </button>
        <button
          type="button"
          className="btn"
          disabled={auditLogs.length === 0}
          onClick={handleExportAudit}
          style={{ minHeight: 44 }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: 18 }} aria-hidden="true">
            ios_share
          </span>
          <span>Audit JSON</span>
        </button>
      </div>
    </aside>
  );
}
