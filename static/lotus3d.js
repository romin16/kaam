/* Original 3D glowing lotus for Kaam (Three.js r128, vendored locally).
 * Purely presentational — textContent/Canvas only, WebGL fallback, reduced-motion aware.
 */
(() => {
  const DEFAULT_THINKING_WORDS = [
    "Kaam",
    "काम",
    "planning",
    "सोच रहे",
    "task",
    "वेळ",
    "time",
    "reminder",
    "लक्ष्य",
    "focus",
  ];

  function createGlowTexture(stops, size) {
    const c = document.createElement("canvas");
    c.width = size;
    c.height = size;
    const ctx = c.getContext("2d");
    const r = size / 2;
    const grad = ctx.createRadialGradient(r, r, 0, r, r, r);
    for (const [offset, color] of stops) {
      grad.addColorStop(offset, color);
    }
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, size, size);
    const tex = new THREE.CanvasTexture(c);
    tex.needsUpdate = true;
    return tex;
  }

  function createPetalGeometry(length, width, camber, arch, segU, segV) {
    const positions = [];
    const uvs = [];
    const indices = [];

    for (let iv = 0; iv <= segV; iv++) {
      const v = iv / segV;
      // Pointed lotus profile: narrow base, lush belly, tapered pointed tip.
      const envelope = Math.pow(Math.sin(Math.PI * Math.pow(v, 0.88)), 0.72);
      const tipPinch = 1.0 - 0.14 * Math.pow(v, 3.0);
      const halfW = width * 0.5 * envelope * tipPinch;
      // Gentle longitudinal S-arch for organic silhouette from bud to droop.
      const y = v * length;
      const zArch = Math.sin(v * Math.PI) * arch - Math.pow(v, 2.4) * arch * 0.38;

      for (let iu = 0; iu <= segU; iu++) {
        const u = iu / segU;
        const s = u * 2.0 - 1.0; // -1..1
        const x = s * halfW;
        // Concave cupping across width; deeper near belly, softer near tip.
        const cup = (1.0 - Math.pow(v, 2.2) * 0.65) * camber * s * s;
        const z = zArch - cup;
        positions.push(x, y, z);
        uvs.push(u, v);
      }
    }

    const row = segU + 1;
    for (let iv = 0; iv < segV; iv++) {
      for (let iu = 0; iu < segU; iu++) {
        const a = iv * row + iu;
        const b = a + 1;
        const c = a + row;
        const d = c + 1;
        indices.push(a, b, d, a, d, c);
      }
    }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
    geo.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
    geo.setIndex(indices);
    geo.computeVertexNormals();
    return geo;
  }

  function createPetalMaterial(baseHex, tipHex, alphaBase) {
    return new THREE.ShaderMaterial({
      uniforms: {
        uBaseColor: { value: new THREE.Color(baseHex) },
        uTipColor: { value: new THREE.Color(tipHex) },
        uCoreTint: { value: new THREE.Color("#E8A13A") },
        uGlow: { value: 0.78 },
        uOpacity: { value: alphaBase },
        uCoreGlow: { value: 0.35 },
      },
      vertexShader: `
        varying vec2 vUv;
        varying vec3 vNormalV;
        varying vec3 vViewPos;
        void main() {
          vUv = uv;
          vec4 mvPos = modelViewMatrix * vec4(position, 1.0);
          vViewPos = -mvPos.xyz;
          vNormalV = normalize(normalMatrix * normal);
          gl_Position = projectionMatrix * mvPos;
        }
      `,
      fragmentShader: `
        uniform vec3 uBaseColor;
        uniform vec3 uTipColor;
        uniform vec3 uCoreTint;
        uniform float uGlow;
        uniform float uOpacity;
        uniform float uCoreGlow;
        varying vec2 vUv;
        varying vec3 vNormalV;
        varying vec3 vViewPos;
        void main() {
          float v = vUv.y;
          float u = abs(vUv.x * 2.0 - 1.0);

          // Rich lotus gradient: deep rose #B8336A base -> luminous #FF8FC7 body -> bright pink rim.
          vec3 col = mix(uBaseColor, uTipColor, smoothstep(0.08, 0.90, v));
          // Subtle warm marigold bounce light nestled inside the petal base.
          float baseWarm = (1.0 - smoothstep(0.0, 0.48, v)) * (1.0 - u * 0.5) * uCoreGlow;
          col = mix(col, uCoreTint, clamp(baseWarm, 0.0, 0.85));

          // Crisp translucent holographic vein & cross-lattice grid (like reference video).
          float veinX = abs(fract(vUv.x * 6.0) - 0.5);
          float veinY = abs(fract(vUv.y * 8.0) - 0.5);
          float gridLine = (1.0 - smoothstep(0.015, 0.065, veinX)) * 0.65
                         + (1.0 - smoothstep(0.015, 0.06, veinY)) * 0.36;
          float centerRib = 1.0 - smoothstep(0.0, 0.065, u);

          // Luminous pink rim edge + Fresnel translucency glow (no blown-out white center).
          float edge = smoothstep(0.76, 0.99, u) * 0.9 + smoothstep(0.86, 1.0, v) * 0.85;
          vec3 viewDir = normalize(vViewPos);
          float fresnel = pow(1.0 - abs(dot(normalize(vNormalV), viewDir)), 1.9);

          col += vec3(1.0, 0.56, 0.80) * (edge * 0.55 + gridLine * 0.34 + centerRib * 0.16 + fresnel * 0.25);
          col += vec3(1.0, 0.88, 0.95) * (edge * 0.18 + gridLine * 0.09);

          // Balanced translucency so overlapping additive petals stay richly pink, never pure white.
          float alpha = uOpacity * smoothstep(0.0, 0.12, v) * (0.28 + fresnel * 0.34 + edge * 0.58 + gridLine * 0.48);
          alpha *= uGlow;
          gl_FragColor = vec4(col * uGlow, clamp(alpha, 0.0, 0.62));
        }
      `,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
    });
  }

  function createStemMaterial() {
    return new THREE.ShaderMaterial({
      uniforms: {
        uColor: { value: new THREE.Color("#5FD39A") },
        uGlow: { value: 1.0 },
      },
      vertexShader: `
        varying vec2 vUv;
        void main() {
          vUv = uv;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: `
        uniform vec3 uColor;
        uniform float uGlow;
        varying vec2 vUv;
        void main() {
          float fade = smoothstep(0.0, 0.28, vUv.x);
          float rib = (1.0 - smoothstep(0.02, 0.14, abs(fract(vUv.y * 5.0) - 0.5))) * 0.45;
          float ring = (1.0 - smoothstep(0.02, 0.11, abs(fract(vUv.x * 16.0) - 0.5))) * 0.2;
          vec3 col = uColor * (0.85 + rib + ring) + vec3(0.45, 0.98, 0.72) * (rib * 0.5);
          float alpha = fade * (0.48 + rib * 0.4 + ring * 0.25) * uGlow;
          gl_FragColor = vec4(col * uGlow, clamp(alpha, 0.0, 0.85));
        }
      `,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
    });
  }

  function createLeafMaterial() {
    return new THREE.ShaderMaterial({
      uniforms: {
        uColor: { value: new THREE.Color("#5FD39A") },
        uGlow: { value: 1.0 },
      },
      vertexShader: `
        varying vec2 vUv;
        void main() {
          vUv = uv;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: `
        uniform vec3 uColor;
        uniform float uGlow;
        varying vec2 vUv;
        void main() {
          float u = abs(vUv.x * 2.0 - 1.0);
          float v = vUv.y;
          float veinX = (1.0 - smoothstep(0.02, 0.1, abs(fract(vUv.x * 5.0) - 0.5))) * 0.45;
          float veinY = (1.0 - smoothstep(0.02, 0.1, abs(fract(vUv.y * 7.0) - 0.5))) * 0.3;
          float edge = smoothstep(0.7, 0.98, u);
          vec3 col = uColor * (0.82 + veinX + veinY + edge * 0.65);
          float alpha = smoothstep(0.0, 0.15, v) * (0.34 + veinX * 0.45 + veinY * 0.3 + edge * 0.45) * uGlow;
          gl_FragColor = vec4(col * uGlow, clamp(alpha, 0.0, 0.82));
        }
      `,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
    });
  }

  function createWordTexture(word, tintHex) {
    const c = document.createElement("canvas");
    const fontSize = 38;
    const font = `600 ${fontSize}px system-ui, -apple-system, "Segoe UI", sans-serif`;
    const ctx = c.getContext("2d");
    ctx.font = font;
    const measured = Math.ceil(ctx.measureText(word).width);
    c.width = Math.min(512, Math.max(96, measured + 36));
    c.height = 68;
    ctx.font = font;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.shadowColor = tintHex;
    ctx.shadowBlur = 14;
    ctx.fillStyle = "#FFEAF5";
    ctx.fillText(word, c.width / 2, c.height / 2 + 1);
    const tex = new THREE.CanvasTexture(c);
    tex.needsUpdate = true;
    return { tex, aspect: c.width / c.height };
  }

  function parseWords(input) {
    let raw = [];
    if (Array.isArray(input)) {
      raw = input;
    } else if (typeof input === "string" && input.trim()) {
      raw = input.trim().split(/[\s,।.!?;:"'()\[\]{}]+/);
    }
    const clean = raw
      .map((w) => String(w || "").trim().slice(0, 18))
      .filter((w) => w.length >= 2);
    if (!clean.length) return DEFAULT_THINKING_WORDS.slice();
    // Deduplicate while preserving order.
    const seen = new Set();
    const out = [];
    for (const w of clean) {
      const k = w.toLowerCase();
      if (!seen.has(k)) {
        seen.add(k);
        out.push(w);
      }
      if (out.length >= 16) break;
    }
    return out;
  }

  function createFallbackHandle(container, canvas, fallbackSvg) {
    if (canvas) canvas.classList.add("hidden");
    if (fallbackSvg) fallbackSvg.classList.remove("hidden");
    if (container) container.classList.add("lotus-no-webgl");
    return {
      isWebGL: false,
      setState() {},
      setLevel() {},
      setWords() {},
      dispose() {},
    };
  }

  function create({ container, canvas, fallbackSvg }) {
    if (!container || !canvas || typeof THREE === "undefined") {
      return createFallbackHandle(container, canvas, fallbackSvg);
    }

    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
      });
    } catch (_) {
      return createFallbackHandle(container, canvas, fallbackSvg);
    }

    // Hide static SVG now that WebGL initialized cleanly.
    if (fallbackSvg) fallbackSvg.classList.add("hidden");
    canvas.classList.remove("hidden");
    container.classList.add("lotus-webgl-active");

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setClearColor(0x000000, 0);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 40);
    camera.position.set(0, 0.72, 6.4);
    camera.lookAt(0, -0.05, 0);

    const rootGroup = new THREE.Group();
    rootGroup.position.set(0, -0.1, 0);
    scene.add(rootGroup);

    // Ambient luminous pink halo sprite behind the bloom (soft zero-edge falloff).
    const haloTex = createGlowTexture(
      [
        [0.0, "rgba(255, 143, 199, 0.34)"],
        [0.26, "rgba(184, 51, 106, 0.20)"],
        [0.54, "rgba(184, 51, 106, 0.06)"],
        [0.78, "rgba(7, 6, 10, 0.0)"],
        [1.0, "rgba(7, 6, 10, 0.0)"],
      ],
      256
    );
    const haloMat = new THREE.SpriteMaterial({
      map: haloTex,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      opacity: 0.42,
    });
    const haloSprite = new THREE.Sprite(haloMat);
    haloSprite.position.set(0, 0.35, -1.25);
    haloSprite.scale.set(4.5, 4.5, 1);
    rootGroup.add(haloSprite);

    // Slender stem (#5FD39A) + 2 glowing translucent leaves.
    const stemCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(0, -2.35, 0.06),
      new THREE.Vector3(-0.08, -1.5, -0.03),
      new THREE.Vector3(0.05, -0.65, 0.02),
      new THREE.Vector3(0, 0.02, 0),
    ]);
    const stemGeo = new THREE.TubeGeometry(stemCurve, 22, 0.044, 7, false);
    const stemMat = createStemMaterial();
    const stemMesh = new THREE.Mesh(stemGeo, stemMat);
    rootGroup.add(stemMesh);

    const leafGeo = createPetalGeometry(0.95, 0.44, 0.07, 0.14, 5, 7);
    const leafMat = createLeafMaterial();
    const leftLeaf = new THREE.Mesh(leafGeo, leafMat);
    leftLeaf.position.set(-0.03, -1.28, 0.0);
    leftLeaf.rotation.set(0.18, 0.25, 1.05);
    rootGroup.add(leftLeaf);

    const rightLeaf = new THREE.Mesh(leafGeo, leafMat);
    rightLeaf.position.set(0.03, -1.52, -0.02);
    rightLeaf.rotation.set(0.15, -0.25, -1.08);
    rightLeaf.scale.set(0.86, 0.86, 0.86);
    rootGroup.add(rightLeaf);

    // Flower head pivot centered at top of stem.
    const flowerGroup = new THREE.Group();
    flowerGroup.position.set(0, 0.05, 0);
    rootGroup.add(flowerGroup);

    // Marigold glowing core (#E8A13A) + golden receptacle & stamens.
    const coreGlowTex = createGlowTexture(
      [
        [0.0, "rgba(255, 232, 140, 1.0)"],
        [0.32, "rgba(232, 161, 58, 0.96)"],
        [0.62, "rgba(232, 161, 58, 0.30)"],
        [1.0, "rgba(232, 161, 58, 0.0)"],
      ],
      128
    );
    const coreMat = new THREE.SpriteMaterial({
      map: coreGlowTex,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      opacity: 0.95,
    });
    const coreSprite = new THREE.Sprite(coreMat);
    coreSprite.position.set(0, 0.36, 0);
    coreSprite.scale.set(1.25, 1.25, 1);
    flowerGroup.add(coreSprite);

    const podGeo = new THREE.SphereGeometry(0.22, 14, 10);
    podGeo.scale(1.0, 0.65, 1.0);
    const podMat = new THREE.MeshBasicMaterial({
      color: 0xe8a13a,
      transparent: true,
      opacity: 0.88,
    });
    const podMesh = new THREE.Mesh(podGeo, podMat);
    podMesh.position.set(0, 0.24, 0);
    flowerGroup.add(podMesh);

    const stamenCount = 26;
    const stamenPos = new Float32Array(stamenCount * 3);
    const stamenBase = [];
    for (let i = 0; i < stamenCount; i++) {
      const ring = i < 10 ? 0.16 : 0.27;
      const angle = (i / (i < 10 ? 10 : 16)) * Math.PI * 2 + (i < 10 ? 0 : 0.22);
      const h = i < 10 ? 0.42 : 0.34 + (i % 3) * 0.05;
      stamenBase.push({ ring, angle, h });
      stamenPos[i * 3] = Math.cos(angle) * ring;
      stamenPos[i * 3 + 1] = h;
      stamenPos[i * 3 + 2] = Math.sin(angle) * ring;
    }
    const stamenGeo = new THREE.BufferGeometry();
    stamenGeo.setAttribute("position", new THREE.BufferAttribute(stamenPos, 3));
    const stamenPointsMat = new THREE.PointsMaterial({
      color: 0xffd77a,
      size: 0.16,
      map: coreGlowTex,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      opacity: 0.95,
    });
    const stamenPoints = new THREE.Points(stamenGeo, stamenPointsMat);
    flowerGroup.add(stamenPoints);

    // 4 concentric rings of pointed translucent veined lotus petals (36 total).
    // Low balanced per-petal opacity keeps additive overlapping petals richly pink (not blown-out white).
    const ringConfigs = [
      { count: 6, radius: 0.14, length: 1.05, width: 0.56, camber: 0.15, arch: 0.20, offset: 0.0, base: "#B8336A", tip: "#FF8FC7", alpha: 0.28 },
      { count: 8, radius: 0.20, length: 1.24, width: 0.65, camber: 0.16, arch: 0.22, offset: Math.PI / 8, base: "#9E2558", tip: "#FF8FC7", alpha: 0.25 },
      { count: 10, radius: 0.25, length: 1.40, width: 0.72, camber: 0.15, arch: 0.20, offset: 0.12, base: "#8F1E4E", tip: "#FF8FC7", alpha: 0.22 },
      { count: 12, radius: 0.30, length: 1.54, width: 0.76, camber: 0.14, arch: 0.18, offset: Math.PI / 12, base: "#7B1742", tip: "#FF8FC7", alpha: 0.19 },
    ];

    const petals = [];
    const petalMaterials = [];
    const petalGeos = [];
    for (let r = 0; r < ringConfigs.length; r++) {
      const cfg = ringConfigs[r];
      const geo = createPetalGeometry(cfg.length, cfg.width, cfg.camber, cfg.arch, 6, 8);
      const mat = createPetalMaterial(cfg.base, cfg.tip, cfg.alpha);
      petalGeos.push(geo);
      petalMaterials.push(mat);

      for (let i = 0; i < cfg.count; i++) {
        const yaw = (i / cfg.count) * Math.PI * 2 + cfg.offset;
        const holder = new THREE.Group();
        holder.rotation.y = yaw;
        holder.position.set(0, r * -0.025, 0);

        const pivot = new THREE.Group();
        pivot.position.set(0, 0, cfg.radius);
        holder.add(pivot);

        const mesh = new THREE.Mesh(geo, mat);
        pivot.add(mesh);
        flowerGroup.add(holder);

        petals.push({
          ring: r,
          pivot,
          phase: yaw * 1.3 + r * 0.85 + i * 0.47,
          waveSpeed: 2.3 + (i % 4) * 0.35 + r * 0.2,
          baseRadius: cfg.radius,
          currentPitch: 0.38 + r * 0.11,
          currentRoll: 0,
        });
      }
    }

    // Floating stardust / pollen specks.
    const speckCount = 105;
    const speckPos = new Float32Array(speckCount * 3);
    const speckCol = new Float32Array(speckCount * 3);
    const speckMeta = [];
    const palette = [
      new THREE.Color("#FF8FC7"),
      new THREE.Color("#FFE3F2"),
      new THREE.Color("#E8A13A"),
      new THREE.Color("#5FD39A"),
    ];
    for (let i = 0; i < speckCount; i++) {
      const angle = Math.random() * Math.PI * 2;
      const radius = 0.9 + Math.random() * 2.55;
      const y = -1.7 + Math.random() * 3.7;
      speckPos[i * 3] = Math.cos(angle) * radius;
      speckPos[i * 3 + 1] = y;
      speckPos[i * 3 + 2] = Math.sin(angle) * radius * 0.8;
      speckMeta.push({
        angle,
        radius,
        y,
        speed: 0.08 + Math.random() * 0.22,
        drift: 0.06 + Math.random() * 0.18,
        phase: Math.random() * Math.PI * 2,
      });
      const c = palette[i % palette.length];
      speckCol[i * 3] = c.r;
      speckCol[i * 3 + 1] = c.g;
      speckCol[i * 3 + 2] = c.b;
    }
    const speckGeo = new THREE.BufferGeometry();
    speckGeo.setAttribute("position", new THREE.BufferAttribute(speckPos, 3));
    speckGeo.setAttribute("color", new THREE.BufferAttribute(speckCol, 3));
    const speckTex = createGlowTexture(
      [
        [0.0, "rgba(255,255,255,1.0)"],
        [0.35, "rgba(255,255,255,0.55)"],
        [1.0, "rgba(255,255,255,0.0)"],
      ],
      64
    );
    const speckMat = new THREE.PointsMaterial({
      size: 0.11,
      map: speckTex,
      vertexColors: true,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      opacity: 0.72,
    });
    const specks = new THREE.Points(speckGeo, speckMat);
    rootGroup.add(specks);

    // Swirling transcript words (visible during `thinking` state).
    const wordsGroup = new THREE.Group();
    rootGroup.add(wordsGroup);
    let wordSprites = [];
    let currentWordsKey = "";

    function rebuildWordSprites(wordsInput) {
      const list = parseWords(wordsInput);
      const nextKey = list.join("|");
      if (nextKey === currentWordsKey && wordSprites.length) return;
      currentWordsKey = nextKey;

      for (const item of wordSprites) {
        wordsGroup.remove(item.sprite);
        item.mat.dispose();
        item.tex.dispose();
      }
      wordSprites = [];

      const count = Math.min(18, Math.max(list.length, 10));
      const tints = ["#FF8FC7", "#B8336A", "#E8A13A", "#FFFFFF"];
      for (let i = 0; i < count; i++) {
        const word = list[i % list.length];
        const tint = tints[i % tints.length];
        const { tex, aspect } = createWordTexture(word, tint);
        const mat = new THREE.SpriteMaterial({
          map: tex,
          transparent: true,
          depthWrite: false,
          blending: THREE.AdditiveBlending,
          opacity: 0,
        });
        const sprite = new THREE.Sprite(mat);
        const h = 0.28 + (i % 3) * 0.05;
        sprite.scale.set(h * aspect, h, 1);
        wordsGroup.add(sprite);
        wordSprites.push({
          sprite,
          mat,
          tex,
          angle: (i / count) * Math.PI * 2,
          radius: 1.55 + (i % 4) * 0.34,
          yBase: -0.65 + ((i * 0.53) % 2.1),
          speed: 0.42 + (i % 3) * 0.14,
          bobPhase: i * 1.17,
        });
      }
    }

    rebuildWordSprites(DEFAULT_THINKING_WORDS);

    // State targets.
    const STATE_POSES = {
      idle: {
        pitches: [0.24, 0.36, 0.50, 0.64],
        flowerY: 0.06,
        haloScale: 4.3,
        haloOpacity: 0.40,
        coreScale: 1.15,
        glow: 0.78,
        wordsAlpha: 0.0,
        camZ: 6.9,
        camY: 0.92,
      },
      listening: {
        pitches: [0.50, 0.80, 1.08, 1.32],
        flowerY: 0.12,
        haloScale: 4.85,
        haloOpacity: 0.56,
        coreScale: 1.55,
        glow: 0.94,
        wordsAlpha: 0.0,
        camZ: 6.75,
        camY: 1.25,
      },
      thinking: {
        // Petals fold back and hang gracefully downward around the stem (reference droop dome).
        pitches: [2.26, 2.50, 2.72, 2.92],
        flowerY: 0.88,
        haloScale: 4.55,
        haloOpacity: 0.44,
        coreScale: 0.72,
        glow: 0.86,
        wordsAlpha: 1.0,
        camZ: 7.05,
        camY: 0.18,
      },
      speaking: {
        pitches: [0.46, 0.74, 1.02, 1.24],
        flowerY: 0.10,
        haloScale: 4.75,
        haloOpacity: 0.52,
        coreScale: 1.48,
        glow: 0.92,
        wordsAlpha: 0.0,
        camZ: 6.8,
        camY: 1.22,
      },
    };

    let state = "idle";
    let targetLevel = 0;
    let smoothLevel = 0;
    let wordsAlpha = 0;
    let haloScale = STATE_POSES.idle.haloScale;
    let coreScale = STATE_POSES.idle.coreScale;
    let flowerY = STATE_POSES.idle.flowerY;
    let glowCur = STATE_POSES.idle.glow;
    let camZ = STATE_POSES.idle.camZ;
    let camY = STATE_POSES.idle.camY;

    let rafId = null;
    let disposed = false;
    let lastTime = performance.now();
    let elapsed = 0;
    const reducedMotionQuery = window.matchMedia
      ? window.matchMedia("(prefers-reduced-motion: reduce)")
      : null;
    let reducedMotion = Boolean(reducedMotionQuery && reducedMotionQuery.matches);

    function resize() {
      const rect = container.getBoundingClientRect();
      const w = Math.max(120, Math.round(rect.width));
      const h = Math.max(120, Math.round(rect.height));
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      if (reducedMotion) renderStaticPose();
    }

    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    if (ro) ro.observe(container);
    resize();

    function applyFrame(dt, animate) {
      const pose = STATE_POSES[state] || STATE_POSES.idle;
      const k = animate ? 1.0 - Math.exp(-5.0 * dt) : 1.0;
      const kLevel = animate ? 1.0 - Math.exp(-13.0 * dt) : 1.0;

      smoothLevel += (targetLevel - smoothLevel) * kLevel;
      const lv = animate ? smoothLevel : 0;

      flowerY += (pose.flowerY - flowerY) * k;
      haloScale += (pose.haloScale + lv * 1.15 - haloScale) * k;
      coreScale += (pose.coreScale + lv * 0.72 - coreScale) * k;
      glowCur += (pose.glow + lv * 0.34 - glowCur) * k;
      wordsAlpha += (pose.wordsAlpha - wordsAlpha) * (animate ? 1.0 - Math.exp(-3.8 * dt) : 1.0);
      camZ += (pose.camZ - camZ) * k;
      camY += (pose.camY - camY) * k;

      camera.position.z = camZ;
      camera.position.y = camY;
      camera.lookAt(0, -0.05, 0);

      flowerGroup.position.y = flowerY + (animate ? Math.sin(elapsed * 1.1) * 0.04 : 0);
      rootGroup.rotation.z = animate ? Math.sin(elapsed * 0.55) * 0.025 : 0;
      if (animate) {
        const spinRate = state === "thinking" ? 0.24 : state === "listening" ? 0.16 : state === "speaking" ? 0.18 : 0.09;
        flowerGroup.rotation.y += spinRate * dt;
      }

      haloSprite.scale.set(haloScale, haloScale, 1);
      haloMat.opacity = Math.min(1.0, pose.haloOpacity + lv * 0.22);
      coreSprite.scale.set(coreScale, coreScale, 1);
      coreMat.opacity = state === "thinking" ? 0.28 : Math.min(1.0, 0.86 + lv * 0.35);

      const coreGlowStrength = state === "thinking" ? 0.08 : 0.36 + lv * 0.42;
      podMat.opacity = state === "thinking" ? 0.22 : 0.9;
      for (const m of petalMaterials) {
        m.uniforms.uGlow.value = glowCur;
        m.uniforms.uCoreGlow.value = coreGlowStrength;
      }
      stemMat.uniforms.uGlow.value = state === "thinking" ? 1.08 : 0.92 + lv * 0.18;
      leafMat.uniforms.uGlow.value = state === "thinking" ? 1.05 : 0.88 + lv * 0.16;

      // Update each petal's pitch & individual wave phase.
      for (const p of petals) {
        let targetPitch = pose.pitches[p.ring];
        let targetRoll = 0;

        if (animate) {
          if (state === "idle") {
            targetPitch += Math.sin(elapsed * 1.15 + p.ring * 0.35) * 0.035;
            targetRoll = Math.sin(elapsed * 0.9 + p.phase) * 0.015;
          } else if (state === "listening") {
            const ringGain = 0.16 + p.ring * 0.08;
            targetPitch += lv * ringGain;
            targetPitch += Math.sin(elapsed * (p.waveSpeed + lv * 4.2) + p.phase) * (0.05 + lv * 0.19);
            targetRoll = Math.cos(elapsed * 2.1 + p.phase) * (0.025 + lv * 0.09);
          } else if (state === "thinking") {
            targetPitch += Math.sin(elapsed * 1.5 + p.phase) * 0.045;
            targetRoll = Math.sin(elapsed * 1.1 + p.phase) * 0.02;
          } else if (state === "speaking") {
            const pulse = lv * (0.24 + p.ring * 0.09);
            targetPitch += pulse + Math.sin(elapsed * 3.1 + p.phase) * (0.03 + lv * 0.11);
            targetRoll = Math.sin(elapsed * 2.4 + p.phase) * (0.02 + lv * 0.05);
          }
        }

        p.currentPitch += (targetPitch - p.currentPitch) * k;
        p.currentRoll += (targetRoll - p.currentRoll) * k;
        p.pivot.rotation.x = p.currentPitch;
        p.pivot.rotation.z = p.currentRoll;
      }

      // Update floating stamens slightly with energy.
      const stArr = stamenGeo.attributes.position.array;
      for (let i = 0; i < stamenBase.length; i++) {
        const sb = stamenBase[i];
        const spread = state === "thinking" ? 0.65 : 1.0 + lv * 0.42;
        const bob = animate ? Math.sin(elapsed * 2.5 + i * 0.7) * (0.015 + lv * 0.04) : 0;
        stArr[i * 3] = Math.cos(sb.angle) * sb.ring * spread;
        stArr[i * 3 + 1] = sb.h + bob + (state === "thinking" ? -0.15 : 0);
        stArr[i * 3 + 2] = Math.sin(sb.angle) * sb.ring * spread;
      }
      stamenGeo.attributes.position.needsUpdate = true;

      // Update drifting specks.
      if (animate) {
        const spArr = speckGeo.attributes.position.array;
        const orbitBoost = state === "thinking" ? 1.8 : 1.0 + lv * 1.4;
        for (let i = 0; i < speckMeta.length; i++) {
          const m = speckMeta[i];
          m.angle += m.speed * orbitBoost * dt;
          m.y += m.drift * 0.45 * dt;
          if (m.y > 2.2) m.y = -1.9;
          const rNow = m.radius + Math.sin(elapsed * 0.9 + m.phase) * 0.1 + lv * 0.25;
          spArr[i * 3] = Math.cos(m.angle) * rNow;
          spArr[i * 3 + 1] = m.y;
          spArr[i * 3 + 2] = Math.sin(m.angle) * rNow * 0.8;
        }
        speckGeo.attributes.position.needsUpdate = true;
      }

      // Update swirling transcript words in thinking state.
      const showWords = animate && wordsAlpha > 0.01;
      wordsGroup.visible = showWords;
      if (showWords) {
        for (let i = 0; i < wordSprites.length; i++) {
          const w = wordSprites[i];
          w.angle += w.speed * dt;
          const x = Math.cos(w.angle) * w.radius;
          const z = Math.sin(w.angle) * w.radius * 0.85;
          const y = w.yBase + Math.sin(elapsed * 0.95 + w.bobPhase) * 0.18;
          w.sprite.position.set(x, y, z);
          // Softly dim words behind the flower for convincing 3D depth.
          const depthFade = 0.42 + 0.58 * ((z / (w.radius * 0.85) + 1.0) * 0.5);
          w.mat.opacity = Math.min(0.92, wordsAlpha * depthFade * 0.95);
        }
      }

      renderer.render(scene, camera);
    }

    function renderStaticPose() {
      applyFrame(1, false);
    }

    function loop(now) {
      if (disposed || reducedMotion || document.hidden) {
        rafId = null;
        return;
      }
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      elapsed += dt;
      applyFrame(dt, true);
      rafId = requestAnimationFrame(loop);
    }

    function startLoop() {
      if (disposed || reducedMotion || document.hidden || rafId !== null) return;
      lastTime = performance.now();
      rafId = requestAnimationFrame(loop);
    }

    function stopLoop() {
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
    }

    function onVisibility() {
      if (document.hidden) stopLoop();
      else if (reducedMotion) renderStaticPose();
      else startLoop();
    }

    function onReducedMotionChange(ev) {
      reducedMotion = Boolean(ev.matches);
      if (reducedMotion) {
        stopLoop();
        renderStaticPose();
      } else {
        startLoop();
      }
    }

    function onContextLost(ev) {
      ev.preventDefault();
      stopLoop();
      if (canvas) canvas.classList.add("hidden");
      if (fallbackSvg) fallbackSvg.classList.remove("hidden");
      container.classList.remove("lotus-webgl-active");
      container.classList.add("lotus-no-webgl");
    }

    document.addEventListener("visibilitychange", onVisibility);
    canvas.addEventListener("webglcontextlost", onContextLost, false);
    if (reducedMotionQuery && typeof reducedMotionQuery.addEventListener === "function") {
      reducedMotionQuery.addEventListener("change", onReducedMotionChange);
    }

    if (reducedMotion) renderStaticPose();
    else startLoop();

    return {
      isWebGL: true,
      setState(next) {
        const clean = STATE_POSES[next] ? next : "idle";
        state = clean;
        if (clean !== "listening" && clean !== "speaking") targetLevel = 0;
        if (reducedMotion) renderStaticPose();
      },
      setLevel(val) {
        targetLevel = Math.max(0, Math.min(1, Number(val) || 0));
      },
      setWords(textOrArray) {
        rebuildWordSprites(textOrArray);
      },
      dispose() {
        disposed = true;
        stopLoop();
        if (ro) ro.disconnect();
        document.removeEventListener("visibilitychange", onVisibility);
        canvas.removeEventListener("webglcontextlost", onContextLost);
        if (reducedMotionQuery && typeof reducedMotionQuery.removeEventListener === "function") {
          reducedMotionQuery.removeEventListener("change", onReducedMotionChange);
        }
        for (const item of wordSprites) {
          item.mat.dispose();
          item.tex.dispose();
        }
        for (const g of petalGeos) g.dispose();
        for (const m of petalMaterials) m.dispose();
        podGeo.dispose();
        podMat.dispose();
        stemGeo.dispose();
        stemMat.dispose();
        leafGeo.dispose();
        leafMat.dispose();
        stamenGeo.dispose();
        stamenPointsMat.dispose();
        speckGeo.dispose();
        speckMat.dispose();
        haloTex.dispose();
        haloMat.dispose();
        coreGlowTex.dispose();
        coreMat.dispose();
        speckTex.dispose();
        renderer.dispose();
      },
    };
  }

  window.KaamLotus3D = { create };
})();
