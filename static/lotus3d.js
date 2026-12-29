/* Kaam particle lotus (Three.js r128). Original artwork, same API as lotus3d.js.
 * Two looks only: rest and listening. */
(() => {
  const RINGS = [
    { n: 11, r: 0.30, len: 1.55, w: 0.66, rest: 1.20, open: 1.68, y: 0.00, base: "#ff9cc8", tip: "#e0317f" },
    { n: 10, r: 0.27, len: 1.50, w: 0.64, rest: 0.90, open: 1.34, y: 0.04, base: "#ffaad0", tip: "#f04a94" },
    { n: 9,  r: 0.24, len: 1.36, w: 0.56, rest: 0.60, open: 1.00, y: 0.08, base: "#ffc0d8", tip: "#ff6fae" },
    { n: 8,  r: 0.21, len: 1.14, w: 0.46, rest: 0.34, open: 0.66, y: 0.12, base: "#ffd8d0", tip: "#ff8fc7" },
  ];
  const VS = `
    attribute vec4 aPetal;   // s, v, yaw, ring radius
    attribute vec4 aShape;   // length, width, rest, open
    attribute vec3 aExtra;   // height, seed, kind (0 petal, 1 fixed, 2 dust, 3 ripple)
    attribute vec3 aColor;
    uniform float uTime, uOpen, uHover, uVoice, uDpr, uScale;
    varying vec3 vColor; varying float vAlpha;
    void main() {
      float seed = aExtra.y, kind = aExtra.z, size = 0.030, alpha = 0.75;
      vec3 p = position;
      if (kind < 0.5) {
        float s = aPetal.x, v = aPetal.y, len = aShape.x, wid = aShape.y;
        float half_ = wid * 0.5 * pow(sin(3.14159 * min(0.999, 0.06 + 0.94 * pow(v, 0.9))), 0.75);
        float cup = -0.20 * wid * s * s * (1.0 - v * 0.5);
        float belly = 0.16 * len * sin(3.14159 * v * 0.85) - 0.07 * len * pow(v, 4.0);
        vec3 q = vec3(s * half_, v * len, belly + cup);
        float openFeel = min(1.0, uOpen + uHover * 0.24);
        float ph = aPetal.z * 2.3 + aExtra.x * 9.0;
        q.z += sin(uTime * 3.2 + ph - v * 3.0) * (0.012 + openFeel * (0.06 + uVoice * 0.13)) * v * v;
        float a = mix(aShape.z, aShape.w, openFeel) + sin(uTime * 0.9) * 0.025
                + sin(uTime * 2.4 + ph) * openFeel * (0.045 + uVoice * 0.12);
        float ca = cos(a), sa = sin(a);
        q = vec3(q.x, q.y * ca - q.z * sa, q.y * sa + q.z * ca);
        q += vec3(0.0, aExtra.x, aPetal.w);
        float y = aPetal.z + uTime * 0.045, cy = cos(y), sy = sin(y);
        p = vec3(q.x * cy + q.z * sy, q.y, -q.x * sy + q.z * cy);
        float edge = smoothstep(0.82, 1.0, abs(s));
        size = 0.024 + edge * 0.012;
        alpha = (0.26 + edge * 0.50 + smoothstep(0.85, 1.0, v) * 0.3) * (0.07 + 0.93 * smoothstep(0.04, 0.72, v));
      } else if (kind > 2.5) {
        float waveEnergy = max(uOpen, uHover * 0.85);
        float d = fract(seed + uTime * (0.05 + waveEnergy * 0.09 + uVoice * 0.08));
        float rr = 0.5 + d * 2.8;
        p.x *= rr; p.z *= rr;
        size = 0.022 + uHover * 0.008;
        alpha = (1.0 - d) * (0.10 + uOpen * 0.45 + uHover * 0.38 + uVoice * 0.3);
      } else if (kind > 1.5) {
        p.y += sin(uTime * 0.4 + seed * 6.28) * 0.14;
        p.x += sin(uTime * 0.25 + seed * 17.0) * 0.10;
        size = 0.025 + seed * 0.025; alpha = 0.25 + 0.5 * abs(sin(uTime * 0.8 + seed * 20.0));
      }
      p += vec3(sin(uTime * 1.7 + seed * 40.0), cos(uTime * 1.3 + seed * 31.0), 0.0) * 0.006;
      vec4 mv = modelViewMatrix * vec4(p, 1.0);
      gl_Position = projectionMatrix * mv;
      gl_PointSize = size * (0.75 + fract(seed * 13.7) * 0.6) * (1.0 + uVoice * 0.25) * uScale * uDpr / -mv.z;
      vColor = aColor; vAlpha = alpha * (0.85 + uOpen * 0.2 + uVoice * 0.15);
    }`;
  const FS = `
    varying vec3 vColor; varying float vAlpha;
    void main() {
      float d = length(gl_PointCoord - 0.5) * 2.0;
      float a = (1.0 - smoothstep(0.0, 1.0, d)) * vAlpha;
      if (a < 0.01) discard;
      gl_FragColor = vec4(vColor, a);
    }`;

  function buildCloud() {
    const pos = [], petal = [], shape = [], extra = [], color = [];
    const add = (p, pe, sh, ex, c) => { pos.push(...p); petal.push(...pe); shape.push(...sh); extra.push(...ex); color.push(c.r, c.g, c.b); };
    const Z4 = [0, 0, 0, 0], rnd = Math.random, C = (h) => new THREE.Color(h);
    RINGS.forEach((g, r) => {
      for (let i = 0; i < g.n; i++) {
        const yaw = (i / g.n) * Math.PI * 2 + r * 0.33;
        const base = C(g.base), tip = C(g.tip);
        for (let k = 0; k < 620; k++) {
          let s = rnd() * 2 - 1, v = Math.pow(rnd(), 0.85);
          if (k < 190) s = (k % 2 ? 1 : -1) * (0.97 + rnd() * 0.03);           // outline
          else if (k < 330) s = [-0.55, 0, 0.55][k % 3] + (rnd() - 0.5) * 0.04; // veins
          const c = base.clone().lerp(tip, Math.min(1, Math.max(0, (v - 0.22) / 0.65 + Math.abs(s) * 0.15)));
          add([0, 0, 0], [s, v, yaw, g.r], [g.len, g.w, g.rest, g.open], [g.y, rnd(), 0], c);
        }
      }
    });
    for (let i = 0; i < 520; i++) {   // golden heart
      const a = i * 2.399, rr = 0.30 * Math.sqrt(rnd());
      add([Math.cos(a) * rr, 0.25 + rnd() * 0.24, Math.sin(a) * rr], Z4, Z4, [0, rnd(), 1], C(rnd() < 0.5 ? "#ffd873" : "#e8a13a"));
    }
    for (let i = 0; i < 700; i++) {    // stem
      const t = rnd(), a = rnd() * 6.283;
      add([Math.cos(a) * 0.06 + Math.sin(t * 4) * 0.05, -t * 1.15, Math.sin(a) * 0.06], Z4, Z4, [0, rnd(), 1], C("#5fd39a"));
    }
    [[-1.5, 0.35, 1.05, 0.5], [1.65, -0.3, 0.68, 3.6], [1.15, 1.25, 0.48, 2.0]].forEach(([x, z, R, notch]) => {
      for (let i = 0; i < 1500 * R; i++) {   // lily pads: rim and veins
        const edge = i % 2 === 0;
        const a = edge ? notch + 0.2 + rnd() * (6.283 - 0.4) : notch + 0.2 + (i % 15) * 0.42 + (rnd() - 0.5) * 0.02;
        const rr = edge ? R * (0.97 + rnd() * 0.03) : R * rnd();
        add([x + Math.cos(a) * rr, -0.95, z + Math.sin(a) * rr], Z4, Z4, [0, rnd(), 1], C(edge ? "#5fd39a" : "#2f9a68"));
      }
    });
    for (let ring = 0; ring < 5; ring++) for (let i = 0; i < 260; i++) {
      const a = (i / 260) * 6.283;
      add([Math.cos(a), -0.97, Math.sin(a)], Z4, Z4, [0, ring / 5, 3], C("#ff8fc7"));
    }
    for (let i = 0; i < 260; i++) {
      add([(rnd() - 0.5) * 7, rnd() * 3.2 - 0.9, (rnd() - 0.5) * 3], Z4, Z4, [0, rnd(), 2], C(rnd() < 0.75 ? "#ff8fc7" : "#ffd873"));
    }
    const geo = new THREE.BufferGeometry();
    [["position", pos, 3], ["aPetal", petal, 4], ["aShape", shape, 4], ["aExtra", extra, 3], ["aColor", color, 3]]
      .forEach(([n, a, s]) => geo.setAttribute(n, new THREE.Float32BufferAttribute(a, s)));
    return geo;
  }

  function create({ container, canvas, fallbackSvg }) {
    const fallback = () => {
      if (canvas) canvas.classList.add("hidden");
      if (fallbackSvg) fallbackSvg.classList.remove("hidden");
      if (container) container.classList.add("lotus-no-webgl");
      return { isWebGL: false, setState() {}, setLevel() {}, setWords() {}, dispose() {} };
    };
    if (!container || !canvas || typeof THREE === "undefined") return fallback();
    let renderer;
    try { renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: true }); }
    catch (_) { return fallback(); }
    if (fallbackSvg) fallbackSvg.classList.add("hidden");
    canvas.classList.remove("hidden");
    container.classList.add("lotus-webgl-active");
    const dpr = Math.min(window.devicePixelRatio || 1, 1.75);
    renderer.setPixelRatio(dpr);
    renderer.setClearColor(0x000000, 0);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 60);
    camera.position.set(0, 3.5, 7.4);
    camera.lookAt(0, -0.2, 0);
    const mat = new THREE.ShaderMaterial({
      uniforms: { uTime: { value: 0 }, uOpen: { value: 0 }, uHover: { value: 0 }, uVoice: { value: 0 }, uDpr: { value: dpr }, uScale: { value: 600 } },
      vertexShader: VS, fragmentShader: FS, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    });
    const cloud = new THREE.Points(buildCloud(), mat);
    cloud.frustumCulled = false;
    scene.add(cloud);

    const still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let listening = false, open = 0, hover = 0, hoverTarget = 0, movePulse = 0;
    let nx = 0, ny = 0, nxTarget = 0, nyTarget = 0;
    let voice = 0, target = 0, time = 0;
    let last = performance.now(), raf = null, disposed = false;

    const onPointerEnter = (e) => {
      if (e.pointerType === "touch") return;
      hoverTarget = 1;
    };
    const onPointerMove = (e) => {
      if (e.pointerType === "touch") return;
      const rect = container.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      hoverTarget = 1;
      const nextX = Math.max(-1, Math.min(1, ((e.clientX - rect.left) / rect.width) * 2 - 1));
      const nextY = Math.max(-1, Math.min(1, ((e.clientY - rect.top) / rect.height) * 2 - 1));
      const delta = Math.hypot(nextX - nxTarget, nextY - nyTarget);
      nxTarget = nextX;
      nyTarget = nextY;
      movePulse = Math.min(1, movePulse + delta * 1.15);
    };
    const onPointerLeave = () => {
      hoverTarget = 0;
      nxTarget = 0;
      nyTarget = 0;
    };
    container.addEventListener("pointerenter", onPointerEnter);
    container.addEventListener("pointermove", onPointerMove);
    container.addEventListener("pointerleave", onPointerLeave);

    function draw(dt) {
      const k = still ? 1 : 1 - Math.exp(-2.6 * dt);
      const kHover = still ? 1 : 1 - Math.exp(-5.0 * dt);
      open += ((listening ? 1 : 0) - open) * k;
      hover += ((still ? 0 : hoverTarget) - hover) * kHover;
      movePulse *= still ? 0 : Math.exp(-3.2 * dt);
      nx += ((still ? 0 : nxTarget) - nx) * kHover;
      ny += ((still ? 0 : nyTarget) - ny) * kHover;
      voice += ((listening ? target : 0) - voice) * (1 - Math.exp(-10 * dt));

      cloud.rotation.y = nx * 0.42;
      cloud.rotation.x = ny * 0.14;
      mat.uniforms.uTime.value = still ? 0 : time;
      mat.uniforms.uOpen.value = open;
      mat.uniforms.uHover.value = Math.min(1, hover * 0.72 + movePulse * 0.55);
      mat.uniforms.uVoice.value = voice;
      renderer.render(scene, camera);
    }
    function frame(now) {
      if (disposed) return;
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now; time += dt; draw(dt);
      raf = requestAnimationFrame(frame);
    }
    function resize() {
      const rect = container.getBoundingClientRect();
      const w = Math.max(92, Math.round(rect.width)), h = Math.max(92, Math.round(rect.height));
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.fov = w / h < 1.25 ? 34 * Math.min(1.5, 1.25 / (w / h)) : 34;
      camera.updateProjectionMatrix();
      mat.uniforms.uScale.value = h / (2 * Math.tan((camera.fov * Math.PI) / 360));
      if (still) draw(1);
    }
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    if (ro) ro.observe(container);
    resize();
    function start() { if (!raf && !still && !disposed) { last = performance.now(); raf = requestAnimationFrame(frame); } }
    function stop() { if (raf) cancelAnimationFrame(raf); raf = null; }
    const onVis = () => (document.hidden ? stop() : start());
    document.addEventListener("visibilitychange", onVis);
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); stop(); fallback(); });
    start();
    return {
      isWebGL: true,
      setState(n) { listening = n === "listening" || n === "recording"; if (still) draw(1); },
      setLevel(l) { target = Math.max(0, Math.min(1, Number(l) || 0)); },
      setWords() {},
      dispose() {
        disposed = true; stop(); if (ro) ro.disconnect();
        container.removeEventListener("pointerenter", onPointerEnter);
        container.removeEventListener("pointermove", onPointerMove);
        container.removeEventListener("pointerleave", onPointerLeave);
        document.removeEventListener("visibilitychange", onVis);
        renderer.dispose();
      },
    };
  }
  window.KaamLotus3D = { create };
})();
