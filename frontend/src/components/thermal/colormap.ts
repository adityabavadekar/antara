import type { AppConfig, ColorStops } from "@/lib/api";

/** `thermal` and the error map are the server's /v1/config control points; the rest are client-only. */

type Rgb = [number, number, number];
export type Stops = readonly (readonly [number, Rgb])[];

export type ColormapName = "thermal" | "inferno" | "turbo" | "viridis" | "grayscale";

export const COLORMAPS: { value: ColormapName; label: string }[] = [
  { value: "thermal", label: "Thermal (server default)" },
  { value: "inferno", label: "Inferno" },
  { value: "turbo", label: "Turbo" },
  { value: "viridis", label: "Viridis" },
  { value: "grayscale", label: "Grayscale (inverted IR)" },
];

/** Stops over normalised temperature: 0 = coldest end of the display range. */
const CLIENT_STOPS: Record<Exclude<ColormapName, "thermal">, Stops> = {
  inferno: reverse([
    [0.0, [0, 0, 4]],
    [0.14, [27, 12, 65]],
    [0.29, [74, 12, 107]],
    [0.43, [120, 28, 109]],
    [0.57, [165, 44, 96]],
    [0.71, [207, 68, 70]],
    [0.86, [237, 105, 37]],
    [1.0, [252, 255, 164]],
  ]),
  turbo: reverse([
    [0.0, [48, 18, 59]],
    [0.125, [70, 98, 215]],
    [0.25, [54, 170, 249]],
    [0.375, [26, 228, 182]],
    [0.5, [114, 254, 94]],
    [0.625, [200, 239, 52]],
    [0.75, [250, 186, 57]],
    [0.875, [246, 107, 25]],
    [1.0, [122, 4, 3]],
  ]),
  viridis: reverse([
    [0.0, [68, 1, 84]],
    [0.25, [59, 82, 139]],
    [0.5, [33, 145, 140]],
    [0.75, [94, 201, 98]],
    [1.0, [253, 231, 37]],
  ]),
  grayscale: [
    [0.0, [255, 255, 255]],
    [1.0, [0, 0, 0]],
  ],
};

export function btStops(cfg: AppConfig, name: ColormapName): Stops {
  return name === "thermal" ? cfg.colormaps.thermal.stops : CLIENT_STOPS[name];
}

export function errorStops(cfg: AppConfig): ColorStops {
  return cfg.colormaps.error.stops;
}

export function reverse(stops: Stops): Stops {
  return stops.map(([p, c]) => [1 - p, c] as const).sort((a, b) => a[0] - b[0]);
}

function sample(stops: Stops, t: number): Rgb {
  const x = Math.min(1, Math.max(0, t));
  for (let i = 1; i < stops.length; i++) {
    const [p1, c1] = stops[i];
    if (x <= p1) {
      const [p0, c0] = stops[i - 1];
      const f = p1 === p0 ? 0 : (x - p0) / (p1 - p0);
      return [0, 1, 2].map((k) => Math.round(c0[k] + (c1[k] - c0[k]) * f)) as Rgb;
    }
  }
  return stops[stops.length - 1][1];
}

export function cssGradient(stops: Stops): string {
  return `linear-gradient(to right, ${stops
    .map(([p, [r, g, b]]) => `rgb(${r} ${g} ${b}) ${Math.round(p * 1000) / 10}%`)
    .join(", ")})`;
}

const lutCache = new WeakMap<Stops, Uint8ClampedArray>();

/** RGBA table indexed by the server's 8-bit BT code: code 0 (NaN) is transparent. */
export function codeLut(stops: Stops): Uint8ClampedArray {
  const hit = lutCache.get(stops);
  if (hit) return hit;
  const lut = new Uint8ClampedArray(256 * 4);
  for (let code = 1; code < 256; code++) {
    const [r, g, b] = sample(stops, (code - 1) / 254);
    lut.set([r, g, b, 255], code * 4);
  }
  lutCache.set(stops, lut);
  return lut;
}

const errorLutCache = new WeakMap<Stops, Uint8ClampedArray>();

function errorLut(stops: Stops): Uint8ClampedArray {
  const hit = errorLutCache.get(stops);
  if (hit) return hit;
  const lut = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const [r, g, b] = sample(stops, i / 255);
    lut.set([r, g, b, 255], i * 4);
  }
  errorLutCache.set(stops, lut);
  return lut;
}


export type BtCodes = {
  codes: Uint8Array;
  width: number;
  height: number;
  vmin: number;
  vmax: number;
  nanCode: number;
};

export function decodeBtArray(a: {
  u8_b64: string;
  width: number;
  height: number;
  vmin_k: number;
  vmax_k: number;
  nan_code: number;
}): BtCodes | null {
  try {
    const bin = atob(a.u8_b64);
    if (bin.length !== a.width * a.height) return null;
    const codes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) codes[i] = bin.charCodeAt(i);
    return { codes, width: a.width, height: a.height, vmin: a.vmin_k, vmax: a.vmax_k, nanCode: a.nan_code };
  } catch {
    return null;
  }
}

/** Kelvin at a pixel, NaN for off-disk. One code step is (vmax - vmin) / 254, about 0.59 K. */
export function kelvinAt(a: BtCodes, x: number, y: number): number {
  const code = a.codes[y * a.width + x];
  if (code === undefined || code === a.nanCode) return NaN;
  return a.vmin + ((code - 1) / 254) * (a.vmax - a.vmin);
}

export function quantumK(a: BtCodes): number {
  return (a.vmax - a.vmin) / 254;
}

/** Colour the codes through a LUT into an ImageData the size of the array. */
export function paintCodes(a: BtCodes, stops: Stops): ImageData {
  const lut = codeLut(stops);
  const img = new ImageData(a.width, a.height);
  const out = img.data;
  const n = a.width * a.height;
  for (let i = 0; i < n; i++) {
    const c = a.codes[i];
    const o = i * 4;
    const l = c === a.nanCode ? 0 : c * 4;
    out[o] = lut[l];
    out[o + 1] = lut[l + 1];
    out[o + 2] = lut[l + 2];
    out[o + 3] = lut[l + 3];
  }
  return img;
}

/** |a - b| in kelvin through the server error map; NaN where either is off-disk. */
export function paintAbsDiff(a: BtCodes, b: BtCodes, stops: Stops, range: [number, number]): ImageData {
  const lut = errorLut(stops);
  const [lo, hi] = range;
  const img = new ImageData(a.width, a.height);
  const out = img.data;
  const scale = (a.vmax - a.vmin) / 254;
  const n = a.width * a.height;
  for (let i = 0; i < n; i++) {
    const ca = a.codes[i];
    const cb = b.codes[i];
    if (ca === a.nanCode || cb === b.nanCode || cb === undefined) continue; // alpha stays 0
    const d = Math.abs(ca - cb) * scale;
    const l = Math.round(Math.min(1, Math.max(0, (d - lo) / (hi - lo || 1))) * 255) * 4;
    const o = i * 4;
    out[o] = lut[l];
    out[o + 1] = lut[l + 1];
    out[o + 2] = lut[l + 2];
    out[o + 3] = 255;
  }
  return img;
}


export function kelvinToCelsius(k: number): number {
  return k - 273.15;
}
