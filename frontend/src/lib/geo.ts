/** Pixel to latitude/longitude on a nominal geostationary grid; mirrors serving/geo.py. */

export type Projection = {
  sub_lon_deg: number;
  step_rad: number;
  x0_rad: number;
  y0_rad: number;
  h_m: number;
  r_eq_m: number;
  r_pol_m: number;
};

export type LatLon = [number, number];

export type CropGeo = {
  projection: Projection;
  places?: import("@/components/thermal/places").Places | null;
  crop_origin: [number, number];
  centre: LatLon | null;
  corners: Record<"nw" | "ne" | "sw" | "se", LatLon | null>;
  nominal: boolean;
};

/** `row`, `col` on the full frame grid; null off the Earth's disk. */
export function latLon(p: Projection, row: number, col: number): LatLon | null {
  const x = p.x0_rad + col * p.step_rad;
  const y = p.y0_rad - row * p.step_rad;
  const req2 = p.r_eq_m ** 2;
  const rpol2 = p.r_pol_m ** 2;
  const a = Math.sin(x) ** 2 + Math.cos(x) ** 2 * (Math.cos(y) ** 2 + (req2 / rpol2) * Math.sin(y) ** 2);
  const b = -2 * p.h_m * Math.cos(x) * Math.cos(y);
  const c = p.h_m ** 2 - req2;
  const disc = b * b - 4 * a * c;
  if (disc < 0) return null;
  const rs = (-b - Math.sqrt(disc)) / (2 * a);
  const sx = rs * Math.cos(x) * Math.cos(y);
  const sy = -rs * Math.sin(x);
  const sz = rs * Math.cos(x) * Math.sin(y);
  const lat = (Math.atan(((req2 / rpol2) * sz) / Math.hypot(p.h_m - sx, sy)) * 180) / Math.PI;
  const lon = p.sub_lon_deg - (Math.atan(sy / (p.h_m - sx)) * 180) / Math.PI;
  return [lat, ((lon + 540) % 360) - 180];
}

export function fmtLatLon(ll: LatLon | null | undefined, digits = 2): string {
  if (!ll) return "off disk";
  const [lat, lon] = ll;
  return `${Math.abs(lat).toFixed(digits)}°${lat >= 0 ? "N" : "S"} ${Math.abs(lon).toFixed(digits)}°${lon >= 0 ? "E" : "W"}`;
}
