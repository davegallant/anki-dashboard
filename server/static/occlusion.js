// Image occlusion cards, for the card frame. Anki's template calls
// anki.imageOcclusion.setup(); the masks come as hidden cloze elements, sized
// as fractions of the image, and are drawn on a canvas over it.
(() => {
  "use strict";
  const get = (sel) => document.querySelector(sel);
  const CANVAS = "#image-occlusion-canvas", IMAGE = "#image-occlusion-container img";
  let masksOff = false;

  function loaded(img) {
    return img.complete ? null : new Promise((r) => { img.addEventListener("load", r); img.addEventListener("error", r); });
  }

  // Colours and borders come from the note type's styling.
  function look(style, kind, fill, border) {
    const [width, color] = style.getPropertyValue(`--${kind}-shape-border`).trim().split(/\s+/);
    return { fill: style.getPropertyValue(`--${kind}-shape-color`).trim() || fill,
      line: Number.isNaN(parseFloat(width)) ? 1 : parseFloat(width), stroke: color || border };
  }

  function shape(ctx, el, { fill, line, stroke }) {
    const d = el.dataset, { width: W, height: H } = ctx.canvas;
    const x = (v) => Math.round((parseFloat(v) || 0) * W), y = (v) => Math.round((parseFloat(v) || 0) * H);
    const left = x(d.left), top = y(d.top);
    ctx.save();
    ctx.translate(left, top);
    // Anki counts angles in ten-thousandths of a turn; polygons are stored already turned.
    if (d.shape !== "polygon") ctx.rotate((parseFloat(d.angle) || 0) / 10000 * 2 * Math.PI);
    ctx.fillStyle = fill; ctx.strokeStyle = stroke; ctx.lineWidth = line;
    ctx.beginPath();
    if (d.shape === "rect") ctx.rect(0, 0, x(d.width), y(d.height));
    else if (d.shape === "ellipse") ctx.ellipse(x(d.rx), y(d.ry), x(d.rx), y(d.ry), 0, 0, 2 * Math.PI);
    else if (d.shape === "polygon") {
      const points = (d.points || "").split(" ").map((p) => p.split(",")).map(([a, b]) => [x(a), y(b)]);
      const x0 = Math.min(...points.map((p) => p[0])), y0 = Math.min(...points.map((p) => p[1]));
      for (const [a, b] of points) ctx.lineTo(a - x0, b - y0);
      ctx.closePath();
    } else if (d.shape === "text") label(ctx, d, H);
    if (d.shape !== "text") { ctx.fill(); if (line) ctx.stroke(); }
    ctx.restore();
  }

  function label(ctx, d, height) {
    const scale = parseFloat(d.scale) || 1, lines = (d.text || "").split("\n");
    ctx.scale(scale, scale);
    ctx.font = `${d.fontSize ? parseFloat(d.fontSize) * height : 40}px Arial`;
    ctx.textBaseline = "top";
    const m = ctx.measureText("M"), step = 1.5 * (m.actualBoundingBoxAscent + m.actualBoundingBoxDescent);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, Math.max(...lines.map((l) => ctx.measureText(l).width)) + 5, lines.length * step + 5);
    ctx.fillStyle = d.fill || "#000000";
    lines.forEach((l, i) => ctx.fillText(l, 0, i * step));
  }

  function draw() {
    const canvas = get(CANVAS), img = get(IMAGE);
    if (!canvas || !img || !img.naturalWidth) return;
    // Sharp on dense screens, but within what phones allow for one canvas.
    const { naturalWidth: w, naturalHeight: h } = img;
    const fit = Math.min(canvas.clientWidth * devicePixelRatio / w, canvas.clientHeight * devicePixelRatio / h);
    const scale = Math.min(fit, 4096 / Math.sqrt(w * h));
    canvas.width = Math.floor(w * scale); canvas.height = Math.floor(h * scale);
    const ctx = canvas.getContext("2d"), style = getComputedStyle(canvas);
    const each = (cls, kind, fill, border, wanted) => {
      const base = look(style, kind, fill, border);
      for (const el of document.querySelectorAll(`div.${cls}[data-shape]`)) {
        if (wanted(el) && (!masksOff || el.dataset.shape === "text")) shape(ctx, el, kind === "inactive" && el.dataset.fill ? { ...base, fill: el.dataset.fill } : base);
      }
    };
    each("cloze", "active", "#ff8e8e", "#212121", () => true);
    each("cloze-inactive", "inactive", "#ffeba2", "#212121", (el) => el.dataset.occludeinactive === "1");
    each("cloze-highlight", "highlight", "#ff8e8e00", "#ff8e8e", () => true);
  }

  function toggle() { masksOff = !masksOff; draw(); }

  async function setup() {
    const box = get("#image-occlusion-container"), img = get(IMAGE), button = get("#toggle");
    if (!box) return;
    masksOff = false;
    if (button) {
      if (get('[data-occludeinactive="1"]')) button.addEventListener("click", toggle);
      else button.style.display = "none";
    }
    if (!img) { box.textContent = "This card has no image."; return; }
    box.style.visibility = "hidden";  // never show the picture before its masks
    await loaded(img);
    if (img.naturalWidth) box.style.aspectRatio = `${img.naturalWidth / img.naturalHeight}`;
    draw();
    box.style.visibility = "";
  }

  addEventListener("resize", draw);
  addEventListener("keydown", (e) => {
    const button = get("#toggle");
    if (e.key === "M" && button && button.style.display !== "none") toggle();
  });
  window.anki = { imageOcclusion: { setup } };
})();
