import { useState } from 'react';
import { api } from '../api';
import type { LiveTranscriptItem, VoiceUIState } from '../hooks/useGeminiLive';
import type { VoiceBlueprint } from '../types';

interface Props {
  ownerId: string;
  projectId?: string;
  uiState: VoiceUIState;
  micActive: boolean;
  muted: boolean;
  speaking: boolean;
  audioLevel: number;
  sessionId: string | null;
  voiceLang: 'en' | 'hi';
  liveError: string | null;
  transcripts: LiveTranscriptItem[];
  blueprint: VoiceBlueprint | null;
  onBlueprintGenerated: (bp: VoiceBlueprint) => void;
  onToggleTalking: () => void;
  onToggleMute: () => void;
  onEndConversation: () => void;
  onBackToWorkspace: () => void;
}

const STATE_LABELS: Record<VoiceUIState, string> = {
  idle: 'Paused — ready when you are',
  connecting: 'Connecting to Gemini Live...',
  listening: 'Listening to you',
  processing: 'Understanding & routing...',
  speaking: 'Sutradhar is speaking',
  interrupted: 'Interrupted — listening...',
  reconnecting: 'Reconnecting session...',
  error: 'Voice connection error',
};

function downloadText(filename: string, content: string) {
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function ContinuousVoiceInterface({
  ownerId,
  projectId,
  uiState,
  micActive,
  muted,
  speaking,
  audioLevel,
  sessionId,
  voiceLang,
  liveError,
  transcripts,
  blueprint,
  onBlueprintGenerated,
  onToggleTalking,
  onToggleMute,
  onEndConversation,
  onBackToWorkspace,
}: Props) {
  const [voiceTab, setVoiceTab] = useState<'orb' | 'files'>('orb');
  const [generating, setGenerating] = useState(false);
  const [bpError, setBpError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const latest = transcripts[transcripts.length - 1];

  const statusText =
    uiState === 'listening' && muted ? 'Microphone muted' : STATE_LABELS[uiState];

  const headline = latest
    ? `"${latest.text}"`
    : voiceLang === 'hi'
      ? '"Aap aaj kya banana chahte hain?"'
      : '"What would you like to build today?"';

  const subtext =
    uiState === 'speaking'
      ? 'Responding via Gemini Live 24kHz voice. Speak anytime to interrupt.'
      : uiState === 'reconnecting'
        ? 'Restoring your voice session automatically with preserved context...'
        : uiState === 'listening'
          ? 'Continuous voice active. Speak naturally in English, Hindi, or Hinglish.'
          : 'Tap Resume Talking to continue, or End Conversation when finished.';

  const pillTone =
    uiState === 'error'
      ? 'red'
      : uiState === 'reconnecting' || uiState === 'interrupted'
        ? 'amber'
        : uiState === 'speaking' || uiState === 'processing'
          ? 'purple'
          : uiState === 'listening' && !muted
            ? 'blue'
            : '';

  const handleGenerateBlueprint = async () => {
    setGenerating(true);
    setBpError(null);
    try {
      const bp = await api.generateVoiceBlueprint(
        transcripts.map((t) => ({ role: t.role, text: t.text })),
        projectId,
        undefined,
        voiceLang,
        ownerId
      );
      onBlueprintGenerated(bp);
    } catch (err) {
      setBpError(err instanceof Error ? err.message : 'Failed to build blueprint');
    } finally {
      setGenerating(false);
    }
  };

  const handleOpenFilesTab = () => {
    setVoiceTab('files');
    if (!blueprint && !generating) {
      void handleGenerateBlueprint();
    }
  };

  const handleCopy = async (key: string, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1500);
  };

  return (
    <div
      style={{
        flex: 1,
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        padding: '20px 24px',
        minHeight: 540,
        gap: 16,
      }}
    >
      {/* Top Bar: Back + Voice Tabs (Voice Orb | Files & Architecture) + Status */}
      <div
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 12,
          flexWrap: 'wrap',
        }}
      >
        <button
          type="button"
          className="btn"
          onClick={onBackToWorkspace}
          style={{ borderRadius: 999, padding: '7px 14px' }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
            arrow_back
          </span>
          <span>Back to Workspace</span>
        </button>

        <div className="tab-bar">
          <button
            type="button"
            className={`tab-btn ${voiceTab === 'orb' ? 'active' : ''}`}
            onClick={() => setVoiceTab('orb')}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
              graphic_eq
            </span>
            <span>Voice Conversation</span>
          </button>
          <button
            type="button"
            className={`tab-btn ${voiceTab === 'files' ? 'active' : ''}`}
            onClick={handleOpenFilesTab}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
              account_tree
            </span>
            <span>Files &amp; Architecture</span>
            {blueprint && (
              <span className="pill purple mono" style={{ padding: '1px 6px', fontSize: '0.68rem' }}>
                2
              </span>
            )}
          </button>
        </div>

        <span
          role="status"
          aria-live="polite"
          className={`pill ${pillTone}`}
          style={{ padding: '6px 14px', fontSize: '0.8rem', gap: 8 }}
        >
          <span
            style={{
              width: 9,
              height: 9,
              borderRadius: 999,
              background:
                uiState === 'error'
                  ? '#dc2626'
                  : uiState === 'speaking'
                    ? '#6d28d9'
                    : uiState === 'listening' && !muted
                      ? '#1d4ed8'
                      : 'var(--text-dim)',
            }}
          />
          <span>{statusText}</span>
        </span>
      </div>

      {/* Tab 1: Voice Orb & Live Captions */}
      {voiceTab === 'orb' && (
        <>
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              textAlign: 'center',
              gap: 24,
              maxWidth: 580,
              margin: '16px auto',
            }}
          >
            <div
              style={{
                position: 'relative',
                width: 224,
                height: 224,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <div
                className={micActive && !muted ? 'orb-listening' : 'orb-idle'}
                style={{
                  position: 'absolute',
                  inset: 0,
                  borderRadius: 999,
                  background: speaking
                    ? 'var(--purple-soft)'
                    : micActive && !muted
                      ? '#c0cdff'
                      : 'var(--bg-inset)',
                }}
              />
              <div
                className="orb-idle"
                style={{
                  position: 'absolute',
                  inset: 22,
                  borderRadius: 999,
                  background: speaking ? '#6d28d9' : '#3b66d4',
                  opacity: 0.24,
                }}
              />
              <div
                style={{
                  position: 'relative',
                  width: 132,
                  height: 132,
                  borderRadius: 999,
                  background:
                    uiState === 'error'
                      ? '#dc2626'
                      : speaking
                        ? '#6d28d9'
                        : '#194cba',
                  color: '#ffffff',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  transform: `scale(${1 + (speaking ? 0.1 : audioLevel * 0.18)})`,
                  transition: 'transform 80ms linear',
                  boxShadow: '0 14px 30px -8px rgba(25, 76, 186, 0.45)',
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 50 }}>
                  graphic_eq
                </span>
              </div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
              <h2
                className="font-serif-display"
                style={{
                  margin: 0,
                  fontSize: 'clamp(1.85rem, 3.2vw, 2.45rem)',
                  lineHeight: 1.18,
                  fontWeight: 400,
                  letterSpacing: '-0.02em',
                }}
              >
                {headline}
              </h2>
              <p
                style={{
                  margin: 0,
                  fontSize: '0.96rem',
                  lineHeight: 1.55,
                  color: 'var(--text-muted)',
                  maxWidth: 480,
                }}
              >
                {subtext}
              </p>
              {liveError && <div className="pill red">{liveError}</div>}
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', justifyContent: 'center' }}>
              <button
                id="voice-toggle-btn"
                type="button"
                onClick={onToggleTalking}
                className="btn"
                style={{
                  borderRadius: 999,
                  border: 'none',
                  padding: '12px 24px',
                  background: micActive ? '#eff6ff' : '#194cba',
                  color: micActive ? '#194cba' : '#ffffff',
                  minHeight: 48,
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 20 }}>
                  {micActive ? 'pause' : 'mic'}
                </span>
                <span>{micActive ? 'Pause Mic' : 'Resume Talking'}</span>
              </button>

              <button
                id="mute-btn"
                type="button"
                aria-label={muted ? 'Unmute microphone' : 'Mute microphone'}
                onClick={onToggleMute}
                className="btn"
                style={{
                  width: 50,
                  height: 50,
                  borderRadius: 999,
                  padding: 0,
                  background: muted ? 'rgba(220, 38, 38, 0.14)' : 'var(--bg)',
                  color: muted ? 'var(--red)' : 'var(--text)',
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 22 }}>
                  {muted ? 'mic_off' : 'mic'}
                </span>
              </button>

              <button
                id="end-voice-btn"
                type="button"
                onClick={onEndConversation}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: 8,
                  borderRadius: 999,
                  border: 'none',
                  padding: '12px 24px',
                  fontFamily: 'var(--font-heading)',
                  fontWeight: 600,
                  fontSize: '0.92rem',
                  cursor: 'pointer',
                  background: '#ffd6d6',
                  color: '#93000a',
                  minHeight: 48,
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 20 }}>
                  call_end
                </span>
                <span>End Conversation</span>
              </button>
            </div>

            <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)', fontWeight: 500 }}>
              Session: {sessionId ?? 'gemini-3.8-live'} • Interrupt anytime • Switch to Files &amp; Architecture to generate your diagram
            </span>
          </div>
        </>
      )}

      {/* Tab 2: Voice Files, Architecture & Input -> Output Flowchart */}
      {voiceTab === 'files' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16, flex: 1, overflowY: 'auto' }}>
          <div className="card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
            <div>
              <h3 className="font-heading" style={{ margin: 0, fontSize: '1rem', fontWeight: 700 }}>
                {blueprint ? blueprint.title : 'Voice Discussion Architecture & Flowchart'}
              </h3>
              <p style={{ margin: '4px 0 0', fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                {blueprint
                  ? blueprint.summary
                  : 'Generates a complete architecture explanation and input-to-output flowchart from your voice discussion.'}
              </p>
            </div>
            <button
              type="button"
              className="btn btn-purple"
              disabled={generating}
              onClick={() => void handleGenerateBlueprint()}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
                auto_awesome
              </span>
              <span>{generating ? 'Generating Blueprint...' : 'Generate / Refresh from Discussion'}</span>
            </button>
          </div>

          {bpError && <div className="pill red">{bpError}</div>}

          {blueprint && (
            <>
              {/* Visual Input -> Output Flowchart */}
              <div className="card">
                <div className="card-header">
                  <h4 className="card-title">
                    <span className="material-symbols-outlined" style={{ color: 'var(--accent)' }}>
                      account_tree
                    </span>
                    Input → Output Execution Flowchart
                  </h4>
                  <span className="pill blue">{blueprint.input_to_output_steps.length} stages</span>
                </div>

                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))',
                    gap: 12,
                  }}
                >
                  {blueprint.input_to_output_steps.map((s) => (
                    <div
                      key={s.step}
                      style={{
                        background: 'var(--bg-inset)',
                        border: '1px solid var(--border)',
                        borderRadius: 14,
                        padding: 12,
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 6,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <span className="pill purple">Step {s.step}</span>
                        <span className="mono" style={{ fontSize: '0.72rem', color: 'var(--accent)' }}>
                          {s.component}
                        </span>
                      </div>
                      <strong className="font-heading" style={{ fontSize: '0.88rem' }}>
                        {s.stage}
                      </strong>
                      <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)' }}>
                        <strong>Input:</strong> {s.input_data}
                      </div>
                      <div style={{ fontSize: '0.76rem' }}>
                        <strong>Process:</strong> {s.action}
                      </div>
                      <div style={{ fontSize: '0.76rem', color: 'var(--green)' }}>
                        <strong>Output:</strong> {s.output_data}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Architecture Layers Explanation */}
              <div className="card">
                <div className="card-header">
                  <h4 className="card-title">
                    <span className="material-symbols-outlined" style={{ color: 'var(--purple)' }}>
                      layers
                    </span>
                    Architecture Breakdown
                  </h4>
                  {blueprint.model_used && <span className="pill mono">{blueprint.model_used}</span>}
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {blueprint.architecture_layers.map((layer) => (
                    <div
                      key={layer.layer}
                      style={{
                        background: 'var(--bg-inset)',
                        border: '1px solid var(--border)',
                        borderRadius: 12,
                        padding: '10px 12px',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                        <strong className="font-heading" style={{ fontSize: '0.86rem' }}>
                          {layer.layer}
                        </strong>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          {layer.components.map((c) => (
                            <span key={c} className="pill blue" style={{ fontSize: '0.7rem' }}>
                              {c}
                            </span>
                          ))}
                        </div>
                      </div>
                      <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: 4 }}>
                        {layer.responsibility}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Generated Files (architecture-blueprint.md & flowchart.mmd) */}
              <div className="grid-2">
                <div className="card">
                  <div className="card-header">
                    <span className="mono" style={{ fontWeight: 700 }}>
                      docs/architecture-blueprint.md
                    </span>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: '4px 10px', fontSize: '0.76rem' }}
                        onClick={() => void handleCopy('md', blueprint.markdown_doc)}
                      >
                        {copiedKey === 'md' ? 'Copied!' : 'Copy'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary"
                        style={{ padding: '4px 10px', fontSize: '0.76rem' }}
                        onClick={() => downloadText('architecture-blueprint.md', blueprint.markdown_doc)}
                      >
                        Download
                      </button>
                    </div>
                  </div>
                  <pre className="code-viewer">{blueprint.markdown_doc}</pre>
                </div>

                <div className="card">
                  <div className="card-header">
                    <span className="mono" style={{ fontWeight: 700 }}>
                      docs/flowchart.mmd
                    </span>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: '4px 10px', fontSize: '0.76rem' }}
                        onClick={() => void handleCopy('mmd', blueprint.mermaid_flowchart)}
                      >
                        {copiedKey === 'mmd' ? 'Copied!' : 'Copy'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary"
                        style={{ padding: '4px 10px', fontSize: '0.76rem' }}
                        onClick={() => downloadText('flowchart.mmd', blueprint.mermaid_flowchart)}
                      >
                        Download
                      </button>
                    </div>
                  </div>
                  <pre className="code-viewer">{blueprint.mermaid_flowchart}</pre>
                </div>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
