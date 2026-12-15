import { mapView, studioView } from "./media.js";

const $ = (selector, root = document) => root.querySelector(selector);
const all = (selector, root = document) => [...root.querySelectorAll(selector)];
const main = $("main");
const config = await (await fetch("config")).json();
const views = {
  overview, orders, projects, notes, board, preview, map: mapView, reports, invoice, studio: studioView, inbox
};
const sections = new Map();
let app = config.app;
let view, section, state;

// The observer samples current DOM content, clipping and hit testing. It has no pass/fail logic.
function bounds(node) {
  const {x, y, width, height, right, bottom} = node.getBoundingClientRect();
  const visible = node.checkVisibility({opacityProperty: true, visibilityProperty: true})
    && width > 1 && height > 1 && x >= 0 && y >= 0 && right <= innerWidth && bottom <= innerHeight
    && [[x+width/2,y+height/2], [x+1,y+height/2], [right-1,y+height/2],
        [x+width/2,y+1], [x+width/2,bottom-1]].every(
      ([cx, cy]) => node.contains(document.elementFromPoint(cx, cy)));
  return {x, y, width, height, visible};
}

function snapshot() {
  const result = $("[data-result]", section);
  const resultBounds = result ? bounds(result) : null;
  const targets = {};
  for (const node of all("[data-target]")) {
    if (node.closest("[hidden]")) continue;
    targets[node.dataset.target] = bounds(node);
  }
  return {
    app, view, active: document.visibilityState === "visible",
    viewport: [innerWidth, innerHeight, devicePixelRatio], page: scrollY, targets,
    data: state(), result: result?.innerText ?? "", resultBounds, visible: resultBounds?.visible ?? false,
  };
}

// Only browser events inside this document. These cannot attest to a desktop pointer or video.
const pointer = [];
let dropped = 0;
for (const kind of ["pointerdown", "pointermove", "pointerup", "pointercancel", "wheel"]) {
  document.addEventListener(kind, e => {
    if (!e.isTrusted) return;
    if (pointer.length >= 512) {
      dropped++;
      return;
    }
    pointer.push([performance.now(), kind, e.clientX, e.clientY, e.deltaX ?? 0, e.deltaY ?? 0]);
  }, {capture: true, passive: true});
}

let seq = 0, pending = Promise.resolve(), sending = 0, failed = false;
function send(kind, value = null) {
  if (failed) return;
  const body = JSON.stringify({seq: ++seq, ms: performance.now(), kind, value,
                               screen: snapshot(), pointer, dropped});
  pointer.length = dropped = 0;
  sending++;
  // A missed write is never resent. Losing the observer stops this attempt.
  pending = pending.then(async () => {
    const response = await fetch("event", {method: "POST", headers: {"Content-Type": "application/json"}, body});
    if (!response.ok) throw new Error("workspace disconnected");
    return response.json();
  }).finally(() => sending--);
  pending.catch(() => {
    failed = true;
    $("#error").hidden = false;
    main.inert = true;
    $("nav").inert = true;
  });
  return pending;
}

function button(name, label = name, extra = "") {
  return `<button type="button" aria-label="${name}" data-target="${name}" ${extra}>${label}</button>`;
}

function heading(title, caption) {
  return `<div class="heading"><div><small>${caption}</small><h1>${title}</h1></div></div>`;
}

function openView(key) {
  view = key;
  document.body.className = app;
  $("#brand").textContent = app === "harbor" ? "Harbor" : "Folio";
  document.title = `${$("#brand").textContent} · ${key[0].toUpperCase() + key.slice(1)}`;
  for (const tab of all("nav button")) {
    tab.setAttribute("aria-current", tab.dataset.view === key ? "page" : "false");
  }
  if (section) section.hidden = true;
  if (!sections.has(key)) {
    section = document.createElement("section");
    section.id = key;
    main.append(section);
    state = views[key](section, {button, heading, send, $, all});
    sections.set(key, {section, state});
  } else {
    ({section, state} = sections.get(key));
    section.hidden = false;
  }
}

const tabs = ["overview", "orders", "projects", "notes", "board", "preview", "map", "reports", "invoice", "studio"];
$("nav").innerHTML = tabs.map((key, i) => {
  const name = key[0].toUpperCase() + key.slice(1);
  return button(name, `<span aria-hidden="true">${String(i + 1).padStart(2, "0")}</span>${name}`,
                `data-view="${key}"`);
}).join("");
$("nav").onclick = e => {
  const tab = e.target.closest("button");
  if (!tab || tab.dataset.view === view) return;
  openView(tab.dataset.view);
  send("navigate", view);
};

