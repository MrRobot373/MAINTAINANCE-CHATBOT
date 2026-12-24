const $ = (id) => document.getElementById(id);
const page = JSON.parse($("page").textContent);
const STORE = `chat-${page.user}-${page.vehicle}`;

let messages = [];
let request = null; // AbortController while an answer is streaming

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

/* Machine picture and known faults */

function showFaults(name, systems) {
  for (const button of $("zones").children) {
    button.setAttribute("aria-pressed", String(button.textContent === name));
  }
  const groups = systems.flatMap((system) => {
    const items = page.faults
      .filter((f) => f.system === system)
      .map((f) => {
        const button = el("button", { type: "button", textContent: f.symptom });
        button.addEventListener("click", () => ask(f.symptom));
        return el("li", {}, button);
      });
    if (!items.length) return [];
    return [...(systems.length > 1 ? [el("h3", { textContent: system })] : []), el("ul", {}, ...items)];
  });
  const heading = name ? `${name}: known faults` : "Known faults";
  $("faults").replaceChildren(...(groups.length ? [el("h2", { textContent: heading }), ...groups] : []));
}

function setUpMachine() {
  const decal = document.querySelector(".decal");
  decal.style.setProperty("--letters", Math.max(decal.textContent.length, 5));
  const systems = [...new Set(page.faults.map((f) => f.system))];
  const zones = page.hotspots.filter((z) => z.systems.some((s) => systems.includes(s)));
  const placed = new Set(zones.flatMap((z) => z.systems));
  const other = systems.filter((s) => !placed.has(s));
  if (zones.length && other.length) zones.push({ name: "Other", x: 88, y: 94, systems: other });
  for (const zone of zones) {
    const button = el("button", { type: "button", className: "zone", textContent: zone.name });
    button.style.left = `${zone.x}%`;
    button.style.top = `${zone.y}%`;
    button.addEventListener("click", () => showFaults(zone.name, zone.systems));
    $("zones").append(button);
  }
  if (zones.length) showFaults(zones[0].name, zones[0].systems);
  else showFaults("", systems);
}

/* Manual viewer, beside the chat */

const pagePicture = (id, number) => `/manuals/${id}/pages/${number}`;
let open = null; // the manual on show: { id, title, pages, number }

function turnTo(number) {
  open.number = Math.min(Math.max(number || 1, 1), open.pages);
  $("pageNumber").value = open.number;
  $("pageBack").disabled = open.number === 1;
  $("pageNext").disabled = open.number === open.pages;
  $("viewerFile").href = `/manuals/${open.id}#page=${open.number}`;
  $("viewerProblem").hidden = true;
  Object.assign($("viewerPage"), { hidden: false, alt: `Page ${open.number} of ${open.title}`, src: pagePicture(open.id, open.number) });
  $("machine").scrollTop = 0;
}

function showViewer(visible) {
  $("viewer").hidden = !visible;
  $("overview").hidden = visible;
}

/* A link that opens the viewer, or the file itself for text manuals and new tabs. */
function manualLink(id, number, text) {
  const link = el("a", { href: `/manuals/${id}${number ? `#page=${number}` : ""}`, target: "_blank", rel: "noopener", textContent: text });
  openInViewer(link, id, number);
  return link;
}

function openInViewer(link, id, number) {
  const manual = page.manuals.find((m) => m.id === id);
  if (!manual?.pages) return;
  link.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    open = { ...manual };
    $("viewerTitle").textContent = manual.title;
    $("pageCount").textContent = `of ${manual.pages}`;
    $("pageNumber").max = manual.pages;
    showViewer(true);
    toggleMachine(true);
    turnTo(number);
    $("viewerTitle").focus();
  });
}

$("viewerPage").addEventListener("error", () => {
  $("viewerPage").hidden = true;
  $("viewerProblem").hidden = false;
});
$("viewerClose").addEventListener("click", () => {
  showViewer(false);
  toggleMachine(false);
});
$("pageBack").addEventListener("click", () => turnTo(open.number - 1));
$("pageNext").addEventListener("click", () => turnTo(open.number + 1));
$("pageNumber").addEventListener("change", () => turnTo(Number($("pageNumber").value)));
$("pager").addEventListener("submit", (event) => {
  event.preventDefault();
  turnTo(Number($("pageNumber").value));
});
for (const link of document.querySelectorAll("a[data-manual]")) openInViewer(link, Number(link.dataset.manual), 1);

function toggleMachine(open) {
  document.body.classList.toggle("show-machine", open);
  $("showMachine").setAttribute("aria-expanded", String(open));
  $("showMachine").textContent = open ? "Back to chat" : "Vehicle";
}

/* Answers */

