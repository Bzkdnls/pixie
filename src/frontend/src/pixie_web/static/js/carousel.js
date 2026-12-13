// Képkarusszel: scroll-snap sáv, nyilak, pöttyök, billentyűk, dupla koppintás = kedvelés.
import { heartBurst } from "./motion-presets.js";

function update(car) {
  const track = car.querySelector("[data-track]");
  const n = Number(car.dataset.count || 1);
  if (n < 2) return;
  const i = Math.round(track.scrollLeft / Math.max(1, track.clientWidth));
  car.querySelectorAll(".car-dots span").forEach((d, k) => d.classList.toggle("is-on", k === i));
  const counter = car.querySelector("[data-counter]");
  if (counter) counter.textContent = `${i + 1}/${n}`;
  car.querySelector("[data-prev]")?.toggleAttribute("hidden", i <= 0);
  car.querySelector("[data-next]")?.toggleAttribute("hidden", i >= n - 1);
}

function go(car, dir) {
  const track = car.querySelector("[data-track]");
  track.scrollBy({ left: dir * track.clientWidth, behavior: "smooth" });
}

function likeFromImage(car) {
  heartBurst(car.querySelector(".heart-burst"));
  const root = car.closest(".post-card, .post-detail");
  const btn = root?.querySelector("[data-like]");
  if (btn && !btn.classList.contains("is-on") && !btn.classList.contains("htmx-request")) btn.click();
}

export function initCarousels(root) {
  const cars = root.matches?.("[data-carousel]") ? [root] : [...root.querySelectorAll("[data-carousel]")];
  for (const car of cars) {
    if (car.dataset.ready) continue;
    car.dataset.ready = "1";
    const track = car.querySelector("[data-track]");
    let raf = 0;
    track.addEventListener("scroll", () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => update(car));
    }, { passive: true });
    car.querySelector("[data-prev]")?.addEventListener("click", () => go(car, -1));
    car.querySelector("[data-next]")?.addEventListener("click", () => go(car, 1));
    track.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") { e.preventDefault(); go(car, -1); }
      if (e.key === "ArrowRight") { e.preventDefault(); go(car, 1); }
    });
    // dupla koppintás érintőképernyőn is (a dblclick mobilon nem mindig jön)
    let lastTap = 0;
    track.addEventListener("dblclick", (e) => { e.preventDefault(); likeFromImage(car); });
    track.addEventListener("touchend", (e) => {
      if (e.touches.length) return;
      const now = Date.now();
      if (now - lastTap < 300) { e.preventDefault(); likeFromImage(car); lastTap = 0; } else lastTap = now;
    });
  }
}
