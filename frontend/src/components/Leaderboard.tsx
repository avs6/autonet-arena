// Harnesses ranked on the same faults (GET /api/lab/leaderboard), and the match that runs one
// fault program once per harness, each harness working alone.
import { useEffect, useState } from "react";
import { ago, api, useLive } from "../store";

type Row = {
  rank: number; harness: string; runs: number; faults: number; rca: number; fixed: number;
  diagnose_s: number | null; fix_s: number | null; tool_calls: number | null;
  by_fault: Record<string, { rca: number; count: number }>;
};
type Board = { program: string; last_run_at: string; rows: Row[] };

const percent = (v: number) => `${Math.round(v * 100)}%`;
const seconds = (v: number | null) => (v == null ? "—" : `${v} s`);
const RANDOM = "random";

function StartMatch({ harnesses, onDone }: { harnesses: string[]; onDone: () => void }) {
  const { data } = useLive();
  const [scenarios, setScenarios] = useState<string[]>([]);
  const [chosen, setChosen] = useState<string[]>(harnesses);
  const [program, setProgram] = useState(RANDOM);
  const [seed, setSeed] = useState(42);
  const [count, setCount] = useState(5);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // The quiet baseline injects nothing, so there is nothing to rank.
  useEffect(() => { api("/api/lab/scenarios").then((all: string[]) => setScenarios(all.filter((s) => s !== "quiet-baseline"))).catch(() => {}); }, []);
  const start = () => {
    setBusy(true);
    const faults = program === RANDOM ? { seed, count } : { scenario: program };
    api("/api/lab/match", { method: "POST", json: { harnesses: chosen, ...faults } })
      .then(onDone).catch((e) => setError(String(e.message ?? e))).finally(() => setBusy(false));
  };
  return (
    <div className="match-form">
      <fieldset>
        <legend>Harnesses</legend>
        {harnesses.map((h) => (
          <label key={h}><input type="checkbox" checked={chosen.includes(h)}
            onChange={(e) => setChosen(e.target.checked ? [...chosen, h] : chosen.filter((c) => c !== h))} /> {h}</label>
        ))}
      </fieldset>
      <label>Faults
        <select value={program} onChange={(e) => setProgram(e.target.value)}>
          <option value={RANDOM}>Random faults, one at a time</option>
          {scenarios.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>
      {program === RANDOM && <label>How many<input type="number" min={1} max={13} value={count} onChange={(e) => setCount(Math.trunc(+e.target.value))} /></label>}
      {program === RANDOM && <label>Seed<input type="number" value={seed} onChange={(e) => setSeed(Math.trunc(+e.target.value))} /></label>}
      <button className="primary" disabled={busy || chosen.length < 2 || data?.lab.program_running} onClick={start}>{busy ? "Starting…" : "Start match"}</button>
      <p className="muted">This breaks the real lab once per harness, and no other harness works on those incidents.
        {data?.policy.level === 3 && " At L3 every fix waits for your approval, and that wait counts as time to fix."}</p>
      {error && <p className="bad">{error}</p>}
    </div>
  );
}

export function Leaderboard({ harnesses }: { harnesses: string[] }) {
  const { data } = useLive();
  const [boards, setBoards] = useState<Board[]>([]);
  const [picked, setPicked] = useState<string | null>(null);
  const [setup, setSetup] = useState(false);
  const match = data?.lab.match;
  const running = match?.state === "running";
  useEffect(() => { api("/api/lab/leaderboard").then(setBoards).catch(() => {}); },
    [data?.lab.active_faults, data?.lab.program_running, match?.done.length, match?.state]);
  const key = (b: Board) => `${b.program}|${b.last_run_at}`;
  const board = boards.find((b) => key(b) === picked) ?? boards.find((b) => b.rows.length > 1) ?? boards[0];
  const faults = board ? [...new Set(board.rows.flatMap((r) => Object.keys(r.by_fault)))].sort() : [];

  return (
    <section className="leaderboard">
      <header>
        <h3>Leaderboard</h3>
        <p className="muted">Each harness works alone on the same faults.</p>
        {boards.length > 1 && (
          <select aria-label="Fault program" value={key(board)} onChange={(e) => setPicked(e.target.value)}>
            {boards.map((b) => <option key={key(b)} value={key(b)}>{b.program} · {ago(b.last_run_at)}</option>)}
          </select>
        )}
        {!running && <button className="ghost" onClick={() => setSetup(!setup)}>{setup ? "Cancel" : "Run a match"}</button>}
      </header>
      {setup && !running && <StartMatch harnesses={harnesses} onDone={() => { setSetup(false); setPicked(null); }} />}
      {match && running && (
        <p className="match-live" role="status">
          <span className="harness-dot" data-state="busy" />
          <span><b>{match.program}</b>: {match.current} is working, {match.done.length} of {match.harnesses.length} harnesses done</span>
          <button className="quiet" onClick={() => api("/api/lab/match/stop", { method: "POST" }).catch(() => {})}>Stop match</button>
        </p>
      )}
      {match?.error && <p className="bad">The last match stopped early. {match.error}.</p>}
      {!board && <p className="muted">No ranking yet. Run a match to compare harnesses.</p>}
      {board && <>
        <div className="board-scroll">
          <table className="board">
            <thead><tr><th>Rank</th><th>Harness</th><th title="Full marks for the right fault on the right equipment, half for one of the two">Accuracy</th>
              <th>Verified fixes</th><th>Time to diagnose</th><th>Time to fix</th><th>Tool calls</th></tr></thead>
            <tbody>{board.rows.map((r) => (
              <tr key={r.harness}>
                <td>{r.rank}</td><th scope="row">{r.harness}</th><td><b>{percent(r.rca)}</b></td><td>{r.fixed} of {r.faults}</td>
                <td>{seconds(r.diagnose_s)}</td><td>{seconds(r.fix_s)}</td><td>{r.tool_calls ?? "—"}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <p className="muted board-note">{board.program}. Times and tool calls are medians; time to fix runs from the injection and counts verified fixes only.
          {board.rows.length === 1 && " Only one harness has run these faults so far."}</p>
        <h4>Accuracy by fault</h4>
        <div className="board-scroll">
          <table className="board">
            <thead><tr><th>Fault</th>{board.rows.map((r) => <th key={r.harness}>{r.harness}</th>)}</tr></thead>
            <tbody>{faults.map((fault) => (
              <tr key={fault}><th scope="row"><code>{fault}</code></th>
                {board.rows.map((r) => {
                  const score = r.by_fault[fault];
                  return <td key={r.harness}>{score ? <>{percent(score.rca)}{score.count > 1 && <small> over {score.count}</small>}</> : "—"}</td>;
                })}</tr>
            ))}</tbody>
          </table>
        </div>
      </>}
    </section>
  );
}
