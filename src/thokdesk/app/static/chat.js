// Demo web chat: send messages to POST /chat/{sender} and poll GET /chat/{sender}/messages.
(() => {
  "use strict";
  const thread = document.getElementById("thread");
  const form = document.getElementById("composer");
  const text = document.getElementById("text");
  const file = document.getElementById("file");
  const fileNote = document.getElementById("file-note");
  const select = document.getElementById("persona");
  const status = document.getElementById("status");
  const personaButtons = document.querySelectorAll("[data-persona]");
  let sender = localStorage.getItem("thokdesk.persona") || select.value;
  let lastSeq = 0;
  let pollTimer = null;

  const time = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  function render(entry) {
    const bubble = document.createElement("div");
    bubble.className = `bubble ${entry.direction}`;
    if (entry.attachment) {
      const att = document.createElement("span");
      att.className = "att";
      att.textContent = entry.attachment;
      bubble.appendChild(att);
    }
    if (entry.text) bubble.appendChild(document.createTextNode(entry.text));
    const meta = document.createElement("span");
    meta.className = "meta";
    meta.textContent = time(entry.at) + (entry.order_id ? ` · ${entry.order_id}` : "");
    bubble.appendChild(meta);
    if (entry.buttons.length) {
      const box = document.createElement("div");
      box.className = "btns";
      entry.buttons.forEach((b) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.textContent = b.title;
        btn.addEventListener("click", () => {
          box.querySelectorAll("button").forEach((x) => { x.disabled = true; });
          send({ button_id: b.id, button_title: b.title });
        });
        box.appendChild(btn);
      });
      bubble.appendChild(box);
    }
    thread.appendChild(bubble);
    thread.scrollTop = thread.scrollHeight;
  }

  async function poll() {
    clearTimeout(pollTimer);
    try {
      const res = await fetch(`/chat/${encodeURIComponent(sender)}/messages?after=${lastSeq}`);
      if (res.ok) {
        const data = await res.json();
        data.entries.forEach((e) => { render(e); lastSeq = Math.max(lastSeq, e.seq); });
        status.textContent = data.pending ? "typing…" : "online";
      }
    } catch (err) {
      status.textContent = "offline";
    }
    pollTimer = setTimeout(poll, 1200);
  }

  async function send(fields, upload) {
    const body = new FormData();
    Object.entries(fields).forEach(([k, v]) => body.append(k, v));
    if (upload) body.append("file", upload);
    status.textContent = "sending…";
    const res = await fetch(`/chat/${encodeURIComponent(sender)}`, { method: "POST", body });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      alert(err.detail || "Could not send");
    }
    poll();
  }

  function choose(id) {
    sender = id;
    localStorage.setItem("thokdesk.persona", id);
    select.value = id;
    personaButtons.forEach((b) => b.classList.toggle("active", b.dataset.persona === id));
    thread.innerHTML = "";
    lastSeq = 0;
    poll();
  }

  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const upload = file.files[0];
    if (!text.value.trim() && !upload) return;
    send({ text: text.value }, upload);
    text.value = "";
    file.value = "";
    fileNote.hidden = true;
  });
  file.addEventListener("change", () => {
    fileNote.hidden = !file.files[0];
    fileNote.textContent = file.files[0] ? `Attached: ${file.files[0].name} (press ➤ to send)` : "";
  });
  select.addEventListener("change", () => choose(select.value));
  personaButtons.forEach((b) => b.addEventListener("click", () => choose(b.dataset.persona)));
  choose([...select.options].some((o) => o.value === sender) ? sender : select.value);
})();
