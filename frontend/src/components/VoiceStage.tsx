import type { LiveTranscriptItem } from '../hooks/useGeminiLive';

interface Props {
  micActive: boolean;
  speaking: boolean;
  muted: boolean;
  connected: boolean;
  audioLevel: number;
  voiceLang: 'en' | 'hi';
  liveError: string | null;
  transcripts: LiveTranscriptItem[];
  onToggleTalking: () => void;
  onToggleMute: () => void;
  onExitVoiceMode: () => void;
}

export function VoiceStage({
  micActive,
  speaking,
  muted,
  connected,
  audioLevel,
  voiceLang,
  liveError,
  transcripts,
  onToggleTalking,
  onToggleMute,
  onExitVoiceMode,
}: Props) {
  const latest = transcripts[transcripts.length - 1];

  const statusText = speaking
    ? 'Sutradhar is speaking'
    : micActive
      ? muted
        ? 'Microphone muted'
        : 'Listening to you'
      : connected
        ? 'Paused — ready when you are'
        : 'Ready to connect';

  const headline = latest
    ? `"${latest.text}"`
    : voiceLang === 'hi'
      ? '"Aap aaj kya banana chahte hain?"'
      : '"What would you like to build today?"';

  const subtext = speaking
    ? 'Responding via Gemini Live 24kHz voice. Speak anytime to interrupt.'
    : micActive
      ? 'Sutradhar is listening. Speak naturally, or tap Stop Talking when finished.'
      : 'Tap Start Talking whenever you want to speak.';

  return (
    <div
      style={{
        flex: 1,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '28px 24px',
        minHeight: 540,
      }}
    >
      {/* Top Status Cue + Back Button */}
      <div
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 12,
        }}
      >
        <button
          type="button"
          className="btn"
          onClick={onExitVoiceMode}
          style={{ borderRadius: 999, padding: '7px 14px' }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
            arrow_back
          </span>
          <span>Back to Workspace</span>
        </button>

        <span
          role="status"
          aria-live="polite"
          className={`pill ${micActive && !muted ? 'blue' : speaking ? 'purple' : ''}`}
          style={{ padding: '6px 14px', fontSize: '0.8rem', gap: 8 }}
        >
          <span
            style={{
              width: 9,
              height: 9,
              borderRadius: 999,
              background:
                speaking
                  ? '#6d28d9'
                  : micActive && !muted
                    ? '#1d4ed8'
                    : 'var(--text-dim)',
            }}
          />
          <span>{statusText}</span>
        </span>

        <div style={{ width: 130 }} />
      </div>

      {/* Central Voice Visualizer & Live Serif Caption */}
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          textAlign: 'center',
          gap: 28,
          maxWidth: 560,
          margin: '24px 0',
        }}
      >
        <div
          style={{
            position: 'relative',
            width: 240,
            height: 240,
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
              inset: 24,
              borderRadius: 999,
              background: speaking ? '#6d28d9' : '#3b66d4',
              opacity: 0.24,
            }}
          />
          <div
            style={{
              position: 'relative',
              width: 138,
              height: 138,
              borderRadius: 999,
              background: speaking ? '#6d28d9' : '#194cba',
              color: '#ffffff',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              transform: `scale(${1 + (speaking ? 0.1 : audioLevel * 0.18)})`,
              transition: 'transform 80ms linear',
              boxShadow: '0 14px 30px -8px rgba(25, 76, 186, 0.45)',
            }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 52 }}>
              graphic_eq
            </span>
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
          <h2
            className="font-serif-display"
            style={{
              margin: 0,
              fontSize: 'clamp(1.85rem, 3.2vw, 2.5rem)',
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
              fontSize: '0.98rem',
              lineHeight: 1.55,
              color: 'var(--text-muted)',
              maxWidth: 460,
            }}
          >
            {subtext}
          </p>
          {liveError && <div className="pill red">{liveError}</div>}
        </div>
      </div>

      {/* Simple One-Touch Voice Controls */}
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <button
            id="voice-toggle-btn"
            type="button"
            onClick={onToggleTalking}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 10,
              borderRadius: 999,
              border: 'none',
              padding: '13px 28px',
              fontFamily: 'var(--font-heading)',
              fontWeight: 600,
              fontSize: '0.94rem',
              cursor: 'pointer',
              background: micActive ? '#ffd6d6' : '#194cba',
              color: micActive ? '#93000a' : '#ffffff',
              boxShadow: '0 8px 20px -6px rgba(15, 23, 42, 0.25)',
            }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 20 }} aria-hidden="true">
              {micActive ? 'stop' : 'mic'}
            </span>
            <span>{micActive ? 'Stop Talking' : 'Start Talking'}</span>
          </button>

          <button
            id="mute-btn"
            type="button"
            aria-label={muted ? 'Unmute microphone' : 'Mute microphone'}
            onClick={onToggleMute}
            className="btn"
            style={{
              width: 52,
              height: 52,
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
        </div>

        <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)', fontWeight: 500 }}>
          One tap to start or stop • No typing needed
        </span>
      </div>
    </div>
  );
}
