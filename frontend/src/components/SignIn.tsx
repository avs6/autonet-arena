// The token box: in Settings, and in place of every page on a device that has not signed in.
import { useState } from "react";
import { useLive } from "../store";

export function TokenBox() {
  const [token, setToken] = useState(localStorage.getItem("anl4-token") ?? "");
  const value = token.trim();
  return (
    <form className="row" onSubmit={(e) => {
      e.preventDefault();
      value ? localStorage.setItem("anl4-token", value) : localStorage.removeItem("anl4-token");
      location.reload();
    }}>
      <input type="password" autoComplete="off" aria-label="Token" placeholder="bearer token" value={token} onChange={(e) => setToken(e.target.value)} />
      <button>{value ? "Use this token" : "Use the local console"}</button>
    </form>
  );
}

/** Shown while there is no live data, which says nothing about whether a network is deployed. */
export function NoLiveData() {
  const { signedOut } = useLive();
  if (!signedOut) return <div className="opening"><div><h1>Connecting <span>to the console.</span></h1><p>Waiting for live data.</p></div></div>;
  return (
    <div className="opening"><div>
      <h1>Sign in <span>to see the network.</span></h1>
      <p>{localStorage.getItem("anl4-token") ? "The saved token was not accepted. " : "This device needs a token. "}
        Create one on the machine running ANL4, under <b>Settings → Identity and users</b>, and paste it here.</p>
      <TokenBox />
    </div></div>
  );
}
