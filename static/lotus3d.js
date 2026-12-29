/* Kaam lotus on water (Three.js r128, vendored). Original artwork, purely presentational.
 * Two looks only: rest, and listening (tap to start, tap again to stop). */
(() => {
  const RINGS = [
    // count, radius, length, width, restPitch, openPitch, y, base, tip
    { n: 11, r: 0.30, len: 1.55, w: 0.66, rest: 1.22, open: 1.70, y: 0.00, base: "#f7c9dc", tip: "#c22a72" },
    { n: 10, r: 0.27, len: 1.50, w: 0.64, rest: 0.92, open: 1.38, y: 0.04, base: "#ffe3ec", tip: "#d83a82" },
    { n: 9,  r: 0.24, len: 1.36, w: 0.56, rest: 0.62, open: 1.04, y: 0.08, base: "#fff0ea", tip: "#e85595" },
    { n: 8,  r: 0.21, len: 1.14, w: 0.46, rest: 0.36, open: 0.70, y: 0.12, base: "#fff5e4", tip: "#f477ad" },
  ];

  function petalGeometry(len, wid) {
    const su = 14, sv = 22, pos = [], uv = [], idx = [];
    for (let j = 0; j <= sv; j++) {
      const v = j / sv;
      const half = wid * 0.5 * Math.pow(Math.sin(Math.PI * Math.min(0.999, 0.06 + 0.94 * Math.pow(v, 0.9))), 0.75);
      for (let i = 0; i <= su; i++) {
        const s = (i / su) * 2 - 1;
        const cup = -0.20 * wid * s * s * (1 - v * 0.5);
        const belly = 0.16 * len * Math.sin(Math.PI * v * 0.85) - 0.07 * len * Math.pow(v, 4);
        pos.push(s * half, v * len, belly + cup);
        uv.push(i / su, v);
      }
    }
    for (let j = 0; j < sv; j++) for (let i = 0; i < su; i++) {
      const a = j * (su + 1) + i, b = a + 1, c = a + su + 1, d = c + 1;
      idx.push(a, b, c, b, d, c);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
    g.setIndex(idx);
    g.computeVertexNormals();
    return g;
  }

  const PETAL_VS = `
    uniform float uTime, uPhase, uWave;
    varying vec2 vUv; varying vec3 vN; varying vec3 vView;
    void main() {
      vUv = uv;
      vec3 p = position;
      float t = uv.y * uv.y;
      p.z += sin(uTime * 3.2 + uPhase - uv.y * 3.0) * uWave * t;
      p.x += sin(uTime * 2.1 + uPhase * 1.7) * uWave * 0.5 * t;
      vec4 mv = modelViewMatrix * vec4(p, 1.0);
      vN = normalize(normalMatrix * normal);
      vView = -mv.xyz;
      gl_Position = projectionMatrix * mv;
    }`;
  const PETAL_FS = `
    uniform vec3 uBase, uTip; uniform float uFade, uGlow;
    varying vec2 vUv; varying vec3 vN; varying vec3 vView;
    void main() {
      vec3 n = normalize(vN) * (gl_FrontFacing ? 1.0 : -1.0);
      vec3 v = normalize(vView);
      float s = vUv.x * 2.0 - 1.0;
      vec3 col = mix(uBase, uTip, smoothstep(0.30, 1.0, vUv.y + 0.14 * abs(s)));
      float veins = pow(0.5 + 0.5 * cos(s * (26.0 - vUv.y * 6.0)), 6.0);
      col = mix(col, uTip * 0.82, veins * 0.22 * smoothstep(0.1, 0.75, vUv.y));
      col = mix(col, vec3(1.0, 0.78, 0.36), (1.0 - smoothstep(0.0, 0.26, vUv.y)) * 0.7);
      vec3 key = normalize(vec3(-0.4, 0.75, 0.55));
      float diff = dot(n, key) * 0.5 + 0.5;
      float back = pow(max(dot(-n, key), 0.0), 1.5);
      float rim = pow(1.0 - abs(dot(n, v)), 2.4);
      float spec = pow(max(dot(reflect(-key, n), v), 0.0), 26.0);
      col *= 0.34 + 0.76 * diff;
      col *= mix(0.62, 1.0, smoothstep(0.0, 0.5, vUv.y));
      col += uTip * back * 0.30 + vec3(1.0, 0.72, 0.87) * rim * 0.42 + vec3(1.0) * spec * 0.22;
      col *= uGlow;
      gl_FragColor = vec4(col, uFade);
    }`;

  function glowTexture(rgb) {
    const c = document.createElement("canvas");
    c.width = c.height = 128;
    const x = c.getContext("2d");
    const g = x.createRadialGradient(64, 64, 0, 64, 64, 64);
    g.addColorStop(0, `rgba(${rgb},1)`);
    g.addColorStop(0.4, `rgba(${rgb},0.3)`);
    g.addColorStop(1, `rgba(${rgb},0)`);
    x.fillStyle = g;
    x.fillRect(0, 0, 128, 128);
    return new THREE.CanvasTexture(c);
  }

  function buildFlower(geos, fade) {
    const group = new THREE.Group();
    const petals = [];
    const transparent = fade < 1;
    RINGS.forEach((ring, r) => {
      for (let i = 0; i < ring.n; i++) {
        const holder = new THREE.Group();
        holder.rotation.y = (i / ring.n) * Math.PI * 2 + r * 0.33;
        const pivot = new THREE.Group();
        pivot.position.set(0, ring.y, ring.r);
        const mat = new THREE.ShaderMaterial({
          uniforms: {
            uTime: { value: 0 }, uPhase: { value: i * 1.9 + r * 1.3 }, uWave: { value: 0.015 },
            uBase: { value: new THREE.Color(ring.base) }, uTip: { value: new THREE.Color(ring.tip) },
            uFade: { value: fade }, uGlow: { value: 1 },
          },
          vertexShader: PETAL_VS, fragmentShader: PETAL_FS,
          side: THREE.DoubleSide, transparent, depthWrite: !transparent,
        });
        pivot.add(new THREE.Mesh(geos[r], mat));
        holder.add(pivot);
        group.add(holder);
        petals.push({ pivot, mat, ring, phase: i * 1.9 + r * 1.3, jitter: ((i * 37 + r * 11) % 7 - 3) * 0.022 });
      }
    });

    // Seed pod and golden stamens.
    const podMat = new THREE.MeshBasicMaterial({ color: 0xe8b23a, transparent, opacity: fade });
    const pod = new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.14, 0.30, 28), podMat);
    pod.position.y = 0.27;
    group.add(pod);
    const seedMat = new THREE.MeshBasicMaterial({ color: 0x8a6a14, transparent, opacity: fade });
    const seedGeo = new THREE.SphereGeometry(0.028, 8, 6);
    for (let i = 0; i < 14; i++) {
      const a = i * 2.399, rr = 0.052 * Math.sqrt(i + 0.3);
      const seed = new THREE.Mesh(seedGeo, seedMat);
      seed.position.set(Math.cos(a) * rr, 0.425, Math.sin(a) * rr);
      group.add(seed);
    }
    const filMat = new THREE.LineBasicMaterial({ color: 0xffd873, transparent: true, opacity: 0.85 * fade });
    const tipMat = new THREE.MeshBasicMaterial({ color: 0xffe9a0, transparent, opacity: fade });
    const tipGeo = new THREE.SphereGeometry(0.024, 8, 6);
    for (let i = 0; i < 54; i++) {
      const a = (i / 54) * Math.PI * 2, out = 0.36 + (i % 3) * 0.04, h = 0.46 + (i % 4) * 0.035;
      const end = new THREE.Vector3(Math.cos(a) * out, h, Math.sin(a) * out);
      const curve = new THREE.QuadraticBezierCurve3(
        new THREE.Vector3(Math.cos(a) * 0.17, 0.14, Math.sin(a) * 0.17),
        new THREE.Vector3(Math.cos(a) * (out + 0.05), 0.24, Math.sin(a) * (out + 0.05)), end);
      group.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(8)), filMat));
      const tip = new THREE.Mesh(tipGeo, tipMat);
      tip.position.copy(end);
      group.add(tip);
    }
    return { group, petals };
  }

  function lilyPad(radius, notch) {
    const geo = new THREE.CircleGeometry(radius, 56, notch, Math.PI * 2 - 0.42);
    const mat = new THREE.ShaderMaterial({
      uniforms: { uR: { value: radius } },
      vertexShader: `uniform float uR; varying vec2 vP;
        void main() { vP = position.xy / uR; vec3 p = position;
          p.z += pow(length(vP), 6.0) * 0.07 + sin(atan(vP.y, vP.x) * 7.0) * 0.02 * length(vP);
          gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0); }`,
      fragmentShader: `varying vec2 vP;
        void main() { float d = length(vP), a = atan(vP.y, vP.x);
          vec3 col = mix(vec3(0.13,0.40,0.27), vec3(0.025,0.13,0.10), d);
          float vein = pow(0.5 + 0.5 * cos(a * 17.0), 24.0) * smoothstep(0.05, 0.3, d);
          col += vec3(0.10,0.26,0.17) * vein * (1.0 - d * 0.6);
          col += vec3(0.18,0.42,0.30) * smoothstep(0.93, 1.0, d);
          gl_FragColor = vec4(col, 0.96); }`,
      side: THREE.DoubleSide, transparent: true,
    });
    const m = new THREE.Mesh(geo, mat);
    m.rotation.x = -Math.PI / 2;
    return m;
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
    try {
      renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    } catch (_) {
      return fallback();
    }
    if (fallbackSvg) fallbackSvg.classList.add("hidden");
    canvas.classList.remove("hidden");
    container.classList.add("lotus-webgl-active");
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setClearColor(0x000000, 0);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 60);
    camera.position.set(0, 3.5, 7.6);
    camera.lookAt(0, -0.45, 0);

    const geos = RINGS.map((r) => petalGeometry(r.len, r.w));
    const WATER_Y = -0.78;
    const bloom = buildFlower(geos, 1);
    scene.add(bloom.group);
    const mirror = buildFlower(geos, 0.11);
    mirror.group.scale.y = -1;
    scene.add(mirror.group);

    const stem = new THREE.Mesh(
      new THREE.CylinderGeometry(0.075, 0.095, 0.9, 16),
      new THREE.MeshBasicMaterial({ color: 0x2f8a58 }));
    stem.position.y = WATER_Y + 0.42;
    scene.add(stem);

    const pads = [lilyPad(1.15, 0.5), lilyPad(0.72, 3.6), lilyPad(0.5, 2.0)];
    pads[0].position.set(-1.55, WATER_Y + 0.02, 0.35);
    pads[1].position.set(1.75, WATER_Y + 0.02, -0.35);
    pads[2].position.set(1.15, WATER_Y + 0.02, 1.35);
    pads.forEach((p) => scene.add(p));

    // Water: soft pink reflection plus ripples that grow with the voice.
    const water = new THREE.Mesh(
      new THREE.PlaneGeometry(12, 12),
      new THREE.ShaderMaterial({
        uniforms: { uTime: { value: 0 }, uVoice: { value: 0 } },
        vertexShader: `varying vec2 vP; void main() { vP = position.xy;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
        fragmentShader: `uniform float uTime, uVoice; varying vec2 vP;
          void main() { float d = length(vP);
            float wave = sin(d * 9.0 - uTime * (1.4 + uVoice * 2.6));
            float ring = pow(max(wave, 0.0), 14.0) * (0.10 + uVoice * 0.55);
            float fall = 1.0 - smoothstep(0.8, 3.6, d);
            vec3 col = vec3(0.72,0.20,0.42) * exp(-d * d * 0.45) * (0.34 + uVoice * 0.3)
                     + vec3(1.0,0.56,0.78) * ring;
            gl_FragColor = vec4(col, clamp((0.22 * exp(-d * 0.7) + ring) * fall, 0.0, 0.8)); }`,
        transparent: true, depthWrite: false,
      }));
    water.rotation.x = -Math.PI / 2;
    water.position.y = WATER_Y;
    water.renderOrder = 1;
    scene.add(water);

    const halo = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glowTexture("255,120,185"), transparent: true, depthWrite: false,
      depthTest: false, blending: THREE.AdditiveBlending, opacity: 0.16,
    }));
    halo.position.set(0, 0.45, -1);
    halo.renderOrder = -1;
    scene.add(halo);

    // Water droplets resting on the pads.
    const dropMat = new THREE.ShaderMaterial({
      vertexShader: `varying vec3 vN; varying vec3 vV; void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0); vN = normalize(normalMatrix * normal);
        vV = -mv.xyz; gl_Position = projectionMatrix * mv; }`,
      fragmentShader: `varying vec3 vN; varying vec3 vV; void main() {
        vec3 n = normalize(vN), v = normalize(vV), l = normalize(vec3(-0.4,0.75,0.55));
        float rim = pow(1.0 - abs(dot(n, v)), 1.6);
        float spec = pow(max(dot(reflect(-l, n), v), 0.0), 40.0);
        gl_FragColor = vec4(vec3(0.75,0.92,1.0) * (0.35 + rim) + spec, 0.18 + rim * 0.6 + spec); }`,
      transparent: true,
    });
    const dropGeo = new THREE.SphereGeometry(1, 16, 12);
    [[-1.95, 0.55, 0.085], [-1.6, 0.85, 0.045], [-2.2, 0.15, 0.035], [1.9, -0.25, 0.06], [1.2, 1.4, 0.04]]
      .forEach(([x, z, s]) => {
        const d = new THREE.Mesh(dropGeo, dropMat);
        d.position.set(x, WATER_Y + 0.02 + s * 0.6, z);
        d.scale.set(s, s * 0.7, s);
        d.renderOrder = 2;
        scene.add(d);
      });

    const motes = new THREE.BufferGeometry();
    const mp = [];
    for (let i = 0; i < 70; i++) mp.push((Math.random() - 0.5) * 7, Math.random() * 3 - 0.5, (Math.random() - 0.5) * 3 - 0.5);
    motes.setAttribute("position", new THREE.Float32BufferAttribute(mp, 3));
    const dust = new THREE.Points(motes, new THREE.PointsMaterial({
      size: 0.055, map: glowTexture("255,190,222"), transparent: true,
      depthWrite: false, blending: THREE.AdditiveBlending, opacity: 0.8,
    }));
    scene.add(dust);

    const still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let listening = false, open = 0, voice = 0, target = 0, time = 0;
    let last = performance.now(), raf = null, disposed = false;

    function pose(dt) {
      open += ((listening ? 1 : 0) - open) * (still ? 1 : 1 - Math.exp(-2.6 * dt));
      voice += ((listening ? target : 0) - voice) * (1 - Math.exp(-10 * dt));
      const breathe = still ? 0 : Math.sin(time * 0.9) * 0.025;
      [bloom, mirror].forEach((f, k) => {
        f.petals.forEach((p) => {
          const { rest, open: wide } = p.ring;
          const sway = still ? 0 : Math.sin(time * 2.4 + p.phase) * open * (0.045 + voice * 0.12);
          p.pivot.rotation.x = rest + (wide - rest) * open + p.jitter + breathe + sway;
          p.pivot.rotation.z = still ? 0 : Math.sin(time * 1.6 + p.phase) * 0.012 * (1 + open * 3);
          p.mat.uniforms.uTime.value = time;
          p.mat.uniforms.uWave.value = still ? 0 : 0.012 + open * (0.06 + voice * 0.12);
          p.mat.uniforms.uGlow.value = 0.95 + voice * 0.07;
        });
        const lift = still ? 0 : Math.sin(time * 0.9) * 0.025 + open * 0.08;
        f.group.position.y = k === 0 ? lift : 2 * WATER_Y - lift;
        f.group.rotation.y = time * 0.045;
      });
      water.material.uniforms.uTime.value = time;
      water.material.uniforms.uVoice.value = open * (0.45 + voice * 0.55);
      halo.material.opacity = 0.13 + open * 0.13 + voice * 0.18;
      halo.scale.setScalar(5.2 + open * 0.8 + voice * 1.2);
      dust.rotation.y = Math.sin(time * 0.08) * 0.3;
      dust.position.y = Math.sin(time * 0.35) * 0.08;
      renderer.render(scene, camera);
    }

    function frame(now) {
      if (disposed) return;
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      time += dt;
      pose(dt);
      raf = requestAnimationFrame(frame);
    }

    function resize() {
      const rect = container.getBoundingClientRect();
      const w = Math.max(92, Math.round(rect.width)), h = Math.max(92, Math.round(rect.height));
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.fov = w / h < 1.25 ? 34 * Math.min(1.5, 1.25 / (w / h)) : 34;
      camera.updateProjectionMatrix();
      if (still) pose(1);
    }
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    if (ro) ro.observe(container);
    resize();

    function start() { if (!raf && !still && !disposed) { last = performance.now(); raf = requestAnimationFrame(frame); } }
    function stop() { if (raf) cancelAnimationFrame(raf); raf = null; }
    const onVisibility = () => (document.hidden ? stop() : start());
    document.addEventListener("visibilitychange", onVisibility);
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); stop(); fallback(); });
    start();

    return {
      isWebGL: true,
      setState(next) { listening = next === "listening" || next === "recording"; if (still) pose(1); },
      setLevel(level) { target = Math.max(0, Math.min(1, Number(level) || 0)); },
      setWords() {},
      dispose() { disposed = true; stop(); if (ro) ro.disconnect(); document.removeEventListener("visibilitychange", onVisibility); renderer.dispose(); },
    };
  }

  window.KaamLotus3D = { create };
})();
