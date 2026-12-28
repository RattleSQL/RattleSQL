// The database planet behind the home page. One fragment shader traces three disks,
// a ring and a moon, then prints them with the same stipple as saturn.webp.
// Each [data-scene] element names a pose. Scrolling blends between neighbours.
(() => {
  const root = document.documentElement;
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const canvas = document.createElement('canvas');
  const gl = !calm && canvas.getContext('webgl', {alpha: false, antialias: false, powerPreference: 'low-power'});

  function still() {
    root.classList.remove('live');
    canvas.remove();
    const slot = document.querySelector('.hero .art');
    if (!slot || slot.querySelector('img')) return;
    const image = new Image(1080, 1080);
    image.src = 'saturn.webp';
    image.alt = 'A stack of database disks forms Saturn, with Titan in orbit.';
    image.className = 'planet';
    slot.append(image);
  }
  if (!gl) return still();

  const vertex = 'attribute vec2 p; void main() { gl_Position = vec4(p, 0., 1.); }';
  const fragment = `
    precision highp float;
    uniform vec2 size, centre;
    uniform float px, unit, time, drift, gap, pitch, lean, orbit, data, scan, mint, hurt, light;

    const vec3 INK = vec3(0., .0235, .129), CREAM = vec3(1., .925, .737), BLUE = vec3(.035, .19, .62);
    const vec3 ORANGE = vec3(1., .42, .12), MINT = vec3(.5, .9, .78);
    const float H = .27;

    float hash(vec2 p) {
      vec3 q = fract(vec3(p.xyx) * .1031);
      q += dot(q, q.yzx + 33.33);
      return fract((q.x + q.y) * q.z);
    }

    vec3 sky(vec2 at) {
      vec3 c = INK;
      for (int k = 0; k < 2; k++) {
        float far = float(k);
        float cell = mix(190., 95., far);
        vec2 p = (at + vec2(0., drift * mix(.16, .06, far))) / cell;
        vec2 id = floor(p), f = fract(p) - .5;
        float seed = hash(id + 17. * far);
        if (seed < .42) continue;
        vec2 q = (f - (vec2(hash(id + 3.1), hash(id + 7.7)) - .5) * .7) * cell;
        float r = mix(1.5, .8, far) * (.6 + seed * .7);
        float blink = .72 + .28 * sin(time * (.5 + seed) + seed * 40.);
        float star = smoothstep(r + .7, r - .5, length(q));
        if (far == 0. && seed > .88) {
          vec2 a = abs(q);
          star = max(star, smoothstep(1.4, .2, sqrt(a.x) * sqrt(a.y) * .8 + max(a.x, a.y) * .09));
        }
        c = mix(c, CREAM, star * blink * mix(.95, .5, far));
      }
      return c;
    }

    vec3 stipple(float cream, float blue, vec2 n) {
      vec3 c = mix(INK, BLUE, step(n.y, blue) * (.55 + .45 * blue));
      return mix(c, CREAM, step(n.x, cream));
    }

    vec4 trace(vec2 p, vec2 n) {
      float st = sin(pitch), ct = cos(pitch), best = 1e5;
      vec3 d = vec3(0., -st, -ct), o = vec3(p.x, 0., 0.) + vec3(0., ct, -st) * p.y - d * 8.;
      vec3 colour = vec3(0.);
      float level = mix(1.75 + gap, -1.75 - gap, scan);

      for (int i = 0; i < 3; i++) {
        float row = float(i), y = (1. - row) * (2. * H + .13 + gap);
        float slip = hurt * (hash(vec2(floor(time * 22.), row)) - .5) * .42;
        float x = o.x - slip;
        if (abs(x) >= 1.) continue;
        float z = sqrt(1. - x * x), t = (z - o.z) / d.z, h = o.y + t * d.y - y;
        if (abs(h) < H && t < best) {
          best = t;
          float lam = dot(vec2(x, z), normalize(vec2(-.86, .5)));
          float rim = smoothstep(H - .05, H - .035, h) * .16;
          colour = stipple(smoothstep(.42, 1.12, lam) + rim, smoothstep(-.72, .3, lam) + rim, n);
          float a = (atan(x, z) + time * (.10 + .035 * row) + row) * 7.0028;
          vec2 grid = vec2(a, (h + H) / (2. * H) * 4.), id = floor(grid), f = abs(fract(grid) - .5);
          float lit = step(.62, hash(id + 31. * row)) * step(f.x, .33) * step(f.y, .24) * data;
          float done = mint * smoothstep(level - .02, level + .02, h + y);
          colour = mix(colour, mix(CREAM, MINT, done), lit * (.25 + .65 * smoothstep(-.9, .7, lam)));
          float edge = smoothstep(H - .028, H - .012, abs(h));
          colour = mix(colour, MINT, edge * done);
          colour = mix(colour, ORANGE, step(n.x, hurt * .55));
          colour = mix(colour, MINT, mint * smoothstep(.05, 0., abs(h + y - level)));
        }
        t = (y + H - o.y) / d.y;
        vec3 q = o + t * d;
        q.x -= slip;
        float r = length(q.xz);
        if (r < 1. && t < best) {
          best = t;
          float lam = .60 - .50 * q.x - .30 * q.z;
          float open = row > 0. ? smoothstep(.02, .42, gap) : 1.;
          colour = stipple(smoothstep(.02, 1., lam) * open, (.55 + .45 * smoothstep(-.4, .5, lam)) * open, n);
          float track = smoothstep(.10, .04, abs(fract(r * 7.) - .5)) * step(.2, r);
          float done = mint * smoothstep(level - .02, level + .02, y + H);
          colour = mix(colour, mix(INK, MINT, done), track * data * mix(.28, .8, done));
          colour = mix(colour, MINT, done * smoothstep(.975, .985, r));
          colour = mix(colour, ORANGE, step(n.x, hurt * .4));
        }
      }

      float cl = cos(lean), sl = sin(lean);
      vec3 e = vec3(cl, sl, 0.), m = vec3(-sl, cl, 0.);
      vec3 hub = vec3(0., level * mint, 0.);
      float t = dot(hub - o, m) / dot(d, m);
      vec3 q = o + t * d - hub;
      vec2 on = vec2(dot(q, e), q.z);
      float r = length(on), side = abs(on.x) / max(r, .001);
      float wide = .036 + .10 * side * side * side * (1. - .55 * mint);
      if (t < best && r < 1.62 && r > 1.62 - wide) {
        best = t;
        colour = mix(CREAM, MINT, mint);
      }

      float turn = orbit;
      vec3 ball = (e * cos(turn) - vec3(0., 0., 1.) * sin(turn)) * 2.02 + m * .16;
      vec3 oc = o - ball;
      float b = dot(oc, d), c = dot(oc, oc) - .036, disc = b * b - c;
      if (disc > 0. && -b - sqrt(disc) < best) {
        best = -b - sqrt(disc);
        vec3 normal = normalize(oc + best * d);
        float lam = dot(normal, normalize(vec3(-.65, .55, .55)));
        colour = mix(vec3(.42, .11, .04), ORANGE, step(n.x, smoothstep(-.45, .55, lam)));
      }
      return best < 1e4 ? vec4(colour, 1.) : vec4(0.);
    }

    void main() {
      vec2 at = vec2(gl_FragCoord.x, gl_FragCoord.y) / px;
      vec3 back = sky(at);
      vec2 p = (at - centre) / unit;
      back += vec3(.012, .04, .16) * exp(-dot(p, p) * .33) * light;
      if (dot(p, p) < 7.5 + gap * 8.) {
        vec2 speck = floor(at * 1.15);
        vec2 n = vec2(hash(speck), hash(speck + 91.7));
        float s = .25 / (px * unit);
        vec4 sum = trace(p + vec2(s, 3. * s) * .5, n) + trace(p + vec2(-3. * s, s) * .5, n)
                 + trace(p + vec2(-s, -3. * s) * .5, n) + trace(p + vec2(3. * s, -s) * .5, n);
        sum *= .25;
        back = mix(back, sum.a > 0. ? sum.rgb / sum.a : back, sum.a * light);
      }
      gl_FragColor = vec4(back, 1.);
    }`;

  function compile(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
    return shader;
  }

  const program = gl.createProgram();
  try {
    gl.attachShader(program, compile(gl.VERTEX_SHADER, vertex));
    gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fragment));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
  } catch (error) {
    console.warn('Showing the still image.', error);
    return still();
  }
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const corner = gl.getAttribLocation(program, 'p');
  gl.enableVertexAttribArray(corner);
  gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);
  const at = {};
  for (const name of ['size', 'centre', 'px', 'unit', 'time', 'drift', 'gap', 'pitch', 'lean', 'orbit',
    'data', 'scan', 'mint', 'hurt', 'light']) at[name] = gl.getUniformLocation(program, name);

  // x and y move the planet from the middle of the window, as a fraction of its size.
  // The second set applies to narrow windows, where text sits below the planet.
  const base = {x: .25, y: .02, s: 1, gap: 0, pitch: .33, lean: .36, data: .25, scan: 0, mint: 0, light: 1};
  const poses = {
    hero:  [{data: .12}, {x: 0, y: .27, s: .92, data: .12}],
    why:   [{x: .43, y: .34, s: .5, light: .8}, {x: .4, y: .46, s: .36, light: .5}],
    ask:   [{x: .27, y: 0, s: .9, data: .7}, {x: 0, y: .25, s: .74, data: .7}],
    rule:  [{x: .27, y: 0, s: .95, gap: .1, data: .9, lean: .16}, {x: 0, y: .24, s: .74, gap: .1, data: .9, lean: .16}],
    code:  [{x: .27, y: 0, s: .86, gap: .46, data: 1, lean: .06}, {x: 0, y: .24, s: .62, gap: .4, data: 1, lean: .06}],
    check: [{x: .27, y: 0, s: .86, gap: .46, data: 1, lean: 0, scan: 1, mint: 1},
            {x: 0, y: .24, s: .62, gap: .4, data: 1, lean: 0, scan: 1, mint: 1}],
    proof: [{x: .42, y: .36, s: .46, data: .8, light: .75}, {x: .4, y: .46, s: .36, light: .5}],
    crash: [{x: .42, y: .36, s: .46, data: .8, light: .8, lean: -.2}, {x: .4, y: .46, s: .36, light: .5, lean: -.2}],
    more:  [{x: .34, y: .32, s: .6, light: .85}, {x: .4, y: .46, s: .36, light: .5}],
    end:   [{x: .24, y: -.02, s: 1.05, data: .6}, {x: 0, y: .2, s: .8, data: .6}]
  };
  const keys = Object.keys(base);
  const stops = [...document.querySelectorAll('[data-scene]')];
  const wide = matchMedia('(min-width: 821px)');
  const pose = name => ({...base, ...poses[name][wide.matches ? 0 : 1]});

  function goal() {
    const middle = innerHeight / 2;
    const marks = stops.map(stop => {
      const box = stop.getBoundingClientRect();
      // Hold a pose while a tall section fills the window.
      const slack = Math.max(0, box.height - innerHeight) / 2;
      const centre = box.top + box.height / 2 - middle;
      return Math.sign(centre) * Math.max(0, Math.abs(centre) - slack);
    });
    let next = marks.findIndex(mark => mark > 0);
    if (next < 0) next = stops.length - 1;
    const last = Math.max(0, next - 1);
    const span = marks[next] - marks[last];
    let mix = span > 0 ? Math.min(1, Math.max(0, -marks[last] / span)) : 1;
    mix = mix * mix * (3 - 2 * mix);
    const from = pose(stops[last].dataset.scene), to = pose(stops[next].dataset.scene);
    return Object.fromEntries(keys.map(key => [key, from[key] + (to[key] - from[key]) * mix]));
  }

  let quality = 1, slow = 0, now = goal(), clock = 0, before = 0, hurt = 0, visible = true;
  const pointer = {x: 0, y: 0, tx: 0, ty: 0};

  function resize() {
    const ratio = Math.min(devicePixelRatio || 1, 1.75) * quality;
    canvas.width = Math.round(innerWidth * ratio);
    canvas.height = Math.round(innerHeight * ratio);
    gl.viewport(0, 0, canvas.width, canvas.height);
  }

  function frame(stamp) {
    requestAnimationFrame(frame);
    const step = Math.min(100, stamp - before);
    before = stamp;
    if (!visible || document.hidden) return;
    // Give up resolution before giving up smoothness.
    slow = step > 26 ? slow + 1 : Math.max(0, slow - .5);
    if (slow > 24 && quality > .4) { quality *= .75; slow = 0; resize(); }

    clock += step / 1000;
    const ease = 1 - Math.exp(-step / 130), target = goal();
    for (const key of keys) now[key] += (target[key] - now[key]) * ease;
    pointer.x += (pointer.tx - pointer.x) * ease * .5;
    pointer.y += (pointer.ty - pointer.y) * ease * .5;
    hurt *= Math.exp(-step / 260);

    const width = innerWidth, height = innerHeight;
    const unit = Math.min(height * .235, width * (wide.matches ? .125 : .235)) * now.s;
    gl.uniform2f(at.size, width, height);
    gl.uniform2f(at.centre, width * (.5 + now.x), height * (.5 + now.y));
    gl.uniform1f(at.px, canvas.width / width);
    gl.uniform1f(at.unit, unit);
    gl.uniform1f(at.time, clock);
    gl.uniform1f(at.drift, -scrollY);
    gl.uniform1f(at.gap, now.gap);
    gl.uniform1f(at.pitch, now.pitch + pointer.y * .12);
    gl.uniform1f(at.lean, now.lean + pointer.x * .1);
    gl.uniform1f(at.orbit, .3 + clock * .16);
    gl.uniform1f(at.data, now.data);
    gl.uniform1f(at.scan, now.scan);
    gl.uniform1f(at.mint, now.mint);
    gl.uniform1f(at.hurt, hurt > .01 ? hurt : 0);
    gl.uniform1f(at.light, now.light);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  canvas.id = 'space';
  canvas.setAttribute('aria-hidden', 'true');
  canvas.addEventListener('webglcontextlost', still);
  document.body.prepend(canvas);
  root.classList.add('live');
  addEventListener('resize', resize);
  addEventListener('pointermove', event => {
    if (event.pointerType !== 'mouse') return;
    pointer.tx = event.clientX / innerWidth * 2 - 1;
    pointer.ty = event.clientY / innerHeight * 2 - 1;
  }, {passive: true});
  // The planet takes the hit when a replay breaks something.
  document.addEventListener('scene-hit', event => { hurt = event.detail || 1; });
  document.getElementById('kill')?.addEventListener('click', () => { hurt = 1; });
  document.getElementById('fault')?.addEventListener('click', () => { hurt = .7; });

  // Rest while an opaque section covers the whole window.
  const covers = [...document.querySelectorAll('.paper')];
  function cover() {
    visible = !covers.some(cover => {
      const box = cover.getBoundingClientRect();
      return box.top < -innerWidth * .06 && box.bottom > innerHeight;
    });
  }
  addEventListener('scroll', cover, {passive: true});
  resize();
  cover();
  requestAnimationFrame(frame);
})();
