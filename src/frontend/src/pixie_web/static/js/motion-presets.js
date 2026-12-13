// vendor/motion.js UMD build: a Motion globált definiálja (helyben, nem CDN)
const { animate } = window.Motion;

export const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const ease = [0.22, 1, 0.36, 1];

function release(el, props = ["opacity", "transform"]) {
  for (const p of props) el.style.removeProperty(p);
}

/** Kedvelés / mentés: rugós "pop" az ikonon. */
export function pop(el) {
  if (reduced || !el) return;
  const target = el.querySelector("svg") || el;
  animate(target, { scale: [0.6, 1.25, 1] }, { duration: 0.45, ease }).then(() => release(target, ["transform"]));
}

/** Dupla koppintásra megjelenő nagy szív a képen. */
export function heartBurst(el) {
  if (!el) return;
  if (reduced) return;
  animate(el, { opacity: [0, 1, 1, 0], scale: [0.4, 1.15, 1, 1.1] }, { duration: 0.9, ease, times: [0, 0.25, 0.7, 1] });
}

/** Dialógus belépése. */
export function sheetIn(el) {
  if (reduced) return;
  animate(el, { opacity: [0, 1], y: [24, 0], scale: [0.98, 1] }, { type: "spring", stiffness: 300, damping: 28 })
    .then(() => release(el));
}
