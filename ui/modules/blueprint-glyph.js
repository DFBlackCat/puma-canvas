/** Portable, inert custom mark encoded as 64 pixels + a fixed palette key. */
export const glyphPalette = Object.freeze({
  ink: ["#eef2ff", "#1e293b"], ocean: ["#e0f2fe", "#075985"],
  leaf: ["#dcfce7", "#166534"], berry: ["#fce7f3", "#9d174d"],
});
const pattern = /^pumapix1:(ink|ocean|leaf|berry):([0-9a-f]{16})$/;
export function readBlueprintGlyph(key) {
  const match = pattern.exec(key);
  if (!match || !/[1-9a-f]/.test(match[2])) return null;
  return {color: match[1], pixels: [...match[2]].flatMap(c =>
    [8,4,2,1].map(mask => Boolean(Number.parseInt(c, 16) & mask)))};
}
export function encodeBlueprintGlyph(color, pixels) {
  if (!Object.hasOwn(glyphPalette, color) || pixels.length !== 64 || !pixels.some(Boolean)) return "";
  let bits = "";
  for (let i = 0; i < 64; i += 4) {
    bits += ((+!!pixels[i] << 3) | (+!!pixels[i+1] << 2) | (+!!pixels[i+2] << 1) | +!!pixels[i+3]).toString(16);
  }
  return `pumapix1:${color}:${bits}`;
}
export function renderBlueprintGlyph(glyph, px) {
  const [background, ink] = glyphPalette[glyph.color];
  const shape = glyph.pixels.map((on, i) => on ? `M${i%8+1} ${(i>>3)+1}h1v1h-1z` : "").join("");
  return `<span class="ic-app-logo" style="width:${px}px;height:${px}px" title="Custom blueprint icon"><svg viewBox="0 0 10 10" aria-hidden="true"><rect width="10" height="10" rx="1.5" fill="${background}"/><path d="${shape}" fill="${ink}"/></svg></span>`;
}
export function checkGlyphPng(bytes) {
  const sig = [137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82];
  if (bytes.length < 33 || bytes.length > 1024 * 1024 || sig.some((v, i) => bytes[i] !== v)) {
    throw new Error("Choose a PNG smaller than 1 MB.");
  }
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const width = dv.getUint32(16), height = dv.getUint32(20);
  if (!width || !height || width > 512 || height > 512) {
    throw new Error("Choose a PNG no larger than 512 × 512 pixels.");
  }
  // Only one decoded local frame is converted; don't accept animated PNGs.
  for (let i = 8; i + 12 <= bytes.length;) {
    if (bytes[i+4] === 97 && bytes[i+5] === 99 && bytes[i+6] === 84 && bytes[i+7] === 76) {
      throw new Error("Choose a static PNG.");
    }
    const next = i + 12 + dv.getUint32(i);
    if (next > bytes.length) throw new Error("This PNG is incomplete.");
    i = next;
  }
  return {width, height};
}
export async function importBlueprintGlyphPng(file) {
  if (file.size < 33 || file.size > 1024 * 1024) throw new Error("Choose a PNG smaller than 1 MB.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  checkGlyphPng(bytes);
  const img = await createImageBitmap(new Blob([bytes], {type:"image/png"}));
  try {
    const cvs = document.createElement("canvas");
    cvs.width = cvs.height = 8;
    const ctx = cvs.getContext("2d", {willReadFrequently:true});
    const ratio = 8 / Math.max(img.width, img.height);
    const w = img.width * ratio, h = img.height * ratio;
    ctx.drawImage(img, (8 - w) / 2, (8 - h) / 2, w, h);
    const channels = ctx.getImageData(0, 0, 8, 8).data;
    const opaque = Array.from({length:64}, (_,i) => channels[i*4+3] >= 120);
    const anyTransparent = opaque.includes(false);
    return opaque.map((on,i) => on && (anyTransparent ||
      0.2126*channels[i*4] + 0.7152*channels[i*4+1] + 0.0722*channels[i*4+2] < 160));
  } finally {
    img.close();
  }
}