function linkCitations(root, count, onCite) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) {
    if (/\[\d/.test(walker.currentNode.data) && !walker.currentNode.parentElement.closest("code, a")) {
      nodes.push(walker.currentNode);
    }
  }
  for (const node of nodes) {
    // Matches [1] and [1, 3]
    const parts = node.data.split(/(\[\d+(?:\s*,\s*\d+)*\])/);
    node.replaceWith(
      ...parts.flatMap((part, i) => {
        if (i % 2 === 0) return part ? [part] : [];
        const numbers = part.match(/\d+/g).map(Number);
        if (numbers.some((n) => n < 1 || n > count)) return [part];
        return numbers.map((n) => {
          const button = el("button", { type: "button", className: "cite", textContent: n });
          button.setAttribute("aria-label", `Show source ${n}`);
          button.addEventListener("click", () => onCite(n));
          return button;
        });
      }),
    );
  }
}

function wrapPrecautions(root) {
  for (const heading of root.querySelectorAll("h2, h3")) {
    if (!/precaution|safety|warning/i.test(heading.textContent)) continue;
    const box = el("section", { className: "precautions" });
    heading.before(box);
    let node = heading;
    while (node && (node === heading || !/^H[1-3]$/.test(node.nodeName))) {
      const next = node.nextSibling;
      box.append(node);
      node = next;
    }
  }
}

function sourceItem(source, n) {
  const item = el("div", { className: "source" }, el("h4", { textContent: `${n}. ${source.title}` }));
  if (source.kind === "fault") {
    const list = el("dl");
    for (const [label, key] of [["Symptom", "symptom"], ["Clue", "clue"], ["Inspect", "inspection"], ["Fix", "action"], ["Record", "id"]]) {
      list.append(el("dt", { textContent: label }), el("dd", { textContent: source.fields[key] }));
    }
    item.append(list);
  } else {
    const { manual, page: number } = source.fields;
    item.append(el("p", { className: "extract", textContent: source.text }));
    const link = manualLink(manual, number, number ? `Read page ${number} in the manual` : "Open the manual");
    if (number) {
      // Diagrams are not in the text, so show the page itself.
      const picture = el("img", { loading: "lazy", src: pagePicture(manual, number), alt: `Page ${number} of the manual` });
      picture.addEventListener("error", () => picture.remove());
      link.prepend(picture);
    }
    item.append(link);
  }
  return item;
}

function createAnswer() {
  const body = el("div", { className: "body" }, el("p", { className: "waiting", textContent: "Checking the manuals and fault records" }));
  const extras = el("div");
  const root = el("article", { className: "answer" }, body, extras);
  $("thread").append(root);
  const state = { text: "", sources: [] };
  let frame = 0;

  function render() {
    frame = 0;
    if (!state.text) return;
    body.innerHTML = DOMPurify.sanitize(marked.parse(state.text), {
      FORBID_TAGS: ["img", "style", "form", "input", "button", "iframe", "video", "audio", "svg"],
      FORBID_ATTR: ["style", "class", "id"],
    });
    for (const link of body.querySelectorAll("a")) Object.assign(link, { target: "_blank", rel: "noopener noreferrer" });
    wrapPrecautions(body);
    linkCitations(body, state.sources.length, showSource);
  }

  function showSource(n) {
    const details = extras.querySelector(".sources");
    if (!details) return;
    details.open = true;
    const item = details.querySelectorAll(".source")[n - 1];
    for (const other of details.querySelectorAll(".lit")) other.classList.remove("lit");
    item.classList.add("lit");
    item.scrollIntoView({ block: "nearest" });
  }

  function note(text, bad = false) {
    extras.append(el("p", { className: bad ? "note bad" : "note", textContent: text }));
  }

  function finish(mode) {
    if (frame) cancelAnimationFrame(frame);
    render();
    if (!state.text) body.replaceChildren();
    if (mode === "records") {
      note("The AI model is not available right now, so this is copied straight from the manuals and fault records.");
    }
    if (state.text && state.sources.length) {
      const count = state.sources.length;
      extras.append(
        el("details", { className: "sources" },
          el("summary", { textContent: count === 1 ? "1 source" : `${count} sources` }),
          ...state.sources.map((s, i) => sourceItem(s, i + 1))),
      );
    }
    if (state.text) {
      const copy = el("button", { type: "button", className: "quiet", textContent: "Copy" });
      copy.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(state.text);
          copy.textContent = "Copied";
        } catch {
          copy.textContent = "Copy failed";
        }
        setTimeout(() => (copy.textContent = "Copy"), 1800);
      });
      extras.append(el("div", { className: "actions" }, copy));
    }
  }

  return {
    root,
    state,
    note,
    finish,
    add(text) {
      state.text += text;
      frame ||= requestAnimationFrame(() => {
        render();
        followScroll();
      });
    },
  };
}

