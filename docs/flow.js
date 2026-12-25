class BloodFlow {
  constructor(scene) {
    this.scene = scene;
    this.field = scene.querySelector("#stream");
    this.motion = scene.querySelector("#sparks");
    this.animate = this.animate.bind(this);
    this.playing = false;
    this.t = 0;
  }

  setPlaying(playing) {
    this.playing = playing;
    this.last = null;
    this.schedule();
  }

  schedule() {
    cancelAnimationFrame(this.frame);
    if (this.playing && this.points?.length && !this.scene.hidden)
      this.frame = requestAnimationFrame(this.animate);
  }

  animate(now) {
    if (this.last == null) this.last = now;
    if (now - this.last > 35) {
      this.t += Math.min(0.1, (now - this.last) / 1000);
      this.last = now;
      this.paintSparks();
    }
    this.schedule();
  }

  draw(events) {
    const { width, height } = this.scene.getBoundingClientRect();
    const vertical = width <= 620;
    const length = vertical ? height : width;
    const depth = vertical ? width : height;
    const scale = Math.min(1.24, Math.max(0.6, width / 1260));
    this.scale = scale;
    this.seed = 1857;
    this.length = length;
    this.depth = depth;
    this.sparks = [];
    for (const canvas of [this.field, this.motion]) {
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      const ctx = canvas.getContext("2d");
      ctx.scale(ratio, ratio);
      if (vertical) ctx.transform(0, 1, 1, 0, 0, 0);
    }
    this.ctx = this.field.getContext("2d");
    this.vertical = vertical;
    this.points = events.map(({ first, bucket }, i) => {
      const u = (i + 0.5) / events.length;
      const x = length * (vertical ? 0.02 + 0.96 * u : 0.026 + 0.948 * u);
      const offset = vertical
        ? [-0.12, 0.103, -0.085, 0.126, -0.088, 0.07]
        : [-0.063, 0.088, -0.098, 0.109, -0.043, 0.079];
      const y = depth * (0.5 + offset[i]);
      const r = scale * (first ? 32 : bucket === "quiet" ? 17 : 20);
      return {
        x,
        y,
        first,
        bucket,
        r,
        left: vertical ? y : x,
        top: vertical ? x : y,
        size: 2 * (r + scale * (first ? 10 : 15)),
      };
    });
    if (events.length) {
      this.paint();
      this.paintSparks();
    }
    this.schedule();
    return this.points;
  }

  rand() {
    this.seed = (Math.imul(this.seed, 1664525) + 1013904223) >>> 0;
    return this.seed / 4294967296;
  }

  fuzz() {
    return this.rand() + this.rand() + this.rand() - 1.5;
  }

  disk(x, y, r, fill) {
    const c = this.ctx;
    c.fillStyle = fill;
    c.beginPath();
    c.arc(x, y, r, 0, 2 * Math.PI);
    c.fill();
  }

  glow(x, y, r, color) {
    const g = this.ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, color);
    g.addColorStop(1, "rgba(120,0,14,0)");
    this.disk(x, y, r, g);
  }

  arc(x, y, r, color, width = 1, start = 0, len = 2 * Math.PI) {
    const c = this.ctx;
    c.beginPath();
    c.arc(x, y, r, start, start + len);
    c.strokeStyle = color;
    c.lineWidth = width;
    c.stroke();
  }

  paint() {
    const { ctx: c, length: w, depth: h, scale: s, points } = this;
    c.globalCompositeOperation = "lighter";
    const haze = c.createRadialGradient(w * 0.52, h * 0.5, 0, w * 0.52, h * 0.5, w * 0.6);
    haze.addColorStop(0, "#26020977");
    haze.addColorStop(1, "#14010800");
    c.fillStyle = haze;
    c.fillRect(0, 0, w, h);
    for (let i = 0; i < (w * h) / 340; i++) {
      const x = w * this.rand(),
        y = h * this.rand(),
        v = Math.pow(this.rand(), 4);
      this.disk(x, y, s * (0.42 + v * 1.24), "rgba(219,19,39," + (0.08 + 0.34 * this.rand()) + ")");
      if (v > 0.85) this.glow(x, y, (3 + this.rand() ** 4 * 26) * s, "#c500172a");
    }
    const knots = [{ x: -w * 0.17, y: h * 0.64 }, ...points, { x: w * 1.19, y: h * 0.38 }];
    const slopes = knots.map((p, i) => {
      const a = knots[Math.max(0, i - 1)],
        b = knots[Math.min(knots.length - 1, i + 1)];
      return (
        (b.y - a.y) / (b.x - a.x) +
        [0, -0.65, 0.38, 0.22, -0.39, -0.75, 0.2, 0][i] * (this.vertical ? 1.45 : 1)
      );
    });
    for (let i = 0; i < knots.length - 1; i++) {
      const a = knots[i],
        b = knots[i + 1];
      const dx = b.x - a.x;
      const twist = [1, 1, 1, -1, -1, 1, -1][i] * Math.min(dx * 0.28, 82 * s);
      const curve = (t) => {
        const m = (1 - t) * t;
        return (
          a.y * (1 - t) +
          b.y * t +
          m * ((b.y - a.y) * (2 * t - 1) + dx * ((1 - t) * slopes[i] - t * slopes[i + 1])) +
          twist * m * Math.sin(t * 2 * Math.PI) * 0.62
        );
      };
      this.bundle(a.x, dx, curve, twist, i === 0 || i === knots.length - 2);
    }
    for (const p of points) this.bead(p);
    const fade = c.createLinearGradient(0, 0, w, 0);
    fade.addColorStop(0, "#000a");
    fade.addColorStop(0.09, "#0000");
    fade.addColorStop(0.91, "#0000");
    fade.addColorStop(1, "#000a");
    c.globalCompositeOperation = "destination-out";
    c.fillStyle = fade;
    c.fillRect(0, 0, w, h);
    c.globalCompositeOperation = "source-over";
  }

  bundle(x0, dx, curve, twist, end) {
    const { ctx: c, scale: s } = this;
    const N = Math.ceil(dx / 2);
    const flow = Array.from({ length: N + 1 }, (_, i) => curve(i / N));
    const width = (t) =>
      s * (0.44 + 0.67 * Math.sin(Math.PI * t) + 0.32 * Math.sin(t * 4 * Math.PI + x0));
    for (let i = 0; i < N; i += 4) {
      const x = x0 + (dx * i) / N,
        y = flow[i],
        w = width(i / N);
      this.glow(x, y, 100 * w, "#ba000910");
      this.glow(x, y, 28 * w, "#e400141a");
      this.glow(x, y, 8 * w, "#e6101c29");
    }
    const strand = (spread, weight, color, side) => {
      const shift = this.fuzz() * spread * 1.6,
        phase = this.rand() * 6.28;
      const r1 = this.fuzz() * spread * 0.6,
        r2 = this.fuzz() * spread * 0.6;
      c.beginPath();
      for (let i = 0; i <= N; i++) {
        const t = i / N,
          g = Math.sin(t * Math.PI);
        const drift =
          shift * g +
          (r1 * (1 - t) + r2 * t) +
          side * twist * g * Math.sin(2 * Math.PI * t + phase * 0.22);
        const swell = end ? 1 + 2 * g : 0.62 + 0.55 * g + 0.4 * Math.sin(6 * t + x0);
        const fine =
          spread *
          (0.115 * Math.sin(phase + 13 * t) +
            0.032 * Math.cos(phase * 3 + 36 * t) +
            0.012 * this.fuzz());
        const x = x0 + dx * t,
          y = flow[i] + (drift + fine) * swell;
        c.lineTo(x, y);
      }
      c.lineWidth = weight * s;
      c.strokeStyle = color;
      c.stroke();
    };
    for (let i = 0; i < 22; i++) strand(22 * s, 3 + this.rand() * 8, "#9f00120c", this.fuzz() * 0.45);
    for (let i = 0; i < 62; i++)
      strand(38 * s, 0.33 + this.rand() * 0.88, "#df032426", this.fuzz() * 0.9);
    for (let j of [-1, 1]) {
      for (let i = 0; i < 18; i++) strand(5 * s, 0.33 + this.rand() * 1.24, "#ff0d2234", j * 0.61);
    }
    for (let i = 0; i < 21; i++)
      strand(6 * s, 0.4 + this.rand() * 0.95, "#ff171d38", 0.11 * this.fuzz());
    for (let i = 0; i < dx * 3.3; i++) {
      const t = this.rand(),
        x = x0 + dx * t;
      const y = curve(t) + this.fuzz() * (10 + this.rand() ** 2 * 118) * width(t);
      const r = (0.4 + this.rand() ** 4 * 2) * s;
      const warm = this.rand() > 0.88;
      const alpha = 0.17 + 0.68 * this.rand();
      if (r > 1 * s) this.glow(x, y, r * (3 + this.rand() * 3), "#ec021642");
      this.disk(x, y, r, warm ? "rgba(255,166,109," + alpha + ")" : "rgba(249,22,48," + alpha + ")");
    }
    for (let i = 0; i < dx * 0.092; i++) {
      this.sparks.push({
        x0,
        dx,
        curve,
        offset: this.rand(),
        speed: 32 + this.rand() * 47,
        drift: s * this.fuzz() * 38,
        r: s * (0.55 + 1.3 * this.rand()),
      });
    }
  }

  bead({ x, y, r, first, bucket }) {
    const { ctx: c, scale: s } = this;
    const quiet = bucket === "quiet";
    const dim = quiet || bucket === "mixed" || bucket === "stable";
    const surge = bucket === "surged";
    const shift = bucket === "shifted";
    c.save();
    c.translate(x, y);
    if (this.vertical) c.transform(0, 1, 1, 0, 0, 0);
    c.globalCompositeOperation = "lighter";
    this.glow(0, 0, r * 4, dim ? "#bf02144d" : "#f3062180");
    this.glow(0, 0, r * 2.1, dim ? "#c8011660" : "#fa132bb5");
    for (let i = 0; i < 210; i++) {
      const angle = 2 * Math.PI * this.rand(),
        rad = r * (0.9 + this.rand() ** 2 * 1.9);
      const dx = Math.cos(angle) * rad,
        dy = Math.sin(angle) * rad;
      this.disk(
        dx,
        dy,
        (0.32 + this.rand() ** 3 * 1.38) * s,
        this.rand() < 0.13 ? "#ffb881b0" : "#ff243c99",
      );
    }
    c.globalCompositeOperation = "source-over";
    const g = c.createRadialGradient(0, 0, 0, 0, 0, r);
    const colors = first
      ? ["#ff4646", "#d70c27", "#a50019", "#ff3340", "#ff806b"]
      : dim
        ? ["#120609", "#23050d", "#38050c", "#4d0b13", "#9a1b2c"]
        : ["#ffebe0", "#ff2823", "#a2000c", "#f91128", "#ff8060"];
    [0, 0.42, 0.78, 0.95, 1].forEach((v, i) => g.addColorStop(v, colors[i]));
    this.disk(0, 0, r, g);
    c.globalCompositeOperation = "lighter";
    for (let i = 0; i < 220; i++) {
      const t = this.rand() * 2 * Math.PI,
        j = Math.sqrt(this.rand()) * r;
      this.disk(j * Math.cos(t), j * Math.sin(t), s * this.rand(), dim ? "#d7172133" : "#ff4b3999");
    }
    this.arc(0, 0, r * 0.92, dim ? "#ce405043" : "#ff865487", 1.35 * s, 3.65, 1.48);
    this.arc(0, 0, r * 0.95, "#ff523d70", 1.1 * s, 0.1, 1.52);
    for (let i = 0; i < 7; i++)
      this.arc(
        0,
        0,
        r + s * (this.rand() * 6 - 2),
        "#fb1e3438",
        0.75 * s,
        6.28 * this.rand(),
        0.65 + this.rand() * 2.3,
      );
    if (bucket === "mixed") {
      c.fillStyle = "#ffac8a";
      c.beginPath();
      c.arc(0, 0, r / 1.2, Math.PI * 0.5, Math.PI * 1.5);
      c.fill();
    }
    if (quiet) c.setLineDash([4 * s, 4 * s]);
    if (quiet || surge) this.arc(0, 0, r + 6.2 * s, quiet ? "#ffc6b2" : "#ff9682", 1.6 * s);
    if (surge) this.arc(0, 0, r + 10.3 * s, "#ff4a4a89", 1.1 * s);
    if (shift) {
      c.rotate(Math.PI / 4);
      c.strokeStyle = "#ffad50";
      c.lineWidth = 2 * s;
      c.strokeRect(-r, -r, 2 * r, 2 * r);
      c.rotate(-Math.PI / 4);
    }
    if (first) {
      c.fillStyle = "#fff3e6";
      c.scale(r / 30, r / 30);
      c.beginPath();
      c.moveTo(-1, -17);
      c.quadraticCurveTo(0, -19, 1, -17);
      c.lineTo(9, 0);
      c.bezierCurveTo(17, 19, -17, 19, -9, 0);
      c.fill();
    } else if (!dim) {
      this.glow(0, 0, r * 1.32, "#fc2f18ae");
      this.disk(0, 0, r * 0.24, "#ffd3a8");
    }
    c.restore();
  }

  paintSparks() {
    const c = this.motion.getContext("2d");
    c.clearRect(0, 0, this.length, this.depth);
    c.globalCompositeOperation = "lighter";
    for (const p of this.sparks) {
      const f = (p.offset + (this.t * p.speed) / p.dx) % 1;
      const x = p.x0 + p.dx * f,
        y = p.curve(f) + Math.sin(Math.PI * f) * p.drift;
      c.globalAlpha = Math.sin(Math.PI * f);
      c.fillStyle = "#ffac8b";
      c.beginPath();
      c.arc(x, y, p.r, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = "#ff102a35";
      c.beginPath();
      c.arc(x, y, p.r * 2.6, 0, Math.PI * 2);
      c.fill();
    }
  }
}
