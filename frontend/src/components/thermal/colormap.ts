/** Thermal-infrared colormaps, shared by the server-matching legends and the client canvas.
 *
 *  Every map is a 256-entry lookup table interpolated from a few control points, the same way
 *  the server builds its LUTs (src/antara/serving/render.py). `thermal` copies the server's
 *  `_THERMAL_POINTS` exactly, so a canvas rendered here looks like the server PNG; keep the
 *  stops in sync if the server changes.
 *
 *  Orientation: every BT map follows the meteorological IR convention, cold cloud tops at the
 *  bright / "hot" end of the ramp and warm surfaces at the dark end. So inferno, viridis and
 *  grayscale run reversed over 180 -> 330 K (grayscale is the classic inverted IR image, cold
 *  white), and turbo puts the coldest tops in red. */

export const BT_MIN_K = 180;
export const BT_MAX_K = 330;
export const ERR_MIN_K = 0;
export const ERR_MAX_K = 15;

type Rgb = [number, number, number];
type Stops = readonly (readonly [number, Rgb])[];

export type ColormapName = "thermal" | "inferno" | "turbo" | "viridis" | "grayscale";

export const COLORMAPS: { value: ColormapName; label: string }[] = [
  { value: "thermal", label: "Thermal (server default)" },
  { value: "inferno", label: "Inferno" },
  { value: "turbo", label: "Turbo" },
  { value: "viridis", label: "Viridis" },
  { value: "grayscale", label: "Grayscale (inverted IR)" },
];

/** Stops over normalised temperature: 0 = BT_MIN_K (coldest), 1 = BT_MAX_K (warmest). */
const BT_STOPS: Record<ColormapName, Stops> = {
  // Server `_THERMAL_POINTS`, position 0 is the cold end.
  thermal: [
    [0.0, [30, 50, 190]],
    [0.1, [70, 200, 255]],
    [0.2, [255, 255, 255]],
    [0.35, [255, 225, 110]],
    [0.5, [250, 145, 35]],
    [0.65, [190, 55, 20]],
    [0.8, [95, 20, 15]],
    [1.0, [8, 4, 4]],
  ],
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

/** Server `_ERROR_POINTS`, 0 K (left) to 15 K (right): inferno-like, zero error near black. */
const ERROR_STOPS: Stops = [
  [0.0, [0, 0, 4]],
  [0.25, [80, 18, 123]],
  [0.5, [182, 54, 121]],
  [0.75, [251, 136, 97]],
  [1.0, [252, 253, 191]],
];

function reverse(stops: Stops): Stops {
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

function cssGradient(stops: Stops): string {
  return `linear-gradient(to right, ${stops
    .map(([p, [r, g, b]]) => `rgb(${r} ${g} ${b}) ${Math.round(p * 1000) / 10}%`)
    .join(", ")})`;
}

/** Legend gradient for a BT colormap, 180 K on the left. */
export function btGradient(name: ColormapName = "thermal"): string {
  return cssGradient(BT_STOPS[name]);
}

export const BT_GRADIENT = btGradient("thermal");
export const ERROR_GRADIENT = cssGradient(ERROR_STOPS);
/** SSIM map legend: 0 (poor structural match) bright, 1 dark, the error ramp reversed. */
export const SSIM_GRADIENT = cssGradient(reverse(ERROR_STOPS));

const lutCache = new Map<ColormapName, Uint8ClampedArray>();

/** RGBA table indexed directly by the server's 8-bit BT code: code 0 (NaN, off-disk) is
 *  transparent; codes 1..255 span BT_MIN_K..BT_MAX_K. */
export function codeLut(name: ColormapName): Uint8ClampedArray {
  const hit = lutCache.get(name);
  if (hit) return hit;
  const lut = new Uint8ClampedArray(256 * 4);
  for (let code = 1; code < 256; code++) {
    const [r, g, b] = sample(BT_STOPS[name], (code - 1) / 254);
    lut.set([r, g, b, 255], code * 4);
  }
  lutCache.set(name, lut);
  return lut;
}

let errorLut: Uint8ClampedArray | null = null;

/** RGBA table over 0..ERR_MAX_K in 256 steps. */
function getErrorLut(): Uint8ClampedArray {
  if (errorLut) return errorLut;
  errorLut = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const [r, g, b] = sample(ERROR_STOPS, i / 255);
    errorLut.set([r, g, b, 255], i * 4);
  }
  return errorLut;
}

// ---------------------------------------------------------------------------
// 8-bit BT arrays from POST /v1/interpolate/indexed with include_arrays
// ---------------------------------------------------------------------------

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
export function paintCodes(a: BtCodes, name: ColormapName): ImageData {
  const lut = codeLut(name);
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

/** |a - b| in kelvin through the server error map (0..15 K); NaN where either is off-disk. */
export function paintAbsDiff(a: BtCodes, b: BtCodes): ImageData {
  const lut = getErrorLut();
  const img = new ImageData(a.width, a.height);
  const out = img.data;
  const scale = (a.vmax - a.vmin) / 254;
  const n = a.width * a.height;
  for (let i = 0; i < n; i++) {
    const ca = a.codes[i];
    const cb = b.codes[i];
    if (ca === a.nanCode || cb === b.nanCode || cb === undefined) continue; // alpha stays 0
    const d = Math.abs(ca - cb) * scale;
    const l = Math.round(Math.min(1, d / ERR_MAX_K) * 255) * 4;
    const o = i * 4;
    out[o] = lut[l];
    out[o + 1] = lut[l + 1];
    out[o + 2] = lut[l + 2];
    out[o + 3] = 255;
  }
  return img;
}

// ---------------------------------------------------------------------------
// Reading a temperature
// ---------------------------------------------------------------------------

export function kelvinToCelsius(k: number): number {
  return k - 273.15;
}

/** Rough cloud-top / surface class from 10.8 um brightness temperature alone. Indicative
 *  only: a single IR channel cannot separate thin cirrus from mid cloud reliably. */
export function classifyTemperature(k: number): string {
  if (!Number.isFinite(k) || k < 150) return "Space / Off-Disk";
  if (k < 210) return "Overshooting top / severe core";
  if (k < 225) return "Deep convective cloud";
  if (k < 240) return "High cirrus cloud";
  if (k < 260) return "Mid-level cloud";
  if (k < 273.15) return "Low stratiform, sub-freezing";
  if (k < 295) return "Ocean / marine boundary layer";
  return "Warm land surface";
}