/* Conversation */

let following = true;
const scroller = $("scroll");
for (const gesture of ["wheel", "touchmove"]) {
  scroller.addEventListener(gesture, () => (following = false), { passive: true });
}
// Follow the answer as it grows, but stop once the question reaches the top so its start stays in view.
function followScroll() {
  const question = [...$("thread").querySelectorAll(".asked")].at(-1);
  if (!following || !question) return;
  const top = question.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop;
  scroller.scrollTop = Math.min(scroller.scrollHeight - scroller.clientHeight, top - 12);
}

function save() {
  try {
    sessionStorage.setItem(STORE, JSON.stringify(messages));
  } catch {
    /* Private mode or full storage: the chat still works, it just will not survive a reload. */
  }
}

function addQuestion(text) {
  $("empty").hidden = true;
  $("newChat").hidden = false;
  const bubble = el("div", { className: "asked", textContent: text });
  $("thread").append(bubble);
  return bubble;
}

async function* readEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop();
    for (const block of blocks) {
      const event = block.match(/^event: (.*)$/m)?.[1];
      const data = block.match(/^data: (.*)$/m)?.[1];
      if (event && data) yield [event, JSON.parse(data)];
    }
  }
}

async function ask(text) {
  text = text.trim();
  if (!text || request) return;
  toggleMachine(false);
  addQuestion(text);
  const answer = createAnswer();
  following = true;
  followScroll();

  const controller = new AbortController();
  request = controller;
  $("send").textContent = "Stop";
  $("status").textContent = "Working on an answer";
  let mode = "interrupted";
  let failed = false;
  const fail = (message) => {
    failed = true;
    answer.note(message, true);
  };

  try {
    const response = await fetch(`/api/vehicles/${page.vehicle}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": document.querySelector('meta[name="csrf"]').content },
      body: JSON.stringify({
        messages: [...messages, { role: "user", content: text }].map(({ role, content }) => ({ role, content })),
      }),
      signal: controller.signal,
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      fail(body.error || "The server could not answer. Try again in a moment.");
      if (response.status === 401) answer.root.append(el("a", { href: "/login", textContent: "Sign in" }));
    } else {
      let finished = false;
      for await (const [event, data] of readEvents(response)) {
        if (event === "sources") answer.state.sources = data.sources;
        else if (event === "token") answer.add(data.text);
        else if (event === "error") fail(data.message);
        else if (event === "done") [mode, finished] = [data.mode, true];
      }
      if (!finished && !failed) fail("The connection dropped before the answer finished. Ask again.");
    }
  } catch (error) {
    if (error.name === "AbortError") answer.note("Stopped.");
    else fail("Could not reach the server. Check your connection and ask again.");
  }

  if (request !== controller) return; // a new chat was started meanwhile
  request = null;
  answer.finish(mode);
  $("send").textContent = "Ask";
  $("status").textContent = failed ? "The answer failed" : "Answer ready";
  if (answer.state.text) {
    messages.push(
      { role: "user", content: text },
      { role: "assistant", content: answer.state.text, sources: answer.state.sources, mode },
    );
    save();
  } else if (!$("question").value) {
    $("question").value = text; // nothing came back: keep the question ready to resend
    resize();
  }
  followScroll();
}

function newChat() {
  request?.abort();
  request = null;
  messages = [];
  save();
  for (const node of $("thread").querySelectorAll(".asked, .answer")) node.remove();
  $("empty").hidden = false;
  $("newChat").hidden = true;
  $("send").textContent = "Ask";
  toggleMachine(false);
  $("question").focus();
}

function restore() {
  try {
    messages = JSON.parse(sessionStorage.getItem(STORE)) || [];
  } catch {
    messages = [];
  }
  for (const message of messages) {
    if (message.role === "user") {
      addQuestion(message.content);
    } else {
      const answer = createAnswer();
      Object.assign(answer.state, { text: message.content, sources: message.sources || [] });
      answer.finish(message.mode);
    }
  }
  followScroll();
}

function resize() {
  const box = $("question");
  box.style.height = "auto";
  box.style.height = `${box.scrollHeight}px`;
}

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  if (request) {
    request.abort();
    return;
  }
  const text = $("question").value;
  if (!text.trim()) return;
  $("question").value = "";
  resize();
  ask(text);
});
$("question").addEventListener("input", resize);
$("question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!request) $("composer").requestSubmit();
  }
});
$("newChat").addEventListener("click", newChat);
$("showMachine").addEventListener("click", () => toggleMachine(!document.body.classList.contains("show-machine")));
for (const button of document.querySelectorAll("[data-ask]")) {
  button.addEventListener("click", () => ask(button.dataset.ask));
}

restore();
setUpMachine();
