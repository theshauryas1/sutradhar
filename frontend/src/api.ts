import type {
  ArmorVerdict,
  AuditLogEntry,
  ModelHealthState,
  ProjectRecord,
  RouterSnapshot,
  RoutingLogEntry,
  VoiceBlueprint,
} from './types';

const DEFAULT_OWNER = 'owner@sutradhar.local';
let authBearerToken: string | null = null;

export function setAuthBearerToken(token: string | null): void {
  authBearerToken = token;
}

function buildAuthHeaders(ownerId: string, base?: HeadersInit): Headers {
  const headers = new Headers(base);
  headers.set('X-Sutradhar-User', ownerId);
  if (authBearerToken) {
    headers.set('Authorization', `Bearer ${authBearerToken}`);
  }
  return headers;
}

async function apiFetch<T>(
  path: string,
  ownerId: string = DEFAULT_OWNER,
  init?: RequestInit
): Promise<T> {
  const headers = buildAuthHeaders(ownerId, init?.headers);
  if (init?.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const payload = (await resp.json()) as { detail?: string };
      if (payload.detail) detail = payload.detail;
    } catch {
      // ignore non-JSON error
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const api = {
  authConfig: () =>
    apiFetch<{ auth_mode: string; google_oauth_client_id?: string | null }>(
      '/api/auth/config',
      DEFAULT_OWNER
    ),

  authMe: (ownerId = DEFAULT_OWNER) =>
    apiFetch<{ owner_id: string; auth_mode: string; provider: string }>(
      '/api/auth/me',
      ownerId
    ),

  health: (ownerId = DEFAULT_OWNER) =>
    apiFetch<{
      status: string;
      auth_mode: string;
      storage_backend: string;
      armor_backend: string;
      live_voice_model: string;
    }>('/api/health', ownerId),

  listProjects: (ownerId = DEFAULT_OWNER) =>
    apiFetch<ProjectRecord[]>('/api/projects', ownerId),

  createProject: (name: string, prompt: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<ProjectRecord>('/api/projects', ownerId, {
      method: 'POST',
      body: JSON.stringify({ name, prompt, source: 'text' }),
    }),

  createProjectMultimodal: async (
    name: string,
    prompt: string,
    files: File[],
    descriptions: string[],
    databases: Array<{ engine: string; connection_string: string; description?: string }>,
    ownerId = DEFAULT_OWNER
  ): Promise<ProjectRecord> => {
    const form = new FormData();
    form.append('name', name);
    form.append('prompt', prompt);
    form.append('source', 'multimodal');
    form.append('file_descriptions_json', JSON.stringify(descriptions));
    form.append('databases_json', JSON.stringify(databases));
    for (const f of files) {
      form.append('files', f);
    }
    const resp = await fetch('/api/projects/ingest', {
      method: 'POST',
      headers: buildAuthHeaders(ownerId),
      body: form,
    });
    if (!resp.ok) {
      let detail = resp.statusText;
      try {
        const payload = (await resp.json()) as { detail?: string };
        if (payload.detail) detail = payload.detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }
    return (await resp.json()) as ProjectRecord;
  },

  clarifyContext: (
    projectId: string,
    answers: Record<string, string>,
    ownerId = DEFAULT_OWNER
  ) =>
    apiFetch<ProjectRecord>(`/api/projects/${projectId}/context/clarify`, ownerId, {
      method: 'POST',
      body: JSON.stringify({ answers }),
    }),

  getProject: (projectId: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<ProjectRecord>(`/api/projects/${projectId}`, ownerId),

  revisePlan: (projectId: string, feedback: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<ProjectRecord>(`/api/projects/${projectId}/plan/revise`, ownerId, {
      method: 'POST',
      body: JSON.stringify({ feedback }),
    }),

  approvePlan: (projectId: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<ProjectRecord>(`/api/projects/${projectId}/plan/approve`, ownerId, {
      method: 'POST',
    }),

  resumeProject: (projectId: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<ProjectRecord>(`/api/projects/${projectId}/resume`, ownerId, {
      method: 'POST',
    }),

  approveDeploy: (
    projectId: string,
    approved: boolean,
    feedback?: string,
    ownerId = DEFAULT_OWNER
  ) =>
    apiFetch<ProjectRecord>(`/api/projects/${projectId}/deploy/approve`, ownerId, {
      method: 'POST',
      body: JSON.stringify({ approved, feedback }),
    }),

  listFiles: (projectId: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<{ project_id: string; files: string[] }>(
      `/api/projects/${projectId}/files`,
      ownerId
    ),

  readFile: async (
    projectId: string,
    filePath: string,
    ownerId = DEFAULT_OWNER
  ): Promise<string> => {
    const resp = await fetch(`/api/projects/${projectId}/files/${filePath}`, {
      headers: buildAuthHeaders(ownerId),
    });
    if (!resp.ok) throw new Error('Failed to load file');
    return resp.text();
  },

  downloadZip: async (
    projectId: string,
    appName: string,
    ownerId = DEFAULT_OWNER
  ): Promise<void> => {
    const resp = await fetch(`/api/projects/${projectId}/download`, {
      headers: buildAuthHeaders(ownerId),
    });
    if (!resp.ok) throw new Error('Failed to download ZIP archive');
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    const safe = appName.replace(/[^a-zA-Z0-9_-]+/g, '-').toLowerCase() || projectId;
    a.download = `${safe}.zip`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  getRoutingLogs: (projectId: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<RoutingLogEntry[]>(
      `/api/projects/${projectId}/routing-logs`,
      ownerId
    ),

  getAuditLogs: (projectId: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<AuditLogEntry[]>(
      `/api/projects/${projectId}/audit-logs`,
      ownerId
    ),

  getMemory: (ownerId = DEFAULT_OWNER) =>
    apiFetch<{ owner_id: string; summary: string; updated_at: string }>('/api/memory', ownerId),

  saveMemory: (summary: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<{ owner_id: string; summary: string; updated_at: string }>('/api/memory', ownerId, {
      method: 'PUT',
      body: JSON.stringify({ summary }),
    }),

  deleteMemory: (ownerId = DEFAULT_OWNER) =>
    apiFetch<{ status: string; owner_id: string }>('/api/memory', ownerId, {
      method: 'DELETE',
    }),

  getRouterSnapshot: (ownerId = DEFAULT_OWNER) =>
    apiFetch<RouterSnapshot>('/api/router/snapshot', ownerId),

  toggleChaos: (
    modelId: string,
    down: boolean,
    reason?: string,
    ownerId = DEFAULT_OWNER
  ) =>
    apiFetch<ModelHealthState>(`/api/router/chaos/${modelId}`, ownerId, {
      method: 'POST',
      body: JSON.stringify({ down, reason }),
    }),

  resetModel: (modelId: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<ModelHealthState>(`/api/router/reset/${modelId}`, ownerId, {
      method: 'POST',
    }),

  screenText: (text: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<ArmorVerdict>('/api/armor/screen', ownerId, {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),

  synthesizeSpeech: (text: string, language: string, ownerId = DEFAULT_OWNER) =>
    apiFetch<{ audio_base64: string; mime_type: string; model: string }>(
      '/api/voice/tts',
      ownerId,
      {
        method: 'POST',
        body: JSON.stringify({ text, language }),
      }
    ),

  generateVoiceBlueprint: (
    transcripts: Array<{ role: string; text: string }>,
    projectId?: string,
    topic?: string,
    language = 'en',
    ownerId = DEFAULT_OWNER
  ) =>
    apiFetch<VoiceBlueprint>('/api/voice/blueprint', ownerId, {
      method: 'POST',
      body: JSON.stringify({ transcripts, project_id: projectId, topic, language }),
    }),
};
