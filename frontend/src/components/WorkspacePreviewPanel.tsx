import { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Clock,
  ExternalLink,
  FileCode2,
  Rocket,
  ScrollText,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import type { AuditLogEntry, ProjectRecord } from '../types';

interface Props {
  ownerId: string;
  project: ProjectRecord;
  files: string[];
  auditLogs: AuditLogEntry[];
  onUpdated: (project: ProjectRecord) => void;
}

export function WorkspacePreviewPanel({
  ownerId,
  project,
  files,
  auditLogs,
  onUpdated,
}: Props) {
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [fileContent, setFileContent] = useState<string>('');
  const [changeFeedback, setChangeFeedback] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (files.length === 0) {
      setSelectedFile('');
      setFileContent('');
      return;
    }
    const target = files.includes(selectedFile) ? selectedFile : files[0];
    setSelectedFile(target);
    void api.readFile(project.id, target, ownerId).then(setFileContent).catch(() => {});
  }, [files, ownerId, project.id, selectedFile]);

  const handleSelectFile = async (rel: string) => {
    setSelectedFile(rel);
    const content = await api.readFile(project.id, rel, ownerId);
    setFileContent(content);
  };

  const handleDeployDecision = async (approved: boolean) => {
    setBusy(true);
    try {
      const updated = await api.approveDeploy(
        project.id,
        approved,
        approved ? undefined : changeFeedback,
        ownerId
      );
      if (!approved) setChangeFeedback('');
      onUpdated(updated);
    } finally {
      setBusy(false);
    }
  };

  const preview = project.preview;
  const awaitingDeploy = project.stage === 'awaiting_deploy_approval';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {preview && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <Rocket size={18} color="#22c55e" />
              7. Temporary Preview & Owner Deployment Gate
            </h2>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <span className="pill amber">
                <Clock size={12} />
                Expires: {new Date(preview.expires_at).toLocaleString()}
              </span>
              {preview.promoted_to_production ? (
                <span className="pill green">PRODUCTION LIVE</span>
              ) : (
                <span className="pill blue">Gate 2: Awaiting Owner Approval</span>
              )}
            </div>
          </div>

          <div style={{ display: 'flex', gap: 10, marginBottom: 12, flexWrap: 'wrap' }}>
            <a href={preview.url} target="_blank" rel="noreferrer" className="btn">
              <ExternalLink size={14} />
              Open Temporary Preview
            </a>
            {preview.production_url && (
              <a
                href={preview.production_url}
                target="_blank"
                rel="noreferrer"
                className="btn btn-success"
              >
                <ExternalLink size={14} />
                Open Production Release
              </a>
            )}
          </div>

          <iframe
            title="Sutradhar Temporary Preview"
            src={preview.promoted_to_production && preview.production_url ? preview.production_url : preview.url}
            className="preview-frame"
          />

          {awaitingDeploy && (
            <div
              style={{
                display: 'flex',
                gap: 10,
                marginTop: 14,
                flexWrap: 'wrap',
                alignItems: 'center',
              }}
            >
              <button
                type="button"
                className="btn btn-success"
                disabled={busy}
                onClick={() => handleDeployDecision(true)}
              >
                <CheckCircle2 size={16} />
                Approve Production Deployment
              </button>
              <input
                className="input"
                style={{ flex: 1, minWidth: 240 }}
                value={changeFeedback}
                onChange={(e) => setChangeFeedback(e.target.value)}
                placeholder="Or request changes to send back to Coding Agent..."
              />
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy || !changeFeedback.trim()}
                onClick={() => handleDeployDecision(false)}
              >
                <XCircle size={15} />
                Reject & Request Changes
              </button>
            </div>
          )}
        </div>
      )}

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <FileCode2 size={18} color="#38bdf8" />
              Sandboxed Workspace Files ({files.length})
            </h2>
          </div>

          {files.length === 0 ? (
            <div style={{ color: 'var(--text-dim)', fontSize: '0.84rem' }}>
              No files generated yet.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {files.map((f) => (
                  <button
                    key={f}
                    type="button"
                    className={`tab-btn mono ${selectedFile === f ? 'active' : ''}`}
                    style={{ padding: '5px 10px', fontSize: '0.75rem' }}
                    onClick={() => void handleSelectFile(f)}
                  >
                    {f}
                  </button>
                ))}
              </div>
              <pre className="code-viewer">{fileContent}</pre>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <ScrollText size={18} color="#f59e0b" />
              MCP Tool & Cloud Audit Logs ({auditLogs.length})
            </h2>
          </div>

          {auditLogs.length === 0 ? (
            <div style={{ color: 'var(--text-dim)', fontSize: '0.84rem' }}>
              No audit entries recorded yet.
            </div>
          ) : (
            <div style={{ maxHeight: 390, overflowY: 'auto' }}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Actor</th>
                    <th>Action</th>
                    <th>Resource</th>
                    <th>Outcome</th>
                  </tr>
                </thead>
                <tbody>
                  {[...auditLogs].reverse().map((a) => (
                    <tr key={a.id}>
                      <td className="mono">{a.actor}</td>
                      <td className="mono">{a.action}</td>
                      <td className="mono">{a.resource}</td>
                      <td>
                        <span
                          className={`pill ${
                            a.outcome === 'success'
                              ? 'green'
                              : a.outcome === 'denied'
                                ? 'red'
                                : 'amber'
                          }`}
                        >
                          {a.outcome}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
