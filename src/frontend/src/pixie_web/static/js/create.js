// Új poszt: több kép kiválasztása / behúzása, előnézet, törlés, korlátok kliensoldalon.
import { showAlert } from "./alerts.js";

const MAX_FILES = 10;
const MAX_BYTES = 8 * 1024 * 1024;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

export function initCreateForm(root) {
  const form = root.querySelector?.("[data-create-form]");
  if (!form || form.dataset.ready) return;
  form.dataset.ready = "1";
  const input = form.querySelector("[data-file-input]");
  const list = form.querySelector("[data-previews]");
  const hint = form.querySelector("[data-preview-hint]");
  const zone = form.querySelector("[data-dropzone]");
  let files = [];
  let urls = [];

  const notify = (msg) => {
    const box = document.getElementById("alerts");
    const tpl = document.getElementById("alert-template");
    if (!box || !tpl) return alert(msg);
    const el = tpl.content.firstElementChild.cloneNode(true);
    el.querySelector("[data-alert-title]").textContent = "Nem adható hozzá";
    el.querySelector("[data-alert-message]").textContent = msg;
    el.dataset.kind = "warning";
    el.classList.replace("error", "warning");
    box.prepend(el);
    showAlert(el);
  };

  const sync = () => {
    const dt = new DataTransfer();
    files.forEach((f) => dt.items.add(f));
    input.files = dt.files;
    urls.forEach((u) => URL.revokeObjectURL(u));
    urls = files.map((f) => URL.createObjectURL(f));
    list.replaceChildren(...files.map((f, i) => {
      const li = document.createElement("li");
      const img = document.createElement("img");
      img.src = urls[i];
      img.alt = `${i + 1}. kép: ${f.name}`;
      const del = document.createElement("button");
      del.type = "button";
      del.className = "preview-del";
      del.setAttribute("aria-label", `${i + 1}. kép eltávolítása`);
      del.textContent = "×";
      del.addEventListener("click", () => { files.splice(i, 1); sync(); });
      li.append(img, del);
      if (i === 0) li.classList.add("cover");
      return li;
    }));
    hint.hidden = files.length === 0;
    zone.classList.toggle("has-files", files.length > 0);
    input.required = files.length === 0;
  };

  const add = (incoming) => {
    for (const f of incoming) {
      if (!TYPES.includes(f.type)) { notify(`${f.name}: csak JPEG, PNG vagy WebP kép tölthető fel.`); continue; }
      if (f.size > MAX_BYTES) { notify(`${f.name}: legfeljebb 8 MB lehet.`); continue; }
      if (files.length >= MAX_FILES) { notify(`Legfeljebb ${MAX_FILES} kép tartozhat egy poszthoz.`); break; }
      files.push(f);
    }
    sync();
  };

  input.addEventListener("change", () => add([...input.files]));
  ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((t) => zone.addEventListener(t, () => zone.classList.remove("drag")));
  zone.addEventListener("drop", (e) => { e.preventDefault(); add([...(e.dataTransfer?.files || [])]); });
  form.addEventListener("submit", (e) => {
    if (!files.length) { e.preventDefault(); notify("Válassz ki legalább egy képet."); return; }
    const btn = form.querySelector("[data-submit]");
    btn.disabled = true;
    btn.lastChild.textContent = " Feltöltés…";
  });
}
