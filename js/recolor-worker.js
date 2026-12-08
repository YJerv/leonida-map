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

const MINOR = [0xB0 / 255, 0xBA / 255, 0xC8 / 255];
const MAJOR = [0x8C / 255, 0x9D / 255, 0xB5 / 255];
const OUTLINE = [0x6A / 255, 0x7C / 255, 0x96 / 255];

function classify(r, g, b) {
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
  const roadSat = 1 - smooth(0.05, 0.13, s);
  const roadVal = smooth(0.72, 0.82, v);
  const wRoad = wU * roadSat * roadVal;
  const wLand = wU - wRoad;
  return { wG, wW, wRoad, wLand, v };
}

function baseColor(r, g, b, info) {
  const lifted = Math.min(0.955, 0.62 + 0.4 * info.v);
  const land = [lifted, lifted, lifted];
  const mint = fromHsv(142, info.v < 0.5 ? 0.16 : 0.12, Math.min(0.975, 0.84 + 0.18 * info.v));
  const shade = 0.96 + 0.04 * info.v;
  const water = [(170 / 255) * shade, (218 / 255) * shade, shade];
  let out = [r, g, b];
  out = mix(out, mint, info.wG * 0.96);
  out = mix(out, water, info.wW * 0.97);
  out = mix(out, land, info.wLand * 0.96);
  out = mix(out, MINOR, info.wRoad * 0.96);
  return out;
}

function recolor(data, width, height) {
  const count = width * height;
  const road = new Float32Array(count);
  const rgb = new Float32Array(count * 3);
  for (let p = 0, i = 0; p < count; p += 1, i += 4) {
    const r = data[i] / 255;
    const g = data[i + 1] / 255;
    const b = data[i + 2] / 255;
    const info = classify(r, g, b);
    road[p] = info.wRoad;
    const out = baseColor(r, g, b, info);
    rgb[p * 3] = out[0];
    rgb[p * 3 + 1] = out[1];
    rgb[p * 3 + 2] = out[2];
  }
  const lum = new Float32Array(count);
  for (let p = 0; p < count; p += 1) {
    lum[p] = 0.2126 * rgb[p * 3] + 0.7152 * rgb[p * 3 + 1] + 0.0722 * rgb[p * 3 + 2];
  }
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const p = y * width + x;
      if (road[p] < 0.35) continue;
      let roads = 0;
      let known = 0;
      let edge = 0;
      let sum = 0;
      let n = 0;
      for (let dy = -2; dy <= 2; dy += 1) {
        for (let dx = -2; dx <= 2; dx += 1) {
          const xx = x + dx;
          const yy = y + dy;
          if (xx < 0 || yy < 0 || xx >= width || yy >= height) continue;
          const q = yy * width + xx;
          known += 1;
          if (road[q] > 0.45) roads += 1;
          else if (Math.abs(dx) <= 1 && Math.abs(dy) <= 1) edge += 1;
          if (Math.abs(dx) <= 1 && Math.abs(dy) <= 1) {
            sum += lum[q];
            n += 1;
          }
        }
      }
      const frac = known ? roads / known : 0;
      const major = smooth(0.42, 0.72, frac);
      let color = mix(MINOR, MAJOR, major);
      if (edge > 0) color = mix(color, OUTLINE, Math.min(0.55, edge * 0.22));
      const painted = mix([rgb[p * 3], rgb[p * 3 + 1], rgb[p * 3 + 2]], color, Math.min(1, road[p]));
      const mean = n ? sum / n : lum[p];
      const delta = Math.max(-0.045, Math.min(0.045, lum[p] - mean));
      const next = Math.max(0.05, lum[p] + delta * 0.65);
      const scale = lum[p] > 0.02 ? next / lum[p] : 1;
      rgb[p * 3] = painted[0] * scale;
      rgb[p * 3 + 1] = painted[1] * scale;
      rgb[p * 3 + 2] = painted[2] * scale;
    }
  }
  for (let p = 0, i = 0; p < count; p += 1, i += 4) {
    data[i] = Math.max(0, Math.min(255, Math.round(rgb[p * 3] * 255)));
    data[i + 1] = Math.max(0, Math.min(255, Math.round(rgb[p * 3 + 1] * 255)));
    data[i + 2] = Math.max(0, Math.min(255, Math.round(rgb[p * 3 + 2] * 255)));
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
  recolor(image.data, canvas.width, canvas.height);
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
