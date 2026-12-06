import { useCallback, useEffect, useState } from 'react';
import { api, setAuthBearerToken } from './api';
import { AgentPipelinePanel } from './components/AgentPipelinePanel';
import { ArchitectureDiagram } from './components/ArchitectureDiagram';
import { ContinuousVoiceInterface } from './components/ContinuousVoiceInterface';
import { ContextClarificationPanel } from './components/ContextClarificationPanel';
import { PlanApprovalPanel } from './components/PlanApprovalPanel';
import { ProjectSidebar } from './components/ProjectSidebar';
import { RightFilesPanel } from './components/RightFilesPanel';
import { RouterMonitorPanel } from './components/RouterMonitorPanel';
import { WorkspacePreviewPanel } from './components/WorkspacePreviewPanel';
import { useGeminiLive } from './hooks/useGeminiLive';
import type {
  AuditLogEntry,
  LiveCodingEntry,
  ProjectRecord,
  RouterSnapshot,
  RoutingLogEntry,
  VoiceBlueprint,
} from './types';

type CenterView = 'conversation' | 'router' | 'preview' | 'architecture';

export function App() {
  const [ownerId, setOwnerId] = useState('owner@sutradhar.local');
  const [authMode, setAuthMode] = useState('local_dev');
  const [googleClientId, setGoogleClientId] = useState<string | null>(null);
  const [signedInEmail, setSignedInEmail] = useState<string | null>(null);
  const [darkMode, setDarkMode] = useState(false);
  const [voiceLang, setVoiceLang] = useState<'en' | 'hi'>('en');
  const [filesPanelOpen, setFilesPanelOpen] = useState(false);
  const [voiceMode, setVoiceMode] = useState(false);
  const [voiceBlueprint, setVoiceBlueprint] = useState<VoiceBlueprint | null>(null);
  const [centerView, setCenterView] = useState<CenterView>('conversation');

  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeProject, setActiveProject] = useState<ProjectRecord | null>(null);
  const [routerSnapshot, setRouterSnapshot] = useState<RouterSnapshot | null>(null);
  const [routingLogs, setRoutingLogs] = useState<RoutingLogEntry[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [files, setFiles] = useState<string[]>([]);
  const [liveCodingLogs, setLiveCodingLogs] = useState<LiveCodingEntry[]>([]);
  const [liveStatus, setLiveStatus] = useState('connecting');

  // Composer & Multimodal Attach State
  const [appName, setAppName] = useState('Weekend Bakery Portal');
  const [composerText, setComposerText] = useState('');
  const [showAttachDrawer, setShowAttachDrawer] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [fileDescriptions, setFileDescriptions] = useState<string[]>([]);
  const [dbEngine, setDbEngine] = useState('postgresql');
  const [dbConn, setDbConn] = useState('');
  const [dbDesc, setDbDesc] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [composerError, setComposerError] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', darkMode ? 'dark' : 'light');
  }, [darkMode]);

  const refreshAll = useCallback(
    async (targetProjectId?: string | null) => {
      const [projList, snap] = await Promise.all([
        api.listProjects(ownerId),
        api.getRouterSnapshot(ownerId),
      ]);
      setProjects(projList);
      setRouterSnapshot(snap);

      const idToLoad =
        targetProjectId !== undefined
          ? targetProjectId
          : selectedId ?? projList[0]?.id ?? null;

      if (idToLoad) {
        try {
          const [proj, rLogs, aLogs, fileResp] = await Promise.all([
            api.getProject(idToLoad, ownerId),
            api.getRoutingLogs(idToLoad, ownerId),
            api.getAuditLogs(idToLoad, ownerId),
            api.listFiles(idToLoad, ownerId),
          ]);
          setSelectedId(idToLoad);
          setActiveProject(proj);
          setRoutingLogs(rLogs);
          setAuditLogs(aLogs);
          setFiles(fileResp.files);
        } catch {
          setActiveProject(null);
        }
      } else {
        setActiveProject(null);
        setRoutingLogs([]);
        setAuditLogs([]);
        setFiles([]);
      }
    },
    [ownerId, selectedId]
  );

  const live = useGeminiLive({
    ownerId,
    projectId: activeProject?.id,
    language: voiceLang,
    onPlanCreated: (projId) => {
      setSelectedId(projId);
      void refreshAll(projId);
    },
    onProjectUpdated: (projId) => {
      setSelectedId(projId);
      void refreshAll(projId);
    },
    onBlueprintRequested: (topic) => {
      void api
        .generateVoiceBlueprint([], activeProject?.id, topic, voiceLang, ownerId)
        .then((bp) => {
          setVoiceBlueprint(bp);
          if (activeProject?.id) void refreshAll(activeProject.id);
        })
        .catch(() => {});
    },
  });

  const [playingMessageId, setPlayingMessageId] = useState<string | null>(null);

  const handleListenReply = async (msgId: string, text: string) => {
    setPlayingMessageId(msgId);
    try {
      const tts = await api.synthesizeSpeech(text, voiceLang, ownerId);
      const audio = new Audio(`data:${tts.mime_type};base64,${tts.audio_base64}`);
      audio.onended = () => setPlayingMessageId(null);
      audio.onerror = () => setPlayingMessageId(null);
      await audio.play();
    } catch {
      // Fallback to browser Web Speech API when offline or TTS quota exhausted
      if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(text);
        utter.lang = voiceLang === 'hi' ? 'hi-IN' : 'en-US';
        utter.onend = () => setPlayingMessageId(null);
        utter.onerror = () => setPlayingMessageId(null);
        window.speechSynthesis.speak(utter);
      } else {
        setPlayingMessageId(null);
      }
    }
  };

  useEffect(() => {
    void api
      .authConfig()
      .then((cfg) => {
        setAuthMode(cfg.auth_mode);
        setGoogleClientId(cfg.google_oauth_client_id ?? null);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    void refreshAll(null);
  }, [ownerId, signedInEmail]);

  useEffect(() => {
    setLiveCodingLogs([]);
    const qs = selectedId ? `?project_id=${encodeURIComponent(selectedId)}` : '';
    const es = new EventSource(`/api/events${qs}`);
    es.onopen = () => setLiveStatus('connected');
    es.onerror = () => setLiveStatus('reconnecting');

    const onUpdate = () => {
      void refreshAll(selectedId);
    };

    const onCodingActivity = (rawEvent: MessageEvent) => {
      try {
        const parsed = JSON.parse(rawEvent.data) as {
          timestamp?: string;
          payload?: {
            role?: string;
            task_id?: string | null;
            kind?: 'tool_call' | 'message';
            tool?: string;
            path?: string | null;
            detail?: string;
          };
        };
        const p = parsed.payload;
        if (!p?.detail) return;
        const entry: LiveCodingEntry = {
          id: `${parsed.timestamp ?? Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp: parsed.timestamp ?? new Date().toISOString(),
          role: p.role ?? 'coding',
          task_id: p.task_id ?? null,
          kind: p.kind ?? 'tool_call',
          tool: p.tool,
          path: p.path ?? null,
          detail: p.detail,
        };
        setLiveCodingLogs((prev) => [...prev.slice(-24), entry]);
      } catch {
        // Ignore malformed SSE payload
      }
    };
    es.addEventListener('coding.activity', onCodingActivity as EventListener);

    const events = [
      'connected',
      'project.updated',
      'context.ingesting',
      'context.clarification_needed',
      'plan.ready',
      'plan.approved',
      'project.resumed',
      'project.paused',
      'project.failed',
      'task.started',
      'task.completed',
      'file.ready',
      'qa.started',
      'qa.passed',
      'qa.failed',
      'security.started',
      'security.approved',
      'security.issues_found',
      'build.started',
      'preview.ready',
      'deployment.completed',
      'router.decision',
      'router.health',
      'security.audit',
    ];
    for (const evt of events) {
      es.addEventListener(evt, onUpdate);
    }

    return () => {
      es.close();
    };
  }, [refreshAll, selectedId]);

  useEffect(() => {
    const buildingStages = ['orchestrating', 'coding', 'qa_testing', 'security_review', 'building'];
    if (!activeProject || !buildingStages.includes(activeProject.stage)) return;
    const timer = window.setInterval(() => {
      void refreshAll(activeProject.id);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [activeProject, refreshAll]);

  const handleFilePick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? []);
    if (picked.length === 0) return;
    setSelectedFiles((prev) => [...prev, ...picked]);
    setFileDescriptions((prev) => [...prev, ...picked.map(() => '')]);
    setShowAttachDrawer(true);
    e.target.value = '';
  };

  const handleComposerSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = composerText.trim();
    if (!text) return;

    // If Gemini Live is connected and no files are attached and user already has an active project, forward live turn too
    if (live.connected && selectedFiles.length === 0 && !dbConn.trim() && activeProject) {
      live.sendLiveText(text);
      setComposerText('');
      return;
    }

    setSubmitting(true);
    setComposerError(null);
    try {
      const dbs = dbConn.trim()
        ? [{ engine: dbEngine, connection_string: dbConn.trim(), description: dbDesc.trim() || undefined }]
        : [];
      const proj =
        selectedFiles.length > 0 || dbs.length > 0
          ? await api.createProjectMultimodal(
              appName || 'Sutradhar App',
              text,
              selectedFiles,
              fileDescriptions,
              dbs,
              ownerId
            )
          : await api.createProject(appName || 'Sutradhar App', text, ownerId);

      setComposerText('');
      setSelectedFiles([]);
      setFileDescriptions([]);
      setDbConn('');
      setDbDesc('');
      setShowAttachDrawer(false);
      setSelectedId(proj.id);
      setActiveProject(proj);
      setCenterView('conversation');
      await refreshAll(proj.id);
    } catch (err) {
      setComposerError(err instanceof Error ? err.message : 'Request failed');
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggleSpeak = async () => {
    setVoiceMode(true);
    if (live.micActive) {
      live.pauseMic();
      return;
    }
    await live.startMic();
  };

  const handleEndVoiceConversation = () => {
    live.endConversation();
    setVoiceMode(false);
  };

  const handleBackToWorkspace = () => {
    setVoiceMode(false);
  };

  const statusBadgeText = live.speaking
    ? 'Speaking (24kHz Audio)'
    : live.micActive
      ? 'Listening (Gemini Live)'
      : activeProject
        ? activeProject.stage.replace(/_/g, ' ')
        : 'Ready to Listen';

  return (
    <div id="dashboard-grid" className={`clover-grid ${filesPanelOpen ? '' : 'files-closed'}`}>
      {/* Column 1: Left Glass Sidebar */}
      <ProjectSidebar
        ownerId={ownerId}
        authMode={authMode}
        googleClientId={googleClientId}
        signedInEmail={signedInEmail}
        darkMode={darkMode}
        voiceLang={voiceLang}
        projects={projects}
        selectedProjectId={selectedId}
        onSelectProject={(id) => {
          setSelectedId(id);
          void refreshAll(id);
        }}
        onNewProject={() => {
          setSelectedId(null);
          setActiveProject(null);
          setCenterView('conversation');
        }}
        onChangeOwner={(owner) => {
          setSelectedId(null);
          setOwnerId(owner);
        }}
        onToggleDarkMode={() => setDarkMode((prev) => !prev)}
        onChangeVoiceLang={setVoiceLang}
        onGoogleCredential={(idToken) => {
          setAuthBearerToken(idToken);
          void api.authMe(ownerId).then((me) => {
            setSignedInEmail(me.owner_id);
            setOwnerId(me.owner_id);
          });
        }}
        onSignOut={() => {
          setAuthBearerToken(null);
          setSignedInEmail(null);
        }}
      />

      {/* Column 2: Central Glass Conversation & Agent Stage */}
      <main className="glass-panel stage-panel">
        <header className="stage-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
            <h1 className="font-heading" style={{ margin: 0, fontSize: '1.22rem', fontWeight: 700 }}>
              {activeProject ? activeProject.name : 'Sutradhar Workspace'}
            </h1>

            <span className="pill purple" style={{ padding: '5px 12px', gap: 8 }}>
              <span className="voice-ripple-wrap">
                <span className="voice-ripple-1" />
                <span className="voice-ripple-2" />
                <span className="voice-ripple-core" />
              </span>
              <span style={{ textTransform: 'capitalize' }}>{statusBadgeText}</span>
            </span>

            <span className={`pill ${liveStatus === 'connected' ? 'green' : 'amber'}`}>
              SSE {liveStatus}
            </span>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div className="tab-bar">
              <button
                type="button"
                className={`tab-btn ${centerView === 'conversation' ? 'active' : ''}`}
                onClick={() => setCenterView('conversation')}
              >
                Conversation &amp; Pipeline
              </button>
              <button
                type="button"
                className={`tab-btn ${centerView === 'router' ? 'active' : ''}`}
                onClick={() => setCenterView('router')}
              >
                LLM Router
              </button>
              <button
                type="button"
                className={`tab-btn ${centerView === 'preview' ? 'active' : ''}`}
                onClick={() => setCenterView('preview')}
              >
                Preview &amp; Audit
              </button>
              <button
                type="button"
                className={`tab-btn ${centerView === 'architecture' ? 'active' : ''}`}
                onClick={() => setCenterView('architecture')}
              >
                Architecture
              </button>
            </div>

            <button
              id="toggle-files-btn"
              type="button"
              aria-expanded={filesPanelOpen}
              aria-controls="files-panel"
              aria-label="Toggle Your Files panel"
              title="Open or close Your Files"
              className={`tab-btn ${filesPanelOpen ? 'active' : ''}`}
              onClick={() => setFilesPanelOpen((prev) => !prev)}
            >
              <span id="toggle-files-icon" className="material-symbols-outlined" style={{ fontSize: 18 }}>
                {filesPanelOpen ? 'right_panel_close' : 'folder_open'}
              </span>
              <span>Your Files</span>
              <span className="pill purple mono" style={{ padding: '1px 6px', fontSize: '0.7rem' }}>
                {files.length}
              </span>
            </button>
          </div>
        </header>

        <div className="stage-body">
          {voiceMode ? (
            <ContinuousVoiceInterface
              ownerId={ownerId}
              projectId={activeProject?.id}
              uiState={live.uiState}
              micActive={live.micActive}
              muted={live.muted}
              speaking={live.speaking}
              audioLevel={live.audioLevel}
              sessionId={live.sessionId}
              voiceLang={voiceLang}
              liveError={live.liveError}
              transcripts={live.transcripts}
              blueprint={voiceBlueprint}
              onBlueprintGenerated={(bp) => {
                setVoiceBlueprint(bp);
                if (activeProject?.id) void refreshAll(activeProject.id);
              }}
              onToggleTalking={() => {
                if (live.micActive) {
                  live.pauseMic();
                } else {
                  void live.startMic();
                }
              }}
              onToggleMute={() => live.setMuted((prev) => !prev)}
              onEndConversation={handleEndVoiceConversation}
              onBackToWorkspace={handleBackToWorkspace}
            />
          ) : (
            <>
              {centerView === 'conversation' && (
            <>
              {/* Welcome State when no project selected */}
              {!activeProject && live.transcripts.length === 0 && (
                <div className="msg-assistant">
                  <div style={{ fontSize: '0.8rem', fontWeight: 700, color: 'var(--purple)', marginBottom: 6 }}>
                    Sutradhar Voice &amp; Engineering Concierge
                  </div>
                  <p style={{ margin: 0, lineHeight: 1.6, fontSize: '0.94rem' }}>
                    {voiceLang === 'hi'
                      ? 'Namaste! Apne app ka idea English, Hindi ya Hinglish mein batayein, ya Excel/PDF/UI screenshot attach karein. Main plan banaunga, approval ke baad ADK agents code aur QA karenge.'
                      : 'Describe what you want to build in English, Hindi, or Hinglish — or attach PRDs, Excel/Parquet datasets, UI screenshots, or read-only database connections below. Click Speak for real-time Gemini Live voice.'}
                  </p>
                </div>
              )}

              {/* Project Messages */}
              {activeProject?.messages.map((m) => {
                const isUser = m.role === 'user';
                return (
                  <div key={m.id} className={isUser ? 'msg-user' : 'msg-assistant'}>
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        gap: 10,
                        marginBottom: 5,
                        fontSize: '0.76rem',
                        fontWeight: 600,
                        color: isUser ? 'var(--text-muted)' : 'var(--purple)',
                      }}
                    >
                      <span>
                        {isUser ? `You (${m.source})` : 'Sutradhar Assistant'}
                      </span>
                      {m.armor_verdict && (
                        <span className={`pill ${m.armor_verdict.allowed ? 'green' : 'red'}`}>
                          Model Armor: {m.armor_verdict.allowed ? 'Clean' : 'Blocked'}
                        </span>
                      )}
                    </div>
                    <p style={{ margin: 0, lineHeight: 1.55, fontSize: '0.92rem' }}>{m.content}</p>
                    {!isUser && (
                      <div style={{ marginTop: 10 }}>
                        <button
                          type="button"
                          onClick={() => void handleListenReply(m.id, m.content)}
                          style={{
                            minHeight: 38,
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 6,
                            borderRadius: 12,
                            background: 'var(--accent-soft)',
                            border: '1px solid var(--border)',
                            padding: '6px 12px',
                            fontSize: '0.8rem',
                            fontWeight: 600,
                            color: 'var(--accent)',
                            cursor: 'pointer',
                          }}
                        >
                          <span className="material-symbols-outlined" style={{ fontSize: 17 }}>
                            volume_up
                          </span>
                          <span>
                            {playingMessageId === m.id ? 'Playing...' : 'Listen to Reply'}
                          </span>
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}

              {/* Real-time Gemini Live Transcripts */}
              {live.transcripts.map((t) => (
                <div key={t.id} className={t.role === 'user' ? 'msg-user' : 'msg-assistant'}>
                  <div
                    style={{
                      fontSize: '0.76rem',
                      fontWeight: 600,
                      color: t.role === 'user' ? 'var(--text-muted)' : 'var(--purple)',
                      marginBottom: 4,
                    }}
                  >
                    {t.role === 'user' ? 'You (Live Voice)' : 'Sutradhar (Gemini Live)'}
                  </div>
                  <p style={{ margin: 0, lineHeight: 1.55, fontSize: '0.92rem' }}>{t.text}</p>
                </div>
              ))}

              {live.liveError && <div className="pill red">{live.liveError}</div>}

              {activeProject && (
                <>
                  <ContextClarificationPanel
                    ownerId={ownerId}
                    project={activeProject}
                    onUpdated={(proj) => {
                      setActiveProject(proj);
                      void refreshAll(proj.id);
                    }}
                  />
                  <PlanApprovalPanel
                    ownerId={ownerId}
                    project={activeProject}
                    onUpdated={(proj) => {
                      setActiveProject(proj);
                      void refreshAll(proj.id);
                    }}
                  />
                  <AgentPipelinePanel
                    ownerId={ownerId}
                    project={activeProject}
                    files={files}
                    liveCodingLogs={liveCodingLogs}
                    onOpenFiles={() => setFilesPanelOpen(true)}
                    onUpdated={(proj) => {
                      setActiveProject(proj);
                      void refreshAll(proj.id);
                    }}
                  />
                </>
              )}
            </>
          )}

          {centerView === 'router' && (
            <RouterMonitorPanel
              ownerId={ownerId}
              snapshot={routerSnapshot}
              routingLogs={routingLogs}
              onRefresh={() => void refreshAll(selectedId)}
            />
          )}

          {centerView === 'preview' &&
            (activeProject ? (
              <WorkspacePreviewPanel
                ownerId={ownerId}
                project={activeProject}
                files={files}
                auditLogs={auditLogs}
                onUpdated={(proj) => {
                  setActiveProject(proj);
                  void refreshAll(proj.id);
                }}
              />
            ) : (
              <div className="card">Select or create a project to inspect live preview and audit logs.</div>
            ))}

          {centerView === 'architecture' && <ArchitectureDiagram stage={activeProject?.stage} />}
            </>
          )}
        </div>

        {/* Bottom Glass Composer Bar + Multimodal Attach Drawer */}
        {!voiceMode && (
          <form className="stage-composer" onSubmit={handleComposerSubmit}>
          {showAttachDrawer && (
            <div
              style={{
                borderRadius: 14,
                background: 'var(--bg)',
                border: '1px solid var(--border)',
                padding: 12,
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
            >
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <input
                  className="input"
                  style={{ width: 210 }}
                  value={appName}
                  onChange={(e) => setAppName(e.target.value)}
                  placeholder="Project name"
                />
                <label className="btn" style={{ padding: '6px 12px', fontSize: '0.8rem' }}>
                  <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                    attach_file
                  </span>
                  Upload Files (Excel/Parquet/PDF/DOCX/PPTX/UI)
                  <input
                    type="file"
                    multiple
                    accept=".png,.jpg,.jpeg,.webp,.pdf,.doc,.docx,.ppt,.pptx,.xlsx,.xlsm,.xls,.csv,.json,.parquet,.txt,.md"
                    style={{ display: 'none' }}
                    onChange={handleFilePick}
                  />
                </label>
              </div>

              {selectedFiles.map((f, idx) => (
                <div key={`${f.name}-${idx}`} style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <span className="pill purple mono">{f.name}</span>
                  <input
                    className="input"
                    style={{ flex: 1, padding: '5px 8px', fontSize: '0.78rem' }}
                    placeholder="Optional: what is this file? (e.g., inventory database)"
                    value={fileDescriptions[idx] ?? ''}
                    onChange={(e) =>
                      setFileDescriptions((prev) =>
                        prev.map((d, i) => (i === idx ? e.target.value : d))
                      )
                    }
                  />
                  <button
                    type="button"
                    className="btn btn-danger"
                    style={{ padding: '4px 8px' }}
                    onClick={() => {
                      setSelectedFiles((prev) => prev.filter((_, i) => i !== idx));
                      setFileDescriptions((prev) => prev.filter((_, i) => i !== idx));
                    }}
                  >
                    ×
                  </button>
                </div>
              ))}

              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                <select
                  className="input"
                  style={{ width: 120, padding: '5px 8px', fontSize: '0.78rem' }}
                  value={dbEngine}
                  onChange={(e) => setDbEngine(e.target.value)}
                >
                  <option value="postgresql">PostgreSQL</option>
                  <option value="mysql">MySQL</option>
                  <option value="bigquery">BigQuery</option>
                  <option value="sqlite">SQLite</option>
                </select>
                <input
                  className="input"
                  style={{ flex: 1, minWidth: 160, padding: '5px 8px', fontSize: '0.78rem' }}
                  value={dbConn}
                  onChange={(e) => setDbConn(e.target.value)}
                  placeholder="Optional read-only DB URI (credentials redacted)"
                />
                <input
                  className="input"
                  style={{ width: 170, padding: '5px 8px', fontSize: '0.78rem' }}
                  value={dbDesc}
                  onChange={(e) => setDbDesc(e.target.value)}
                  placeholder="DB purpose"
                />
              </div>
            </div>
          )}

          {composerError && <div className="pill red">{composerError}</div>}

          <div className="composer-bar">
            <button
              type="button"
              className="btn"
              style={{ border: 'none', padding: '6px 8px', background: 'transparent' }}
              onClick={() => setShowAttachDrawer((prev) => !prev)}
              title="Attach files or connect database"
            >
              <span className="material-symbols-outlined" style={{ color: 'var(--accent)' }}>
                add_circle
              </span>
            </button>

            <input
              type="text"
              className="composer-input"
              value={composerText}
              onChange={(e) => setComposerText(e.target.value)}
              placeholder={
                voiceLang === 'hi'
                  ? 'Speak dabayein ya apna idea yahan likhein (Hindi/Hinglish/English)...'
                  : 'Tap Speak to talk, or describe your app here...'
              }
              aria-label="Ask Sutradhar"
            />

            {composerText.trim() && (
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting}
                style={{ minHeight: 42, borderRadius: 12 }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
                  send
                </span>
                <span>{submitting ? 'Processing...' : 'Build'}</span>
              </button>
            )}

            <button
              type="button"
              className={`speak-btn-luminous ${live.micActive ? 'recording' : ''}`}
              onClick={() => void handleToggleSpeak()}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                {live.micActive ? 'mic_off' : 'mic'}
              </span>
              <span>{live.micActive ? 'Stop' : 'Speak'}</span>
            </button>
          </div>
        </form>
        )}
      </main>

      {/* Column 3: Right-hand Glass Artifact & Files Panel */}
      {filesPanelOpen && (
        <RightFilesPanel
          ownerId={ownerId}
          project={activeProject}
          files={files}
          auditLogs={auditLogs}
        />
      )}
    </div>
  );
}
export default App;
