// Felugró értesítések: belépő/kilépő animáció, automatikus eltűnés, kliensoldali tartalék.
import { reduced } from "./motion-presets.js";

const { animate } = window.Motion;
const MAX_VISIBLE = 3;
const ease = [0.22, 1, 0.36, 1];

const STATUS_TEXT = {
  0: ["Nincs kapcsolat", "Ellenőrizd az internetkapcsolatot, majd próbáld újra."],
  400: ["Érvénytelen kérés", "Ellenőrizd a megadott adatokat, és próbáld újra."],
  403: ["Nincs jogosultságod", "Ehhez a művelethez nincs hozzáférésed."],
  404: ["Nem található", "A keresett tartalom nem létezik, vagy törölték."],
  429: ["Túl sok próbálkozás", "Várj egy kicsit, mielőtt újra próbálkozol."],
  timeout: ["Időtúllépés", "A szerver nem válaszolt időben. Próbáld újra."],
  default: ["Valami hiba történt", "Váratlan hiba lépett fel. Próbáld újra később."],
};

function container() {
  return document.getElementById("alerts");
}

/** Popup eltüntetése animációval. */
export function dismissAlert(el) {
  if (!el || el.classList.contains("is-leaving")) return;
  el.classList.add("is-leaving");
  if (reduced) return el.remove();
  const h = el.offsetHeight;
  animate(el, { opacity: 0, scale: 0.92, y: -10, filter: "blur(4px)" }, { duration: 0.28, ease })
    .then(() => animate(el, { height: [h, 0], marginTop: [0, -10] }, { duration: 0.22, ease }))
    .then(() => el.remove());
}

/** Új popup belépése (szervertől vagy kliensoldalról). */
export function showAlert(el) {
  if (el.dataset.shown) return;
  el.dataset.shown = "1";
  // a legrégebbiek eltűnnek, ha túl sok van
  const live = [...container().querySelectorAll(".alert-pop:not(.is-leaving)")];
  live.slice(MAX_VISIBLE).forEach(dismissAlert);

  el.querySelector(".alert-timer")?.addEventListener("animationend", () => dismissAlert(el));
  if (reduced) return;
  animate(el, { opacity: [0, 1], y: [-24, 0], scale: [0.94, 1], filter: ["blur(8px)", "blur(0px)"] },
    { type: "spring", stiffness: 380, damping: 30 })
    .then(() => ["opacity", "transform", "filter"].forEach((p) => el.style.removeProperty(p)));
  // hibánál apró "ráugrás" az ikonon
  if (el.dataset.kind === "error" || el.dataset.kind === "warning") {
    const icon = el.querySelector(".alert-icon");
    animate(icon, { rotate: [0, -14, 12, -8, 5, 0], scale: [0.7, 1.08, 1] }, { duration: 0.6, ease, delay: 0.08 })
      .then(() => icon.style.removeProperty("transform"));
  }
}

/** Kliensoldali popup (pl. hálózati hiba, ahol a szerver nem válaszolt). */
export function clientAlert(key) {
  const tpl = document.getElementById("alert-template");
  const box = container();
  if (!tpl || !box) return;
  const [title, message] = STATUS_TEXT[key] ?? (Number(key) >= 500 ? STATUS_TEXT.default : STATUS_TEXT.default);
  const el = tpl.content.firstElementChild.cloneNode(true);
  el.querySelector("[data-alert-title]").textContent = title;
  el.querySelector("[data-alert-message]").textContent = message;
  box.prepend(el);
  showAlert(el);
}

/** Az űrlap (kártyája) megrázása sikertelen beküldéskor. */
export function shake(el) {
  const card = el?.closest?.(".auth-card, .card, .composer, .sheet, .add-comment") ?? el;
  if (!card || reduced) return;
  card.classList.remove("shake");
  void card.offsetWidth; // újraindítja a CSS animációt
  card.classList.add("shake");
  card.addEventListener("animationend", () => card.classList.remove("shake"), { once: true });
}

// --- eseménykezelők ---
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-dismiss]");
  if (btn) dismissAlert(btn.closest(".alert-pop"));
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") container()?.querySelectorAll(".alert-pop").forEach(dismissAlert);
});

document.body.addEventListener("htmx:responseError", (e) => {
  const { xhr, elt } = e.detail;
  if (elt?.closest?.("form")) shake(elt.closest("form"));
  // a szerver már küldött popupot (HX-Retarget: #alerts) → nincs dupla
  if (xhr.getResponseHeader("HX-Retarget")) return;
  clientAlert(xhr.status);
});
document.body.addEventListener("htmx:sendError", () => clientAlert(0));
document.body.addEventListener("htmx:timeout", () => clientAlert("timeout"));
