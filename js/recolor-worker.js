const cache = new Map();

function smooth(a, b, x) {
  if (b === a) return 0;
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
}

function hsvOf(r, g, b) {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const v = max;
  const s = max === 0 ? 0 : (max - min) / max;
  let h = 0;
  if (max !== min) {
    const d = max - min;
    if (max === r) h = (60 * ((g - b) / d) + 360) % 360;
    else if (max === g) h = 60 * ((b - r) / d) + 120;
    else h = 60 * ((r - g) / d) + 240;
  }
  return [h, s, v];
}

function fromHsv(h, s, v) {
  const c = v * s;
  const hp = ((h % 360) + 360) % 360 / 60;
  const x = c * (1 - Math.abs(hp % 2 - 1));
  let r = 0;
  let g = 0;
  let b = 0;
  if (hp < 1) [r, g, b] = [c, x, 0];
  else if (hp < 2) [r, g, b] = [x, c, 0];
  else if (hp < 3) [r, g, b] = [0, c, x];
  else if (hp < 4) [r, g, b] = [0, x, c];
  else if (hp < 5) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  const m = v - c;
  return [r + m, g + m, b + m];
}

function mix(src, dst, t) {
  const k = Math.max(0, Math.min(1, t));
  return [
    src[0] + (dst[0] - src[0]) * k,
    src[1] + (dst[1] - src[1]) * k,
    src[2] + (dst[2] - src[2]) * k,
  ];
}

function mapPixel(r, g, b) {
  const [h, s, v] = hsvOf(r, g, b);
  const lead = g - Math.max(r, b);
  const wG = Math.min(smooth(100, 128, h), 1 - smooth(166, 178, h))
    * smooth(0.1, 0.18, s)
    * smooth(0, 0.05, lead + 0.02);
  const wW = Math.min(smooth(180, 190, h), 1 - smooth(206, 216, h))
    * smooth(0.42, 0.52, s)
    * (1 - wG);
  const accent = smooth(0.34, 0.48, s) * (1 - wG) * (1 - wW);
  const ink = 1 - smooth(0.16, 0.3, v);
  const wU = (1 - wG) * (1 - wW) * (1 - accent) * (1 - ink);
  const lifted = Math.min(0.995, 0.58 + 0.46 * v);
  const grey = [lifted, lifted, lifted];
  const mint = fromHsv(142, v < 0.5 ? 0.16 : 0.12, Math.min(0.975, 0.84 + 0.18 * v));
  const shade = 0.96 + 0.04 * v;
  const water = [(170 / 255) * shade, (218 / 255) * shade, shade];
  let out = [r, g, b];
  out = mix(out, mint, wG * 0.96);
  out = mix(out, water, wW * 0.97);
  out = mix(out, grey, wU * 0.96);
  return out;
}

function recolor(data) {
  for (let i = 0; i < data.length; i += 4) {
    const out = mapPixel(data[i] / 255, data[i + 1] / 255, data[i + 2] / 255);
    data[i] = Math.max(0, Math.min(255, Math.round(out[0] * 255)));
    data[i + 1] = Math.max(0, Math.min(255, Math.round(out[1] * 255)));
    data[i + 2] = Math.max(0, Math.min(255, Math.round(out[2] * 255)));
  }
}

async function bitmapFrom(buffer) {
  const blob = new Blob([buffer], { type: "image/jpeg" });
  try {
    return await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
  } catch {
    return createImageBitmap(blob);
  }
}

async function encode(buffer) {
  const bitmap = await bitmapFrom(buffer);
  const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(bitmap, 0, 0);
  bitmap.close?.();
  const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
  recolor(image.data);
  ctx.putImageData(image, 0, 0);
  const blob = await canvas.convertToBlob({ type: "image/png" });
  return blob.arrayBuffer();
}

self.onmessage = (event) => {
  const { id, url, mode } = event.data;
  const key = `${mode}|${url}`;
  const cached = cache.get(key);
  if (cached) {
    self.postMessage({ id, buffer: cached.slice(0) });
    return;
  }
  fetch(url).then(async (response) => {
    if (!response.ok) throw new Error(String(response.status));
    const original = await response.arrayBuffer();
    const buffer = mode === "light" ? await encode(original) : original;
    cache.set(key, buffer);
    self.postMessage({ id, buffer: buffer.slice(0) });
  }).catch((error) => {
    self.postMessage({ id, error: String(error?.message || error) });
  });
};
