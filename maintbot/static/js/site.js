// Small behaviours shared by the form pages.

if (document.querySelector("[data-clear-chats]")) sessionStorage.clear(); // shared devices: signing out ends the chats

for (const form of document.querySelectorAll("form[data-confirm]")) {
  form.addEventListener("submit", (event) => {
    if (!confirm(form.dataset.confirm)) event.preventDefault();
  });
}

for (const form of document.querySelectorAll("form[data-busy]")) {
  form.addEventListener("submit", () => {
    const button = form.querySelector("button");
    button.disabled = true;
    button.textContent = form.dataset.busy;
  });
}

// Follow manuals while they are being indexed.
const manuals = document.querySelector("[data-manuals]");
async function follow() {
  if (!manuals.querySelector('[data-status="processing"]')) return;
  try {
    const response = await fetch(manuals.dataset.manuals);
    if (!response.ok) return;
    for (const { id, status, progress, note } of await response.json()) {
      const label = manuals.querySelector(`[data-manual="${id}"]`);
      if (label?.dataset.status !== "processing") continue;
      if (status === "processing") {
        label.textContent = `Indexing, ${progress}% done`;
      } else {
        label.dataset.status = status;
        label.classList.toggle("bad", status === "failed");
        label.textContent = `${status === "ready" ? "Ready to search." : "Not searchable."} ${note}`;
      }
    }
  } catch {
    /* Offline for a moment: try again on the next round. */
  }
  setTimeout(follow, 2000);
}
if (manuals) follow();
