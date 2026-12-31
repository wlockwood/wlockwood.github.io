// Reveals the background topo map around the pointer. With no pointer on screen,
// the bubble takes a random walk between high points.
(() => {
  const layer = document.querySelector('.topo');
  if (!layer) return;

  const points = JSON.parse(layer.dataset.points);
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const SPEED = 110; // px per second while wandering
  const DWELL = 2500; // ms spent at each point

  let pos = null; // bubble centre in viewport px
  let target = null;
  let previous = null;
  let leg = null; // { from, start, duration }
  let frame = 0;

  // The map is a centred square that covers the viewport, matching the CSS.
  function toScreen([x, y]) {
    const w = layer.clientWidth;
    const h = layer.clientHeight;
    const side = Math.max(w, h);
    return { x: (w - side) / 2 + x * side, y: (h - side) / 2 + y * side };
  }

  // True when a useful part of the bubble would be on screen at this point.
  function onScreen(point) {
    const { x, y } = toScreen(point);
    const reach = parseFloat(getComputedStyle(layer).getPropertyValue('--r-reach')) || 100;
    const dx = Math.max(-x, 0, x - layer.clientWidth);
    const dy = Math.max(-y, 0, y - layer.clientHeight);
    return Math.hypot(dx, dy) < reach;
  }

  function move(x, y) {
    pos = { x, y };
    layer.style.setProperty('--mx', `${x}px`);
    layer.style.setProperty('--my', `${y}px`);
  }

  // Usually one of the few nearest eligible points, occasionally anywhere.
  function pickTarget() {
    let options = points.filter((p) => p !== target && p !== previous && onScreen(p));
    if (options.length === 0) options = points.filter(onScreen);
    if (pos && Math.random() > 0.2) {
      const distance = (p) => Math.hypot(toScreen(p).x - pos.x, toScreen(p).y - pos.y);
      options = options.sort((a, b) => distance(a) - distance(b)).slice(0, 4);
    }
    previous = target;
    return options[Math.floor(Math.random() * options.length)];
  }

  function startLeg(now) {
    target = pickTarget();
    if (!target) return;
    if (!pos) {
      const first = toScreen(target);
      move(first.x, first.y);
    }
    const end = toScreen(target);
    const seconds = Math.hypot(end.x - pos.x, end.y - pos.y) / SPEED;
    leg = { from: pos, start: now, duration: Math.min(Math.max(seconds, 2), 7) * 1000 };
  }

  function wander(now) {
    if (!leg || !onScreen(target) || now > leg.start + leg.duration + DWELL) startLeg(now);
    if (leg) {
      const t = Math.min(Math.max((now - leg.start) / leg.duration, 0), 1);
      const ease = t * t * (3 - 2 * t);
      const end = toScreen(target);
      move(leg.from.x + (end.x - leg.from.x) * ease, leg.from.y + (end.y - leg.from.y) * ease);
    }
    frame = requestAnimationFrame(wander);
  }

  function stop() {
    cancelAnimationFrame(frame);
    frame = 0;
    leg = null;
  }

  function start() {
    stop();
    if (reducedMotion.matches) {
      // No animation: rest on the summit (or wherever the pointer left off).
      if (!pos) {
        const summit = toScreen(points[0]);
        move(summit.x, summit.y);
      }
      return;
    }
    frame = requestAnimationFrame(wander);
  }

  // Touch doesn't count as a pointer: it can't hover, so the walk carries on.
  window.addEventListener('pointermove', (event) => {
    if (event.pointerType === 'touch') return;
    stop();
    move(event.clientX, event.clientY);
  });
  document.documentElement.addEventListener('pointerleave', (event) => {
    if (event.pointerType !== 'touch') start();
  });
  reducedMotion.addEventListener('change', start);

  start();
})();