function overview(root) {
  root.innerHTML = heading("Overview", "Workspace") + `
    <div class="paper summary"><small>Fulfillment</small><h2>Order status</h2>
    <div class="bars" aria-hidden="true">${config.orders.map(([, , status, amount]) =>
      `<i class="${status}" style="height:${amount / 10}%"></i>`).join("")}</div>
    <p data-result>12 orders · 4 open · 8 closed</p></div>`;
  return () => ({orders: config.orders.length});
}

function orders(root) {
  // Only six reusable buttons exist, even though the rail has fourteen rows.
  const labels = ["All orders", "Under $250", "$250 – $499", "$500 or more", "Cedar Press", "Field Notes",
                  "Oak Studio", "Salt & Pine", "Paper Mill", "Meridian", "Closed", "East Wharf",
                  "Forest Club", "Alpine Goods"];
  const stride = 48;
  root.innerHTML = heading("Orders", "Sales ledger") + `
    <div class="order-layout">
      <aside id="filters" aria-label="Order filters">
        ${button("Filters", 'Filters <span aria-hidden="true">⌄</span>', 'aria-expanded="true"')}
        <div id="pool" style="height:${labels.length * stride}px">
          ${Array.from({length: 6}, () => '<button type="button"></button>').join("")}
        </div>
      </aside>
      <div class="paper ledger">
        <div class="toolbar"><div role="group" aria-label="Order status">
          ${button("All") }${button("Open")}</div>
          <strong role="status" data-result></strong>
        </div>
        <table><thead><tr><th>Order</th><th>Customer</th><th>Status</th><th>Amount</th></tr></thead>
          <tbody></tbody></table>
      </div>
    </div>`;
  const panel = $("#filters", root), head = $("button", panel), pool = $("#pool", root);
  const slots = all("button", pool), toolbar = all(".toolbar button", root);
  const table = $("tbody", root), result = $("[data-result]", root);
  let filter = "All", selection = null;
  function recycle() {
    const first = Math.min(Math.floor(panel.scrollTop / stride), labels.length - slots.length);
    for (const [position, slot] of slots.entries()) {
      const index = first + position;
      slot.style.top = `${index * stride}px`;
      slot.dataset.target = slot.textContent = labels[index];
      slot.setAttribute("aria-pressed", filter === labels[index] || (filter === "All" && !index));
    }
  }
  function render(label) {
    filter = label === "All orders" ? "All" : label;
    const rows = config.orders.filter(([,name,status,amount]) => {
      if (filter === "Under $250") return amount < 250;
      if (filter === "$250 – $499") return amount >= 250 && amount < 500;
      if (filter === "$500 or more") return amount >= 500;
      return filter === "All" || filter === status || filter === name;
    });
    for (const item of toolbar) item.setAttribute("aria-pressed", item.dataset.target === filter);
    recycle();
    result.textContent = `${rows.length} ${filter === "All" ? "" : filter.toLowerCase() + " "}order${rows.length === 1 ? "" : "s"}`;
    table.innerHTML = rows.map(([ref,name,status,amount]) => `<tr><td>${ref}</td><td>${name}</td>
      <td><span class="badge ${status}">${status}</span></td><td>$${amount}.00</td></tr>`).join("");
  }
  panel.onscroll = () => {
    recycle();
    send("panel", panel.scrollTop);
  };
  head.onclick = () => {
    pool.hidden = !pool.hidden;
    head.setAttribute("aria-expanded", !pool.hidden);
    send("toggle", !pool.hidden);
  };
  for (const item of [...toolbar, ...slots]) item.onclick = () => {
    selection = {name: item.dataset.target, ...bounds(item)};
    render(item.dataset.target);
    send("filter", filter);
  };
  render("All");
  return () => ({
    filter, selection, rows: all("tr", table).map(row => [row.cells[0].innerText, row.cells[2].innerText]),
    panel: panel.scrollTop, headerY: head.getBoundingClientRect().y, fold: panel.getBoundingClientRect().bottom,
    closedY: pool.getBoundingClientRect().y + stride * labels.indexOf("Closed")
  });
}

