import { useEffect, useState } from "react";

import { api } from "../api";
import type { AssuranceState, Fault, FaultTarget } from "../types";

type Props = {
  open: boolean;
  onClose: () => void;
  state: AssuranceState | null;
  faults: Fault[];
  targets: FaultTarget[];
  names: Record<string, string>;
  canWrite: boolean;
  notify: (message: string) => void;
  refresh: () => Promise<void>;
  presetTarget: string | null;
};

const DEFAULT_FAULT: Record<string, string> = {
  cell: "gnb-down",
  site: "fiber-cut",
  region: "registration-storm",
};

function ageLabel(appliedAt: string): string {
  const seconds = Math.max(0, (Date.now() - new Date(appliedAt).getTime()) / 1000);
  if (seconds < 60) return `${Math.round(seconds)}s`;
  return `${Math.round(seconds / 60)}m`;
}

export function FaultDrawer({ open, onClose, state, faults, targets, names,
                             canWrite, notify, refresh, presetTarget }: Props) {
  const [targetId, setTargetId] = useState("");
  const [faultId, setFaultId] = useState("");
  const [ttl, setTtl] = useState(0);
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [clearing, setClearing] = useState<string | null>(null);

  const target = targets.find(item => item.id === targetId) ?? targets[0];
  const compatible = faults.filter(item => item.target_kind === target?.kind);
  const fault = compatible.find(item => item.id === faultId)
    ?? compatible.find(item => item.id === DEFAULT_FAULT[target?.kind ?? ""])
    ?? compatible[0];

  useEffect(() => {
    if (presetTarget) {
      setTargetId(presetTarget);
      setTouched(true);
      setFaultId("");
    }
  }, [presetTarget, open]);

  useEffect(() => {
    if (touched || !targets.length) return;
    const preferred = targets.find(item => item.kind === "cell") ?? targets[0];
    if (preferred) setTargetId(preferred.id);
  }, [targets, touched]);

  useEffect(() => {
    if (fault && fault.id !== faultId) setFaultId(fault.id);
  }, [fault?.id]);

  async function inject() {
    if (!fault || !target || busy) return;
    setBusy(true);
    try {
      await api("/api/assurance/injections", {
        method: "POST", console: true,
        body: { fault: fault.id, target: target.id, ttl_s: ttl || null },
      });
      notify(`${fault.name} injected on ${names[target.id] ?? target.id}.`);
      await refresh();
    } catch (error) {
      notify(String(error));
    } finally {
      setBusy(false);
    }
  }

  async function clear(id: string) {
    setClearing(id);
    try {
      await api(`/api/assurance/injections/${id}`, { method: "DELETE", console: true });
      await refresh();
    } catch (error) {
      notify(String(error));
    } finally {
      setClearing(null);
    }
  }

  async function clearAll() {
    setClearing("all");
    try {
      await api("/api/assurance/injections", { method: "DELETE", console: true });
      await refresh();
    } catch (error) {
      notify(String(error));
    } finally {
      setClearing(null);
    }
  }

  if (!open) return null;
  const active = state?.injections ?? [];

  return (
    <div className="drawer-backdrop" onClick={onClose} role="presentation">
      <aside className="fault-drawer" onClick={event => event.stopPropagation()}
        aria-label="Inject a fault">
        <header className="drawer-head">
          <div>
            <h2>Inject a fault</h2>
            <p className="muted small">Apply it now; clear it yourself or after a TTL.</p>
          </div>
          <button type="button" className="button secondary" onClick={onClose}>Close</button>
        </header>

        <section className="drawer-section">
          <label className="drawer-label">Target
            <select value={target?.id ?? ""}
              onChange={event => { setTargetId(event.target.value); setTouched(true); }}
              disabled={!canWrite}>
              {targets.map(item => (
                <option value={item.id} key={item.id}>
                  {item.name}{item.kind === "region" ? "" : ` (${item.id})`}
                </option>
              ))}
            </select>
          </label>
        </section>

        <section className="drawer-section drawer-scroll">
          <span className="drawer-label">Fault ({compatible.length} available)</span>
          <div className="fault-options">
            {compatible.map(item => (
              <button type="button" key={item.id}
                className={item.id === fault?.id ? "fault-option active" : "fault-option"}
                onClick={() => setFaultId(item.id)} disabled={!canWrite}>
                <span>{item.name}</span>
                <span className="mono muted small">{item.id}</span>
              </button>
            ))}
            {compatible.length === 0 && <p className="muted small">No faults for this target.</p>}
          </div>
        </section>

        <section className="drawer-section drawer-row">
          <label className="drawer-label">Clear after
            <select value={ttl} onChange={event => setTtl(Number(event.target.value))}
              disabled={!canWrite}>
              <option value={0}>Until I clear it</option>
              <option value={30}>30 seconds</option>
              <option value={60}>1 minute</option>
              <option value={300}>5 minutes</option>
            </select>
          </label>
          <button type="button" className="button primary" onClick={inject}
            disabled={!canWrite || !fault || !target || busy}>
            {busy ? "Injecting…" : "Inject now"}
          </button>
        </section>

        <section className="drawer-section">
          <div className="drawer-row">
            <span className="drawer-label">Active faults ({active.length})</span>
            {active.length > 0 && (
              <button type="button" className="button secondary" onClick={clearAll}
                disabled={!canWrite || clearing !== null}>
                {clearing === "all" ? "Clearing…" : "Clear all"}
              </button>
            )}
          </div>
          <div className="active-faults">
            {active.map(item => (
              <div className="active-fault" key={item.id}>
                <div>
                  <strong>{faults.find(faultItem => faultItem.id === item.fault)?.name ?? item.fault}</strong>
                  <span className="muted small"> on {names[item.target] ?? item.target} · {ageLabel(item.applied_at)}</span>
                </div>
                <button type="button" className="button secondary"
                  onClick={() => clear(item.id)} disabled={!canWrite || clearing !== null}>
                  {clearing === item.id ? "Clearing…" : "Clear"}
                </button>
              </div>
            ))}
            {active.length === 0 && (
              <p className="muted small">Nothing injected. Pick a fault and press Inject now.</p>
            )}
          </div>
        </section>

        <footer className="drawer-foot muted small">
          Tip: click a gNodeB in Topology or Services to open this panel on that target.
        </footer>
      </aside>
    </div>
  );
}