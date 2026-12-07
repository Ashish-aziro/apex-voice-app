// Voice Assistant page: gets a session, mounts the APEX widget, and shows
// every transcript and reply.
// Two modes:
//  - backend: server.py answers /api/*, so the keys stay on the server;
//  - direct (GitHub Pages): no server, so the page calls the voice API with a
//    key the user pasted, kept only in this browser's localStorage.
(() => {
  const SESSION_KEY = "apexvoice.sessionId";
  const API_KEY_KEY = "apexvoice.apiKey";
  const KEY_RE = /^avk_[A-Za-z0-9_\-]+$/;
  const CFG = window.VOICE_CONFIG || {};
  let mode = "backend";
  const els = {
    keybox: document.getElementById("keybox"),
    apikey: document.getElementById("apikey"),
    savekey: document.getElementById("savekey"),
    forgetkey: document.getElementById("forgetkey"),
    start: document.getElementById("start"),
    hangup: document.getElementById("hangup"),
    speed: document.getElementById("speed"),
    status: document.getElementById("status"),
    voice: document.getElementById("voice"),
    log: document.getElementById("log"),
  };
  let widget = null;
  let session = null;

  // Same id each visit, so the flow remembers earlier conversations.
  function userSessionId() {
    let id = localStorage.getItem(SESSION_KEY);
    if (!id) {
      id = "web-" + crypto.randomUUID();
      localStorage.setItem(SESSION_KEY, id);
    }
    return id;
  }

  function setStatus(text, isError = false) {
    els.status.textContent = text;
    els.status.classList.toggle("error", isError);
  }

  function addLine(role, text) {
    const li = document.createElement("li");
    li.className = "line " + role;
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = role === "user" ? "You" : "Assistant";
    const body = document.createElement("p");
    body.textContent = text; // textContent: never render reply HTML
    li.append(who, body);
    els.log.append(li);
    li.scrollIntoView({ block: "end", behavior: "smooth" });
  }

  function reset() {
    if (widget) widget.destroy();
    widget = null;
    session = null;
    els.voice.innerHTML = '<p class="empty">The voice widget appears here.</p>';
    els.start.disabled = false;
    els.hangup.hidden = true;
  }

  async function detectMode() {
    try {
      const res = await fetch("api/config", { cache: "no-store" });
      if (res.ok && (res.headers.get("content-type") || "").includes("json")) return "backend";
    } catch (e) { /* no backend */ }
    return "direct";
  }

  function storedKey() { return localStorage.getItem(API_KEY_KEY) || ""; }

  function showKeyState() {
    const has = Boolean(storedKey());
    els.apikey.value = "";
    els.apikey.placeholder = has ? "Key saved in this browser" : "avk_live_…";
    els.forgetkey.hidden = !has;
    els.start.disabled = !has;
    if (!has) setStatus("Paste your voice API key to start.");
  }

  function setupKeyBox() {
    els.keybox.hidden = false;
    els.savekey.addEventListener("click", () => {
      const key = els.apikey.value.trim();
      if (!KEY_RE.test(key)) { setStatus("That doesn't look like a voice API key (avk_…).", true); return; }
      localStorage.setItem(API_KEY_KEY, key);
      showKeyState();
      setStatus("Key saved in this browser. Ready.");
    });
    els.forgetkey.addEventListener("click", () => {
      localStorage.removeItem(API_KEY_KEY);
      showKeyState();
    });
    showKeyState();
  }

  async function readJson(res) {
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error?.message || `Request failed (${res.status})`);
    return body;
  }

  async function createSession() {
    const request = { session_id: userSessionId(), speed: els.speed.value };
    if (mode === "backend") {
      return readJson(await fetch("api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
      }));
    }
    const payload = { apexflow: { url: CFG.flowUrl }, voice: CFG.voice || "cartesia", ...request };
    if (CFG.greeting) payload.greeting = CFG.greeting;
    return readJson(await fetch(`${CFG.voiceApiBase}/v1/sessions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${storedKey()}`,
        "Idempotency-Key": crypto.randomUUID(),
      },
      body: JSON.stringify(payload),
    }));
  }

  function endSession(token) {
    if (mode === "backend") {
      return fetch("api/hangup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_token: token }),
      });
    }
    // A session's own URL needs only its token.
    return fetch(`${CFG.voiceApiBase}/v1/sessions/${encodeURIComponent(token)}`, { method: "DELETE" });
  }

  function wireWidget(w) {
    w.on("ready", () => setStatus("Connecting the call…"));
    w.on("call-started", () => setStatus("Listening. Go ahead and talk."));
    w.on("transcript", (e) => { if (e.role === "user" && e.text) addLine("user", e.text); });
    w.on("reply", (e) => addLine("assistant", e.answer || ""));
    w.on("muted", () => setStatus("Muted."));
    w.on("unmuted", () => setStatus("Listening."));
    w.on("call-ended", () => { setStatus("Call ended. Start again to ask more."); reset(); });
    w.on("session-ended", () => reset());
    w.on("error", (e) => setStatus(`${e.message || "Voice error"} (${e.code || "error"})`, true));
  }

  els.start.addEventListener("click", async () => {
    if (!window.ApexVoice) { setStatus("The voice widget script didn't load.", true); return; }
    els.start.disabled = true;
    setStatus("Starting a session…");
    try {
      session = await createSession();
      els.voice.innerHTML = "";
      widget = ApexVoice.mount(session.widget_url, els.voice, { theme: "light", compact: false });
      wireWidget(widget);
      els.hangup.hidden = false;
      widget.start();
    } catch (err) {
      setStatus(err.message, true);
      reset();
    }
  });

  els.hangup.addEventListener("click", async () => {
    if (widget) widget.stop();
    if (session) await endSession(session.session_token).catch(() => {});
    setStatus("Hung up.");
    reset();
  });

  detectMode().then((found) => {
    mode = found;
    if (mode === "direct") setupKeyBox();
  });
})();