function projects(root) {
  root.innerHTML = heading("Projects", "Planning") + `<div class="split">
    <form class="paper stack" autocomplete="off"><h2>New project</h2>
      <label>Name<input name="project" data-target="Name" required maxlength="64"></label>
      <label>City<input name="city" data-target="City" required maxlength="64"></label>
      <button class="primary" data-target="Save">Save</button>
    </form>
    <div class="paper stack"><h2>Project list</h2><div class="items" role="status"></div></div></div>`;
  const form = $("form", root), list = $(".items", root);
  const name = form.elements.project, city = form.elements.city;
  form.onsubmit = async e => {
    e.preventDefault();
    const {record} = await send("save-project", {name: name.value, city: city.value});
    const row = document.createElement("p");
    row.dataset.result = "";
    row.dataset.name = record.name;
    row.dataset.city = record.city;
    row.textContent = `${record.name} · ${record.city}`;
    list.prepend(row);
  };
  return () => ({name: name.value, city: city.value,
    rows: all("p", list).map(row => ({name: row.dataset.name, city: row.dataset.city}))});
}

function notes(root) {
  root.innerHTML = heading("Notes", "Documents") + `<div class="split">
    <div class="paper stack"><h2>New note</h2>
      <div role="textbox" aria-multiline="true" aria-label="Note" contenteditable="true"
           data-target="Note" spellcheck="false"></div>
      ${button("Save", "Save", 'class="primary"')}</div>
    <div class="paper stack"><h2>Recent notes</h2><div class="items" role="status"></div></div></div>`;
  const editor = $("[contenteditable]", root), list = $(".items", root);
  editor.ondrop = e => e.preventDefault();
  editor.onpaste = e => {
    e.preventDefault();
    const range = getSelection().getRangeAt(0);
    range.deleteContents();
    range.insertNode(document.createTextNode(e.clipboardData.getData("text/plain")));
    getSelection().collapseToEnd();
    editor.dispatchEvent(new Event("input", {bubbles: true}));
  };
  $("button", root).onclick = async () => {
    const {record} = await send("save-note", editor.innerText);
    const item = document.createElement("p");
    item.dataset.result = "";
    item.textContent = record.text;
    list.prepend(item);
  };
  return () => ({text: editor.innerText, recent: all("p", list).map(row => row.innerText)});
}

function board(root) {
  const lanes = ["To do", "Doing", "Done"];
  root.innerHTML = heading("Board", "Project flow") + `<div class="lanes">${lanes.map((lane, i) =>
    `<div class="lane" data-target="${lane}" role="group" aria-label="${lane}"><h2>${lane}</h2>
       ${i ? "" : button("Atlas", "Atlas", 'class="card"')}</div>`).join("")}</div>
    <p role="status" data-result></p>`;
  const card = $(".card", root);
  let start;
  card.onpointerdown = e => {
    if (e.button !== 0 || start) return;
    start = {x: e.clientX, y: e.clientY, id: e.pointerId};
    card.setPointerCapture(e.pointerId);
    send("drag", card.innerText);
  };
  card.onpointermove = e => {
    if (start?.id !== e.pointerId) return;
    card.style.transform = `translate(${e.clientX - start.x}px, ${e.clientY - start.y}px) rotate(-2deg)`;
  };
  card.onpointerup = card.onpointercancel = async e => {
    if (start?.id !== e.pointerId) return;
    start = null;
    card.style.transform = "";
    const lane = document.elementFromPoint(e.clientX, e.clientY)?.closest(".lane");
    if (e.type === "pointercancel" || !lane || lane === card.parentElement) {
      send("cancel-drag");
      return;
    }
    const {record} = await send("move", {card: card.innerText, to: lane.dataset.target});
    lane.append(card);
    $("[data-result]", root).textContent = `${record.card} in ${record.to}`;
  };
  return () => Object.fromEntries(all(".lane", root).map(lane =>
    [lane.dataset.target, all(".card", lane).map(node => node.innerText)]));
}

function preview(root) {
  root.innerHTML = heading("Preview", "Reading room") + `<div class="paper">
    <div class="menubar">${button("View", "View ▾", 'aria-haspopup="menu" aria-expanded="false"')}
    <div role="menu" hidden>
      ${button("Theme", "Theme ›", 'role="menuitem" aria-haspopup="menu" aria-expanded="false"')}
      <div role="menu" hidden>${["Light", "Dark", "Sepia"].map(t =>
        button(t, t, 'role="menuitem"')).join("")}</div>
    </div><strong role="status" data-result>Light preview</strong></div>
    <article class="Light"><small>Field journal / 04</small><h2>At the water’s edge</h2>
    <p>We left before sunrise. By the time we reached the old pier, the morning fog had lifted.</p>
    <div class="landscape" aria-hidden="true"></div></article></div>`;
  const [viewButton, themeButton, ...options] = all("button", root);
  const [menu, submenu] = all('[role="menu"]', root), page = $("article", root);
  function close() {
    menu.hidden = submenu.hidden = true;
    for (const trigger of [viewButton, themeButton]) trigger.setAttribute("aria-expanded", "false");
  }
  viewButton.onclick = () => {
    if (!menu.hidden) return close();
    menu.hidden = false;
    viewButton.setAttribute("aria-expanded", "true");
    send("menu", "View");
  };
  themeButton.onpointerenter = themeButton.onclick = () => {
    if (!submenu.hidden) return;
    submenu.hidden = false;
    themeButton.setAttribute("aria-expanded", "true");
    send("menu", "Theme");
  };
  for (const option of options) option.onclick = () => {
    page.className = option.innerText;
    $("[data-result]", root).textContent = `${page.className} preview`;
    close();
    send("theme", page.className);
  };
  root.onkeydown = e => { if (e.key === "Escape") close(); };
  return () => ({
    theme: page.className, menus: all('[aria-expanded="true"]', root).map(node => node.dataset.target),
    dark: getComputedStyle(page).backgroundColor === "rgb(24, 34, 44)" && bounds(page).visible
  });
}

