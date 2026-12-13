import { pop, sheetIn } from "./motion-presets.js";
import { shake, showAlert } from "./alerts.js";
import { initCarousels } from "./carousel.js";
import { initCreateForm } from "./create.js";

const body = document.body;

// ---- dialógusok (kedvelők listája, új üzenet) ----
function openSheet(d) {
  if (!d || d.open) return;
  d.showModal();
  sheetIn(d);
}
function initSheets(root) {
  const sheets = root.matches?.("dialog[data-sheet]") ? [root] : [...root.querySelectorAll("dialog[data-sheet]")];
  for (const d of sheets) {
    if (d.dataset.ready) continue;
    d.dataset.ready = "1";
    // a htmx által betöltött dialógus bezáráskor el is tűnik a DOM-ból
    d.addEventListener("close", () => { if (d.closest("#sheet-root")) d.remove(); });
    openSheet(d);
  }
}
document.addEventListener("click", (e) => {
  const opener = e.target.closest("[data-open-sheet]");
  if (opener) openSheet(document.querySelector(opener.dataset.openSheet));
  if (e.target.closest("[data-close]")) e.target.closest("dialog")?.close();
  // kattintás a háttérre (a dialógus saját területén kívül) → bezárás
  if (e.target.matches?.("dialog.sheet[open]")) e.target.close();
  // nyitott menük bezárása kívül kattintásra
  document.querySelectorAll("details.menu[open]").forEach((m) => { if (!m.contains(e.target)) m.open = false; });
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.querySelectorAll("details.menu[open]").forEach((m) => { m.open = false; });
});

// ---- karakterszámlálók ----
function initCounters(root) {
  root.querySelectorAll?.("[data-counter-for]").forEach((field) => {
    if (field.dataset.ready) return;
    field.dataset.ready = "1";
    const out = document.getElementById(field.dataset.counterFor);
    const max = field.getAttribute("maxlength");
    const upd = () => { if (out) out.textContent = `${field.value.length}/${max}`; };
    field.addEventListener("input", upd);
    upd();
  });
}

// ---- automatikus beküldés (pl. profilkép kiválasztása után) ----
function initAutosubmit(root) {
  root.querySelectorAll?.("form[data-autosubmit]").forEach((form) => {
    if (form.dataset.ready) return;
    form.dataset.ready = "1";
    form.addEventListener("change", () => form.requestSubmit());
  });
}

// ---- üzenetek: Enter = küldés, görgetés a legújabbhoz ----
const NEAR_BOTTOM = 120;
function threadScroller() {
  return document.querySelector("[data-thread-scroll]");
}
function scrollThreadToBottom(force = false) {
  const el = threadScroller();
  if (!el) return;
  const near = el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM;
  if (force || near) el.scrollTop = el.scrollHeight;
}
function initComposer(root) {
  root.querySelectorAll?.("textarea[data-enter-submit]").forEach((ta) => {
    if (ta.dataset.ready) return;
    ta.dataset.ready = "1";
    ta.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        if (ta.value.trim()) ta.form.requestSubmit();
      }
    });
    const grow = () => { ta.style.height = "auto"; ta.style.height = `${Math.min(ta.scrollHeight, 140)}px`; };
    ta.addEventListener("input", grow);
  });
}

function init(root) {
  if (!(root instanceof Element)) return;
  initCarousels(root);
  initSheets(root);
  initCounters(root);
  initAutosubmit(root);
  initComposer(root);
  initCreateForm(root);
  if (root.matches("[data-alert]")) showAlert(root);
  root.querySelectorAll("#alerts [data-alert]").forEach(showAlert);
  root.querySelectorAll(".shake").forEach((c) => { c.classList.remove("shake"); shake(c); });
  if (root.matches("[data-like], .act.save") && root.classList.contains("is-on")) pop(root);
}

// htmx:load a kezdeti betöltéskor (body) és minden új elemre lefut
body.addEventListener("htmx:load", (e) => {
  init(e.detail.elt);
  if (e.detail.elt === body || e.detail.elt.id === "main") scrollThreadToBottom(true);
});

// sikeres beküldés után az űrlap ürül (hozzászólás, üzenet)
body.addEventListener("htmx:afterRequest", (e) => {
  const form = e.detail.elt.closest?.("form[data-reset-on-success]");
  if (!form || !e.detail.successful || e.detail.elt !== form) return;
  form.reset();
  form.querySelector("textarea")?.style.removeProperty("height");
  form.closest(".post-side")?.querySelector(".no-comments")?.remove();
  if (form.matches(".composer")) scrollThreadToBottom(true);
});

// új üzenetek érkezésekor: a "még nincs üzenet" felirat eltűnik, görgetés le
body.addEventListener("htmx:afterSwap", (e) => {
  if (e.detail.target?.id !== "poller" && e.detail.elt?.id !== "poller") return;
  if (document.querySelector("#bubbles .bubble")) document.querySelector("[data-empty-thread]")?.remove();
  scrollThreadToBottom();
});

// a keresőmező helykitöltője a választott típushoz igazodik
const PLACEHOLDERS = {
  hashtag: "Hashtag keresése, pl. #naplemente",
  user: "Felhasználó keresése",
  image: "Írd le a képet, pl. „dog playing on the beach”",
};
document.addEventListener("change", (e) => {
  if (!e.target.matches?.(".segmented input[name=type]")) return;
  const input = e.target.form?.querySelector("[data-search-input]");
  if (input) { input.placeholder = PLACEHOLDERS[e.target.value] || ""; input.focus(); }
});
