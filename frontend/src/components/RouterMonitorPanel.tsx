import { Activity, AlertTriangle, CheckCircle2, Cpu, RotateCcw } from 'lucide-react';
import { api } from '../api';
import type { RouterSnapshot, RoutingLogEntry } from '../types';

interface Props {
  ownerId: string;
  snapshot: RouterSnapshot | null;
  routingLogs: RoutingLogEntry[];
  onRefresh: () => void;
}

export function RouterMonitorPanel({
  ownerId,
  snapshot,
  routingLogs,
  onRefresh,
}: Props) {
  if (!snapshot) {
    return <div className="card">Loading Central LLM Gateway telemetry...</div>;
  }

  const handleToggleChaos = async (modelId: string, currentlyDown: boolean) => {
    await api.toggleChaos(
      modelId,
      !currentlyDown,
      !currentlyDown ? 'Simulated outage from Live Dashboard' : undefined,
      ownerId
    );
    onRefresh();
  };

  const handleReset = async (modelId: string) => {
    await api.resetModel(modelId, ownerId);
    onRefresh();
  };

  const totalCost = snapshot.models.reduce((acc, m) => acc + m.total_cost_usd, 0);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            <Cpu size={18} color="#38bdf8" />
            4. Central LLM Gateway & Model Router (Disjoint Pools P ∩ F = ∅)
          </h2>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <span className={`pill ${snapshot.invariants.disjoint_verified ? 'green' : 'red'}`}>
              <CheckCircle2 size={13} />
              P ∩ F = ∅: {snapshot.invariants.disjoint_verified ? 'VERIFIED' : 'VIOLATED'}
            </span>
            <span className={`pill ${snapshot.invariants.coding_qa_isolated ? 'green' : 'red'}`}>
              Coding ≠ QA: {snapshot.invariants.coding_qa_isolated ? 'ISOLATED' : 'SHARED'}
            </span>
            <span className="pill blue">Total Est. Cost: ${totalCost.toFixed(5)}</span>
          </div>
        </div>

        <p style={{ marginTop: 0, fontSize: '0.84rem', color: 'var(--text-muted)' }}>
          Toggle any primary model offline below to verify automatic fallback routing into Pool F while
          preserving task context and keeping Coding & QA models completely separated.
        </p>

        <table className="table">
          <thead>
            <tr>
              <th>Model ID</th>
              <th>Pool</th>
              <th>Status</th>
              <th>Reqs / Fails</th>
              <th>Tokens (In / Out)</th>
              <th>Avg Latency</th>
              <th>Cost (USD)</th>
              <th>Chaos Controls</th>
            </tr>
          </thead>
          <tbody>
            {snapshot.models.map((m) => {
              const isDown = m.simulated_down || m.status !== 'healthy';
              return (
                <tr key={m.model_id}>
                  <td className="mono">{m.model_id}</td>
                  <td>
                    <span className={`pill ${m.pool === 'primary' ? 'blue' : 'purple'}`}>
                      {m.pool}
                    </span>
                  </td>
                  <td>
                    <span className={`pill ${m.status === 'healthy' ? 'green' : 'red'}`}>
                      {m.status}
                    </span>
                  </td>
                  <td>
                    {m.total_requests} / {m.total_failures}
                  </td>
                  <td className="mono">
                    {m.total_input_tokens} / {m.total_output_tokens}
                  </td>
                  <td className="mono">{m.avg_latency_ms.toFixed(1)} ms</td>
                  <td className="mono">${m.total_cost_usd.toFixed(5)}</td>
                  <td>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <button
                        type="button"
                        className={`btn ${m.simulated_down ? 'btn-success' : 'btn-danger'}`}
                        style={{ padding: '4px 9px', fontSize: '0.75rem' }}
                        onClick={() => handleToggleChaos(m.model_id, m.simulated_down)}
                      >
                        <AlertTriangle size={12} />
                        {m.simulated_down ? 'Restore' : 'Simulate Outage'}
                      </button>
                      {isDown && (
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: '4px 8px', fontSize: '0.75rem' }}
                          onClick={() => handleReset(m.model_id)}
                        >
                          <RotateCcw size={12} />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            <Activity size={18} color="#a78bfa" />
            Routing, Fallback & Cost Telemetry Log
          </h2>
          <span className="pill">{routingLogs.length} events</span>
        </div>

        {routingLogs.length === 0 ? (
          <div style={{ color: 'var(--text-dim)', fontSize: '0.84rem' }}>
            No model calls recorded for this project yet.
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Agent Role</th>
                <th>Primary</th>
                <th>Selected</th>
                <th>Tier</th>
                <th>Status</th>
                <th>Latency</th>
                <th>Tokens</th>
                <th>Fallback Reason</th>
              </tr>
            </thead>
            <tbody>
              {[...routingLogs].reverse().map((r) => (
                <tr key={r.id}>
                  <td>
                    <span className="pill purple">{r.agent_role}</span>
                  </td>
                  <td className="mono">{r.requested_primary}</td>
                  <td className="mono">{r.selected_model}</td>
                  <td>
                    <span className={`pill ${r.pool_tier === 'primary' ? 'blue' : 'amber'}`}>
                      {r.pool_tier}
                    </span>
                  </td>
                  <td>
                    <span
                      className={`pill ${
                        r.status === 'success'
                          ? 'green'
                          : r.status === 'fallback_success'
                            ? 'amber'
                            : 'red'
                      }`}
                    >
                      {r.status}
                    </span>
                  </td>
                  <td className="mono">{r.latency_ms.toFixed(0)} ms</td>
                  <td className="mono">
                    {r.input_tokens}/{r.output_tokens}
                  </td>
                  <td style={{ color: 'var(--text-muted)', fontSize: '0.76rem' }}>
                    {r.fallback_reason ?? '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