function reports(root) {
  root.innerHTML = heading("Reports", "Orders") + `<div class="paper stack report"><h2>Order summary</h2>
    <div class="total"><small>Total sales</small><strong>$${config.orders.reduce((sum,row) => sum + row[3], 0)}.00</strong></div>
    <p>12 orders · 4 open · 8 closed</p>
    <div class="menubar">${button("Export", "Export ▾", 'class="primary" aria-haspopup="menu"')}
      <div role="menu" hidden>${button("CSV", "CSV", 'role="menuitem"')}</div></div>
    <div class="save" hidden><small>Destination</small><p>Scratch exports / orders.csv</p>
      ${button("Save orders.csv", "Save orders.csv", 'class="primary"')}</div>
    <strong role="status" data-result></strong></div>`;
  const [open, csv, save] = all("button", root), menu = $('[role="menu"]', root), dialog = $(".save", root);
  const result = $("[data-result]", root);
  open.onclick = () => {
    menu.hidden = !menu.hidden;
    send("menu", "Export");
  };
  csv.onclick = () => {
    menu.hidden = true;
    dialog.hidden = false;
    send("format", "CSV");
  };
  save.onclick = async () => {
    const {file} = await send("export", "orders.csv");
    dialog.hidden = true;
    result.dataset.file = file;
    result.textContent = `${file} saved`;
  };
  return () => ({file: result.dataset.file ?? "", menu: !menu.hidden ? "Export" : !dialog.hidden ? "CSV" : ""});
}

function reference() {
  return {reference: $("#reference").value, note: $("#memo")?.value ?? null};
}

function invoice(root) {
  root.innerHTML = heading("Invoice", "Accounts") + `<div class="paper stack report">
    <h2>Lighthouse Editions</h2><label>Invoice reference
    <input id="reference" readonly data-target="Invoice reference" value="LIME-24"></label>
    <p>Harbor collection · 12 copies</p><strong>$240.00</strong>
    ${button("Switch apps", "Switch apps ↗", 'class="primary"')}</div>`;
  $("button", root).onclick = () => {
    app = app === "harbor" ? "folio" : "harbor";
    openView("inbox");
    send("switch", app);
  };
  return reference;
}

function inbox(root) {
  root.innerHTML = heading("Quick note", "Notebook") + `<div class="paper stack">
    <label>Reference note<textarea id="memo" data-target="Reference note" autocomplete="off"
       spellcheck="false" maxlength="64"></textarea></label><strong role="status" data-result></strong></div>`;
  $("#memo", root).oninput = e => $("[data-result]", root).textContent = e.target.value;
  return reference;
}

let previousNote = "";
document.addEventListener("input", e => {
  let text = e.target.value ?? e.target.innerText;
  if (e.target.isContentEditable) {
    // During Enter only, the temporary empty paragraph contributes an extra placeholder
    // line break. Never normalize the editor, the saved document or its readback.
    if (e.inputType === "insertParagraph" && text === previousNote + "\n\n"
        && e.target.lastElementChild?.outerHTML === "<div><br></div>") {
      text = previousNote + "\n";
    }
    // A single multiline Chromium insert can report each line with the same final innerText.
    if (text === previousNote) return;
    previousNote = text;
  }
  send("input", {field: e.target.dataset.target, text});
});
history.scrollRestoration = "manual";
// Create the destination before the attempt so the initial observation reads its actual value.
if (config.view === "invoice") openView("inbox");
openView(config.view);
send("ready");
addEventListener("scroll", () => send("page", scrollY));
addEventListener("resize", () => send("resize"));
document.addEventListener("visibilitychange", () => send("visibility", document.visibilityState));
setInterval(() => { if (!sending) send("sample"); }, 300);
