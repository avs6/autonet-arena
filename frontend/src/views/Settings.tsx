import { useEffect, useState } from "react";
import { TokenBox } from "../components/SignIn";
import { api, useLive } from "../store";
import Build from "./Build";
import DocPage from "./Docs";
import LabDiagram from "./LabDiagram";
import Tmf from "./Tmf";

const TABS = [
  { id: "network", label: "Network build" },
  { id: "lab", label: "Lab setup" },
  { id: "system", label: "Model and autonomy" },
  { id: "users", label: "Identity and users" },
  { id: "harness-registration", label: "Harness registration" },
  { id: "apis", label: "APIs" },
  { id: "tmf", label: "TM Forum" },
];

export default function Settings({ param }: { param?: string }) {
  const tab = TABS.some((t) => t.id === param) ? param : "network";
  const { user } = useLive();
  const [settings, setSettings] = useState<any>(null);
  const [users, setUsers] = useState<any[]>([]);
  const [created, setCreated] = useState<any>(null);
  const [newUser, setNewUser] = useState({ name: "", role: "operator" });
  const [test, setTest] = useState<any>(null);
  const [alertTest, setAlertTest] = useState<any>(null);
  const admin = user?.role === "admin";
  useEffect(() => {
    api("/api/settings").then(setSettings).catch(() => {});
    if (admin) api("/api/users").then(setUsers).catch(() => {});
  }, [admin]);
  const nav = (
    <nav className="subnav">{TABS.map((t) => <a key={t.id} href={`#/settings/${t.id}`} className={tab === t.id ? "on" : ""}>{t.label}</a>)}</nav>
  );
  if (tab === "network") return <div className="settings"><h2>Settings</h2>{nav}<Build /></div>;
  if (tab === "harness-registration") return <div className="settings"><h2>Settings</h2>{nav}<DocPage doc="harnesses" /></div>;
  if (tab === "lab") return <div className="settings"><h2>Settings</h2>{nav}<LabDiagram /></div>;
  if (tab === "tmf") return <div className="settings"><h2>Settings</h2>{nav}<Tmf /></div>;
  if (tab === "apis") return <div className="settings"><h2>Settings</h2>{nav}<DocPage doc="apis" /></div>;
  if (!settings) return null;
  const model = settings.model;
  const set = (patch: any) => setSettings({ ...settings, ...patch });
  const alerts = settings.alerts;
  const setAlerts = (patch: any) => setSettings({ ...settings, alerts: { ...alerts, ...patch } });
  const save = () => api("/api/settings", { method: "PUT", json: settings }).then((saved) => { setSettings(saved); return saved; });
  const setModel = (patch: any) => setSettings({ ...settings, model: { ...model, ...patch } });
  return (
    <div className="settings">
      <h2>Settings</h2>
      {nav}
      {tab === "users" && <section className="card">
        <h3>Your identity</h3>
        <p>Signed in as <b>{user?.name ?? "nobody"}</b> ({user?.role}). The console on this machine acts as <code>local-operator</code>; a second approver signs in with a token.</p>
        <TokenBox />
      </section>}
      {tab === "system" && <section className="card">
        <h3>Model for the LLM harness</h3>
        <div className="grid">
          <label>Provider <select value={model.provider} onChange={(e) => setModel({ provider: e.target.value })} disabled={!admin}>
            <option value="ollama">Ollama (local)</option><option value="openrouter">OpenRouter</option><option value="openai">OpenAI-compatible</option>
          </select></label>
          <label>Model <input value={model.model} onChange={(e) => setModel({ model: e.target.value })} disabled={!admin} /></label>
          <label>Endpoint <input value={model.endpoint ?? ""} onChange={(e) => setModel({ endpoint: e.target.value || null })} disabled={!admin} /></label>
          <label>Temperature <input type="number" step={0.1} value={model.temperature} onChange={(e) => setModel({ temperature: +e.target.value })} disabled={!admin} /></label>
          <label>API key <input type="password" placeholder={model.api_key ? "set — type to replace" : "none"} onChange={(e) => setModel({ api_key: e.target.value })} disabled={!admin} /></label>
        </div>
        {admin && <button onClick={() => api("/api/settings/test-model", { method: "POST" }).then(setTest)}>Test connection</button>}
        {test && <p className={test.ok ? "ok" : "bad"}>{test.ok ? `✓ ${test.reply}` : test.error}</p>}
      </section>}
      {tab === "system" && <section className="card">
        <h3>Autonomy and harnesses</h3>
        <div className="grid">
          <label>Autonomy level <select value={settings.autonomy_level} onChange={(e) => set({ autonomy_level: +e.target.value })} disabled={!admin}>
            <option value={3}>L3: a person approves every action</option><option value={4}>L4: full autonomy, every fix runs automatically</option>
          </select></label>
          <label><input type="checkbox" checked={settings.two_person} onChange={(e) => set({ two_person: e.target.checked })} disabled={!admin} /> Two-person approval</label>
          <label><input type="checkbox" checked={settings.lab_mode} onChange={(e) => set({ lab_mode: e.target.checked })} disabled={!admin} /> Lab mode (fault injection)</label>
          <label>Show wall attract mode: idle minutes before it starts (0 is off)
            <input type="number" min={0} max={240} value={settings.attract_idle_min} onChange={(e) => set({ attract_idle_min: +e.target.value })} disabled={!admin} /></label>
          <label>Harnesses on incident open <input value={settings.harnesses_on_open.join(", ")} disabled={!admin}
                 onChange={(e) => set({ harnesses_on_open: e.target.value.split(",").map((s: string) => s.trim()).filter(Boolean) })} /></label>
        </div>
        {admin && <button className="primary" onClick={() => save().catch(() => {})}>Save</button>}
      </section>}
      {tab === "system" && <section className="card">
        <h3>Approval alerts</h3>
        <p className="muted">Posts to a Slack or Teams channel when a fix waits for approval, and again when somebody decides. At L4 nothing waits, so nothing is posted. Saving Off also forgets the webhook address.</p>
        <div className="grid">
          <label>Send to <select value={alerts.kind} disabled={!admin}
                                 onChange={(e) => setAlerts({ kind: e.target.value, console_url: alerts.console_url ?? window.location.origin })}>
            <option value="off">Off</option><option value="slack">Slack</option><option value="teams">Microsoft Teams</option>
          </select></label>
          {alerts.kind !== "off" && <>
            <label>Incoming webhook address <input type="password" autoComplete="off" placeholder="https://…"
                   value={alerts.url ?? ""} onFocus={() => alerts.url === "set" && setAlerts({ url: "" })}
                   onBlur={() => alerts.url === "" && setAlerts({ url: "set" })} onChange={(e) => setAlerts({ url: e.target.value })} disabled={!admin} /></label>
            <label>Console address for the link <input type="url" value={alerts.console_url ?? ""} onChange={(e) => setAlerts({ console_url: e.target.value })} disabled={!admin} /></label>
          </>}
        </div>
        {admin && <div className="row">
          <button className="primary" onClick={() => { setAlertTest(null); save().catch(() => {}); }}>Save</button>
          {alerts.kind !== "off" && <button onClick={() => { setAlertTest(null); save().then(() => api("/api/settings/test-alert", { method: "POST" })).then(setAlertTest).catch(() => {}); }}>Save and send a test</button>}
        </div>}
        {alertTest && <p className={alertTest.ok ? "ok" : "bad"}>{alertTest.ok ? "✓ The webhook accepted the message. Check the channel." : `The webhook did not accept it: ${alertTest.detail}`}</p>}
      </section>}
      {tab === "users" && admin && (
        <section className="card">
          <h3>Users and tokens</h3>
          <table><tbody>{users.map((u) => <tr key={u.name}><td>{u.name}</td><td>{u.role}</td><td>{u.created_at}</td></tr>)}</tbody></table>
          <div className="row">
            <input placeholder="name" value={newUser.name} onChange={(e) => setNewUser({ ...newUser, name: e.target.value })} />
            <select value={newUser.role} onChange={(e) => setNewUser({ ...newUser, role: e.target.value })}>
              {["viewer", "partner", "operator", "admin"].map((r) => <option key={r}>{r}</option>)}
            </select>
            <button onClick={() => api("/api/users", { method: "POST", json: newUser }).then((r) => { setCreated(r); api("/api/users").then(setUsers); })}>Create</button>
          </div>
          {created && <p className="ok">Token for {created.name} (shown once): <code>{created.token}</code></p>}
        </section>
      )}
    </div>
  );
}
