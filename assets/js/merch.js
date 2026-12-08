// Merch carousel. The item in the middle is a 3D model rendered in Blender (tools/merch-3d.py) as a
// ring of pictures, one every few degrees: it spins slowly counter-clockwise by itself, and visitors
// can drag it to spin it either way; let go and it coasts back into the slow turn. Neighbouring
// pictures are cross-faded, so the turn is smooth. Until an item's pictures have loaded (or if they
// can't), it shows its front photo. Swipe the backdrop, use the arrows or the thumbnails, or click a
// neighbouring item to move along. Without JS the page shows a plain grid of photos.
const root = document.querySelector("[data-merch]");
if (root) {
  const items = [...root.querySelectorAll(".merch-item")];
  const n = items.length;
  const prev = root.querySelector(".merch-prev");
  const next = root.querySelector(".merch-next");
  const hint = document.querySelector(".merch-hint");
  const rail = document.querySelector(".merch-rail");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const DRIFT = reduce ? 0 : 360 / 36000; // degrees per ms: one slow turn every 36 seconds

  let active = 0;
  let angle = 0, vel = 0, boost = 0; // degrees; extra spin from a flick (deg/ms); degrees still to turn from a key press
  let drag = null;
  let swiped = false;
  let visible = false;
  let last = 0;
  let drawn = null;

  const spinOf = (li) => li.querySelector(".merch-spin");
  const spin = () => spinOf(items[active]);

  // Load an item's turntable pictures once; resolves with the decoded images, or null if any fail.
  const frames = new Map();
  function load(li) {
    if (!frames.has(li)) {
      const count = Number(li.dataset.frames) || 0;
      const urls = Array.from({ length: count }, (_, k) => `${li.dataset.spin}${String(k + 1).padStart(2, "0")}.webp`);
      frames.set(li, !count ? Promise.resolve(null) : Promise.all(urls.map((u) => {
        const img = new Image();
        img.src = u;
        return img.decode().then(() => img);
      })).catch(() => null));
    }
    return frames.get(li);
  }

  items.forEach((li, i) => {
    const canvas = document.createElement("canvas");
    canvas.className = "merch-canvas";
    canvas.setAttribute("aria-hidden", "true");
    spinOf(li).append(canvas);
    const shadow = document.createElement("i");
    shadow.className = "merch-shadow";
    spinOf(li).before(shadow);
    const pick = document.createElement("button");
    pick.type = "button";
    pick.className = "merch-pick";
    pick.setAttribute("aria-label", `Show ${li.dataset.name}`);
    pick.addEventListener("click", () => { if (!swiped) go(i); });
    li.append(pick);
    if (rail) {
      const thumb = document.createElement("button");
      thumb.type = "button";
      thumb.className = "merch-thumb";
      thumb.setAttribute("aria-label", `Show ${li.dataset.name}`);
      thumb.innerHTML = `<img src="${li.querySelector(".merch-front").src}" alt="" width="90" height="100" loading="lazy" decoding="async">`;
      thumb.addEventListener("click", () => go(i));
      rail.append(thumb);
    }
  });
  prev.hidden = next.hidden = hint.hidden = false;
  if (rail) rail.hidden = false;

  // Draw the active item at the current angle: the two nearest pictures, cross-faded.
  function draw() {
    const li = items[active];
    const imgs = li._frames;
    if (!imgs) return;
    const canvas = li.querySelector(".merch-canvas");
    const dpr = Math.min(devicePixelRatio || 1, 2);
    const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; drawn = null; }
    const pos = ((((angle % 360) + 360) % 360) / 360) * imgs.length;
    const k = Math.floor(pos) % imgs.length, f = pos - Math.floor(pos);
    const key = `${active}:${k}:${f.toFixed(2)}`;
    if (key === drawn) return;
    drawn = key;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, w, h);
    ctx.globalAlpha = 1;
    ctx.drawImage(imgs[k], 0, 0, w, h);
    ctx.globalAlpha = f;
    ctx.drawImage(imgs[(k + 1) % imgs.length], 0, 0, w, h);
  }

  function show(li) {
    load(li).then((imgs) => {
      if (!imgs) return; // keep the photo
      li._frames = imgs;
      li.classList.add("is-spin");
      if (li === items[active]) { drawn = null; draw(); }
      // Then quietly fetch the neighbours, so the next item is ready to spin.
      const i = items.indexOf(li);
      [i + 1, i - 1].forEach((j) => load(items[(j + n) % n]));
    });
  }

  function layout() {
    items.forEach((li, i) => {
      let o = (((i - active) % n) + n) % n;
      if (o > n / 2) o -= n;
      li.style.setProperty("--o", o);
      li.style.setProperty("--a", Math.min(Math.abs(o), 2));
      li.classList.toggle("is-active", o === 0);
      li.classList.toggle("is-far", Math.abs(o) > 1);
      li.setAttribute("aria-hidden", Math.abs(o) > 1 ? "true" : "false");
      li.querySelector(".merch-pick").tabIndex = Math.abs(o) === 1 ? 0 : -1;
      li.querySelector(".merch-pick").hidden = o === 0;
      if (rail) rail.children[i].setAttribute("aria-current", o === 0 ? "true" : "false");
    });
    const li = items[active];
    const sp = spin();
    sp.tabIndex = 0;
    sp.setAttribute("role", "group");
    sp.setAttribute("aria-label", `${li.dataset.name}. Drag to spin it, or press Enter to turn it around.`);
    hint.textContent = `${String(active + 1).padStart(2, "0")} / ${String(n).padStart(2, "0")} · Drag to spin it. Swipe or use the arrows for the next one.`;
  }

  function go(i) {
    const to = ((i % n) + n) % n;
    if (to === active) return;
    const old = spinOf(items[active]);
    old.tabIndex = -1;
    old.removeAttribute("role");
    old.removeAttribute("aria-label");
    items[active].classList.remove("is-spin"); // neighbours show their photo
    active = to;
    angle = vel = boost = 0; // each item arrives facing you
    drawn = null;
    layout();
    if (items[active]._frames) items[active].classList.add("is-spin");
    show(items[active]);
    draw();
  }

  root.addEventListener("pointerdown", (e) => {
    if (e.button || e.target.closest(".merch-arrow")) return;
    const onItem = !!e.target.closest(".is-active .merch-spin");
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t: e.timeStamp, v: 0, onItem };
    swiped = false;
    if (onItem) { vel = boost = 0; spin().setPointerCapture(e.pointerId); }
  });
  root.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id || !drag.onItem) return;
    const dx = e.clientX - drag.x, dt = Math.max(e.timeStamp - drag.t, 1);
    angle += dx * 0.5; // drag right: the front turns to the right
    drag.v = 0.5 * dx / dt * 0.5 + drag.v * 0.5;
    drag.x = e.clientX; drag.t = e.timeStamp;
    draw();
  });
  const release = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const d = drag; drag = null;
    if (d.onItem) { vel = e.timeStamp - d.t < 80 ? Math.max(-1.5, Math.min(1.5, d.v)) : 0; return; }
    const dx = e.clientX - d.x0, dy = e.clientY - d.y0;
    if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy)) {
      swiped = true;
      setTimeout(() => (swiped = false), 50);
      go(active + (dx < 0 ? 1 : -1));
    }
  };
  root.addEventListener("pointerup", release);
  root.addEventListener("pointercancel", () => (drag = null));

  prev.addEventListener("click", () => go(active - 1));
  next.addEventListener("click", () => go(active + 1));

  root.addEventListener("keydown", (e) => {
    if (e.target === spin() && (e.key === "Enter" || e.key === " ")) { boost += 180; e.preventDefault(); }
    else if (e.key === "ArrowLeft") { go(active - 1); e.preventDefault(); }
    else if (e.key === "ArrowRight") { go(active + 1); e.preventDefault(); }
  });

  function tick(t) {
    if (!visible) return;
    const dt = Math.min(t - last, 40);
    last = t;
    if (!drag || !drag.onItem) {
      const step = boost * (1 - Math.exp(-dt / 220)); // a key press turns it around smoothly
      boost -= step;
      angle += (DRIFT + vel) * dt + step;
      vel *= Math.exp(-dt / 600);
    }
    draw();
    requestAnimationFrame(tick);
  }
  new IntersectionObserver(([entry]) => {
    const was = visible;
    visible = entry.isIntersecting;
    if (visible && !was) { last = performance.now(); requestAnimationFrame(tick); }
  }).observe(root);

  layout();
  show(items[active]);
}
