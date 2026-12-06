import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { ProjectRecord } from '../types';

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: {
          initialize: (cfg: {
            client_id: string;
            callback: (resp: { credential: string }) => void;
          }) => void;
          renderButton: (el: HTMLElement, opts: Record<string, unknown>) => void;
        };
      };
    };
  }
}

interface Props {
  ownerId: string;
  authMode: string;
  googleClientId?: string | null;
  signedInEmail?: string | null;
  darkMode: boolean;
  voiceLang: 'en' | 'hi';
  projects: ProjectRecord[];
  selectedProjectId: string | null;
  onSelectProject: (id: string) => void;
  onNewProject: () => void;
  onChangeOwner: (owner: string) => void;
  onToggleDarkMode: () => void;
  onChangeVoiceLang: (lang: 'en' | 'hi') => void;
  onGoogleCredential: (idToken: string) => void;
  onSignOut: () => void;
}

export function ProjectSidebar({
  ownerId,
  authMode,
  googleClientId,
  signedInEmail,
  darkMode,
  voiceLang,
  projects,
  selectedProjectId,
  onSelectProject,
  onNewProject,
  onChangeOwner,
  onToggleDarkMode,
  onChangeVoiceLang,
  onGoogleCredential,
  onSignOut,
}: Props) {
  const gsiRef = useRef<HTMLDivElement | null>(null);
  const [memoryText, setMemoryText] = useState('');
  const [editingMemory, setEditingMemory] = useState(false);
  const [memoryDraft, setMemoryDraft] = useState('');

  useEffect(() => {
    if (editingMemory) return;
    void api
      .getMemory(ownerId)
      .then((m) => {
        setMemoryText(m.summary || '');
        setMemoryDraft(m.summary || '');
      })
      .catch(() => {});
  }, [ownerId, projects.length, selectedProjectId, editingMemory]);

  const handleSaveMemory = async () => {
    const saved = await api.saveMemory(memoryDraft, ownerId);
    setMemoryText(saved.summary);
    setMemoryDraft(saved.summary);
    setEditingMemory(false);
  };

  const handleDeleteMemory = async () => {
    await api.deleteMemory(ownerId);
    setMemoryText('');
    setMemoryDraft('');
    setEditingMemory(false);
  };

  useEffect(() => {
    if (authMode !== 'google_oauth' || !googleClientId || signedInEmail || !gsiRef.current) {
      return;
    }
    const initBtn = () => {
      if (!window.google?.accounts?.id || !gsiRef.current) return;
      window.google.accounts.id.initialize({
        client_id: googleClientId,
        callback: (resp) => onGoogleCredential(resp.credential),
      });
      gsiRef.current.innerHTML = '';
      window.google.accounts.id.renderButton(gsiRef.current, {
        theme: darkMode ? 'filled_black' : 'outline',
        size: 'medium',
        width: 220,
      });
    };
    if (window.google?.accounts?.id) {
      initBtn();
      return;
    }
    const script = document.createElement('script');
    script.src = 'https://accounts.google.com/gsi/client';
    script.async = true;
    script.onload = initBtn;
    document.head.appendChild(script);
  }, [authMode, darkMode, googleClientId, onGoogleCredential, signedInEmail]);

  return (
    <aside className="glass-panel sidebar" aria-label="Chat history and controls">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 18, minHeight: 0 }}>
        {/* Branding */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '0 4px' }}>
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: 40,
              height: 40,
              borderRadius: 14,
              background: '#1d4ed8',
              color: '#ffffff',
            }}
          >
            <span className="material-symbols-outlined">graphic_eq</span>
          </span>
          <div style={{ display: 'flex', flexDirection: 'column' }}>
            <span className="font-heading" style={{ fontWeight: 700, fontSize: '1.1rem' }}>
              Sutradhar
            </span>
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 500 }}>
              Voice &amp; Agent Platform
            </span>
          </div>
        </div>

        {/* Primary Royal Purple New Project CTA */}
        <button
          type="button"
          className="btn btn-purple"
          style={{ width: '100%', minHeight: 46, borderRadius: 16, fontSize: '0.94rem' }}
          onClick={onNewProject}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            add_circle
          </span>
          <span>New Project</span>
        </button>

        {/* Recent Conversations / Projects */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, minHeight: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '0 4px' }}>
            <span
              className="material-symbols-outlined"
              style={{ fontSize: 17, color: 'var(--accent)' }}
              aria-hidden="true"
            >
              history
            </span>
            <span
              className="font-heading"
              style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--text-muted)' }}
            >
              Recent Projects ({projects.length})
            </span>
          </div>

          <nav
            aria-label="Recent projects"
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 8,
              maxHeight: 320,
              overflowY: 'auto',
            }}
          >
            {projects.length === 0 ? (
              <div style={{ fontSize: '0.8rem', color: 'var(--text-dim)', padding: '6px 4px' }}>
                No projects yet. Speak or type below to start building.
              </div>
            ) : (
              projects.map((p) => {
                const selected = selectedProjectId === p.id;
                return (
                  <button
                    key={p.id}
                    type="button"
                    className={`project-item ${selected ? 'selected' : ''}`}
                    onClick={() => onSelectProject(p.id)}
                  >
                    <span
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        width: 36,
                        height: 36,
                        borderRadius: 12,
                        background: selected ? 'var(--accent-soft)' : 'var(--purple-soft)',
                        color: selected ? 'var(--accent)' : 'var(--purple)',
                        flexShrink: 0,
                      }}
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
                        {p.stage === 'deployed'
                          ? 'rocket_launch'
                          : p.resources.length > 0
                            ? 'dataset'
                            : 'smart_toy'}
                      </span>
                    </span>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
                      <span
                        className="font-heading"
                        style={{
                          fontWeight: 600,
                          fontSize: '0.9rem',
                          whiteSpace: 'nowrap',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                        }}
                      >
                        {p.name}
                      </span>
                      <span
                        style={{
                          fontSize: '0.75rem',
                          color: selected ? 'var(--accent)' : 'var(--text-muted)',
                          fontWeight: 500,
                        }}
                      >
                        {p.stage.replace(/_/g, ' ')}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </nav>
        </div>
      </div>

      {/* Bottom Utility Area */}
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          gap: 14,
          paddingTop: 14,
          borderTop: '1px solid var(--border)',
        }}
      >
        {/* Crisp Light / Dark Toggle */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '0 4px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '0.86rem', fontWeight: 600 }}>
            <span
              className="material-symbols-outlined"
              style={{ color: 'var(--accent)' }}
              aria-hidden="true"
            >
              {darkMode ? 'dark_mode' : 'light_mode'}
            </span>
            <span>{darkMode ? 'Pitch Black' : 'Crisp Light'}</span>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={darkMode}
            aria-label="Toggle dark mode"
            onClick={onToggleDarkMode}
            style={{
              position: 'relative',
              display: 'inline-flex',
              alignItems: 'center',
              width: 52,
              height: 30,
              borderRadius: 999,
              background: 'var(--bg)',
              border: '1px solid var(--border)',
              cursor: 'pointer',
              padding: 3,
            }}
          >
            <span
              style={{
                width: 22,
                height: 22,
                borderRadius: 999,
                background: darkMode ? '#6d28d9' : '#1d4ed8',
                transform: darkMode ? 'translateX(22px)' : 'translateX(0)',
                transition: 'transform 0.16s ease',
              }}
            />
          </button>
        </div>

        {/* Voice Language Selector */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '0 4px' }}>
            <span
              className="material-symbols-outlined"
              style={{ fontSize: 17, color: 'var(--purple)' }}
              aria-hidden="true"
            >
              language
            </span>
            <span style={{ fontSize: '0.8rem', fontWeight: 500, color: 'var(--text-muted)' }}>
              Voice &amp; Prompt Language
            </span>
          </div>
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: '1fr 1fr',
              gap: 6,
              padding: 4,
              borderRadius: 14,
              background: 'var(--bg)',
              border: '1px solid var(--border)',
            }}
          >
            <button
              type="button"
              onClick={() => onChangeVoiceLang('en')}
              style={{
                minHeight: 36,
                borderRadius: 10,
                border: 'none',
                cursor: 'pointer',
                fontWeight: 600,
                fontSize: '0.82rem',
                background: voiceLang === 'en' ? '#1d4ed8' : 'transparent',
                color: voiceLang === 'en' ? '#ffffff' : 'var(--text)',
              }}
            >
              English
            </button>
            <button
              type="button"
              onClick={() => onChangeVoiceLang('hi')}
              style={{
                minHeight: 36,
                borderRadius: 10,
                border: 'none',
                cursor: 'pointer',
                fontWeight: 600,
                fontSize: '0.82rem',
                background: voiceLang === 'hi' ? '#1d4ed8' : 'transparent',
                color: voiceLang === 'hi' ? '#ffffff' : 'var(--text)',
              }}
            >
              हिन्दी / Hinglish
            </button>
          </div>
        </div>

        {/* Account Memory (2-4 lines, editable & deletable) */}
        <div
          style={{
            padding: '10px 4px',
            borderTop: '1px solid var(--border)',
            display: 'flex',
            flexDirection: 'column',
            gap: 6,
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ fontSize: '0.72rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase' }}>
              Account Memory
            </span>
            <div style={{ display: 'flex', gap: 6 }}>
              <button
                type="button"
                className="btn"
                style={{ padding: '2px 7px', fontSize: '0.7rem' }}
                onClick={() => {
                  setMemoryDraft(memoryText);
                  setEditingMemory((v) => !v);
                }}
              >
                {editingMemory ? 'Cancel' : 'Edit'}
              </button>
              {memoryText && (
                <button
                  type="button"
                  className="btn"
                  style={{ padding: '2px 7px', fontSize: '0.7rem', color: '#f87171' }}
                  onClick={() => void handleDeleteMemory()}
                >
                  Delete
                </button>
              )}
            </div>
          </div>
          {editingMemory ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <textarea
                className="input"
                rows={3}
                style={{ fontSize: '0.74rem', resize: 'vertical' }}
                value={memoryDraft}
                onChange={(e) => setMemoryDraft(e.target.value)}
                placeholder="2-4 lines: who you are, business, language, past builds..."
              />
              <button
                type="button"
                className="btn btn-primary"
                style={{ padding: '4px 10px', fontSize: '0.74rem' }}
                onClick={() => void handleSaveMemory()}
              >
                Save Memory
              </button>
            </div>
          ) : (
            <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)', whiteSpace: 'pre-line', lineHeight: 1.4 }}>
              {memoryText || 'No saved memory yet (auto-updates after each build).'}
            </div>
          )}
        </div>

        {/* User / Identity Card */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 10,
            padding: '4px 4px 0',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0, flex: 1 }}>
            <span
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: 40,
                height: 40,
                borderRadius: 14,
                background: 'var(--purple-soft)',
                color: 'var(--purple)',
                flexShrink: 0,
              }}
            >
              <span className="material-symbols-outlined">account_circle</span>
            </span>
            <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0, flex: 1 }}>
              {authMode === 'google_oauth' ? (
                signedInEmail ? (
                  <>
                    <span className="font-heading" style={{ fontWeight: 600, fontSize: '0.86rem' }}>
                      {signedInEmail}
                    </span>
                    <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                      Google Identity
                    </span>
                  </>
                ) : (
                  <div ref={gsiRef} />
                )
              ) : (
                <>
                  <input
                    className="input mono"
                    style={{ padding: '4px 8px', fontSize: '0.74rem' }}
                    value={ownerId}
                    onChange={(e) => onChangeOwner(e.target.value)}
                    title="Workspace owner identity"
                  />
                  <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', marginTop: 2 }}>
                    Isolated Workspace
                  </span>
                </>
              )}
            </div>
          </div>
          {authMode === 'google_oauth' && signedInEmail && (
            <button
              type="button"
              className="btn"
              style={{ padding: '6px 8px' }}
              onClick={onSignOut}
              aria-label="Sign out"
            >
              <span className="material-symbols-outlined" style={{ fontSize: 17 }}>
                logout
              </span>
            </button>
          )}
        </div>
      </div>
    </aside>
  );
}
