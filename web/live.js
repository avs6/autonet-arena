const arenaLive = (() => {
  const listeners = new Set();
  let state;
  let online = false;
  let retry = 1000;

  function publish(connected, changed) {
    for (const listener of listeners) listener(state, connected, changed);
  }

  function connect() {
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${scheme}//${location.host}/ws/live`);
    socket.addEventListener("message", event => {
      const {type, ...message} = JSON.parse(event.data);
      retry = 1000;
      if (type === "snapshot") {
        state = message;
      } else if (type === "delta" && state) {
        for (const [key, change] of Object.entries(message)) {
          if (["ues", "gnbs", "incidents"].includes(key)) {
            for (const id of change.remove) delete state[key][id];
            for (const item of change.upsert) state[key][item.id] = item;
          } else {
            state[key] = change;
          }
        }
      }
      online = true;
      publish(true, new Set(Object.keys(message)));
    });
    socket.addEventListener("close", () => {
      online = false;
      publish(false, new Set());
      setTimeout(connect, retry);
      retry = Math.min(retry * 2, 10000);
    });
  }

  connect();
  return {
    subscribe(listener) {
      listeners.add(listener);
      if (online) listener(state, true, new Set(Object.keys(state)));
    },
  };
})();
