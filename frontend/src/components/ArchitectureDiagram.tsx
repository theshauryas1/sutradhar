import { Network } from 'lucide-react';
import type { ProjectStage } from '../types';

interface Props {
  stage?: ProjectStage;
}

const LAYERS = [
  {
    id: 1,
    title: '1. User Interaction & Auth',
    stages: ['interaction'],
    nodes: ['Google OAuth / Identity Platform', 'Gemini Live API (gemini-3.8-live)', 'Model Armor Input Screening'],
  },
  {
    id: 15,
    title: '1b. Multimodal Input Pipeline',
    stages: ['ingesting_context', 'awaiting_context_clarification'],
    nodes: [
      'Ingestion (Cloud Storage / Local)',
      'English / Hindi / Hinglish Intent',
      'Parsers: Excel, PDF, DOCX, PPTX, Image, DB',
      'HITL Clarification Gate -> Unified Context',
    ],
  },
  {
    id: 2,
    title: '2. Planning & Approval',
    stages: ['planning', 'awaiting_plan_approval'],
    nodes: ['Planning Agent (Google ADK)', 'Requirements & Architecture Draft', 'Human Gate: Owner approves plan?'],
  },
  {
    id: 3,
    title: '3. Google ADK — Orchestration',
    stages: ['orchestrating', 'coding', 'qa_testing'],
    nodes: [
      'Engineering Manager',
      'Coding Agent (gemini-4-neon)',
      'Data Analytics (gemini-4-hydrogen)',
      'Independent QA (gemini-3.8-flash)',
      'Security Manager (gemini-4-carbon)',
      'DevOps / Deployment Agent',
    ],
  },
  {
    id: 4,
    title: '4. Central LLM Gateway & Router',
    stages: ['planning', 'coding', 'qa_testing', 'security_review', 'paused_model_unavailable'],
    nodes: [
      'Central LLM Gateway',
      'Model Router (P ∩ F = ∅)',
      'Health / Quota / Latency Checks',
      'Automatic Fallback Selection',
    ],
  },
  {
    id: 5,
    title: '5. MCP Tool Infrastructure',
    stages: ['coding', 'qa_testing', 'security_review', 'building'],
    nodes: [
      'Google ADK MCP Clients',
      'Workspace Filesystem & Sandbox MCP',
      'Deploy / Cloud Build MCP',
      'Data / Firestore MCP',
    ],
  },
  {
    id: 6,
    title: '6. Security & Governance',
    stages: ['security_review', 'interaction', 'awaiting_deploy_approval'],
    nodes: ['Model Armor Screening', 'Cloud IAM / Workspace Isolation', 'Secret Manager & Redaction', 'Cloud Audit Logs'],
  },
  {
    id: 7,
    title: '7. Build, Preview & Deployment',
    stages: ['building', 'preview_ready', 'awaiting_deploy_approval', 'deployed'],
    nodes: [
      'Cloud Build + Artifact Registry',
      'Cloud Run Temporary Preview (24h TTL)',
      'Human Gate: Owner approves deploy?',
      'Cloud Run Production Deployment',
    ],
  },
  {
    id: 8,
    title: '8. Data & Observability',
    stages: ['orchestrating', 'coding', 'qa_testing', 'deployed'],
    nodes: ['SQLite / Firestore State', 'Local / Cloud Storage Artifacts', 'Cloud Monitoring & Logging', 'Live Sutradhar Dashboard'],
  },
];

export function ArchitectureDiagram({ stage }: Props) {
  return (
    <div className="card">
      <div className="card-header">
        <h2 className="card-title">
          <Network size={18} color="#38bdf8" />
          Sutradhar 8-Layer Google Cloud Architecture (Live Stage Highlighted)
        </h2>
        <span className="pill blue">Current Stage: {stage ?? 'idle'}</span>
      </div>
      <div className="arch-grid">
        {LAYERS.map((layer) => {
          const isActive = stage ? layer.stages.includes(stage) : false;
          return (
            <div key={layer.id} className={`arch-layer ${isActive ? 'active' : ''}`}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <strong style={{ fontSize: '0.82rem', color: isActive ? '#38bdf8' : '#e2e8f0' }}>
                  {layer.title}
                </strong>
                {isActive && <span className="pill green">ACTIVE</span>}
              </div>
              {layer.nodes.map((node) => (
                <div key={node} className="arch-node">
                  {node}
                </div>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
