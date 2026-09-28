import {
  BT_MAX_K,
  BT_MIN_K,
  ERR_MAX_K,
  ERROR_GRADIENT,
  SSIM_GRADIENT,
  btGradient,
  kelvinToCelsius,
  type ColormapName,
} from "@/components/thermal/colormap";

const BT_TICKS = [180, 210, 240, 273.15, 300, 330];
const ERR_TICKS = [0, 5, 10, 15];
const SSIM_TICKS = [0, 0.25, 0.5, 0.75, 1];

/** Physical regimes along the BT axis, so a colour reads as a cloud type. */
const BT_ZONES: { from: number; to: number; label: string }[] = [
  { from: 180, to: 210, label: "Severe cores" },
  { from: 210, to: 240, label: "Deep convection, cirrus" },
  { from: 240, to: 273.15, label: "Mid / low cloud" },
  { from: 273.15, to: 330, label: "Ocean, land surface" },
];

/** Legend bar for a colormap. Gradients are allowed here only: they encode data, they are
 *  not decoration. */
export function ColormapLegend({
  kind,
  colormap = "thermal",
  vmin,
  vmax,
}: {
  kind: "bt" | "error" | "ssim";
  colormap?: ColormapName;
  vmin?: number;
  vmax?: number;
}) {
  const lo = kind === "ssim" ? 0 : (vmin ?? (kind === "bt" ? BT_MIN_K : 0));
  const hi = kind === "ssim" ? 1 : (vmax ?? (kind === "bt" ? BT_MAX_K : ERR_MAX_K));
  const unit = kind === "ssim" ? "" : " K";
  const pos = (k: number) => `${((k - lo) / (hi - lo || 1)) * 100}%`;
  const title =
    kind === "bt" ? "Brightness temperature" : kind === "ssim" ? "Local SSIM, T̂1 against T1" : "Absolute error |T̂1 − T1|";
  const ends =
    kind === "bt"
      ? ["coldest cloud tops", "warm surface"]
      : kind === "ssim"
        ? ["no structural match, bright", "identical structure, dark"]
        : ["exact", "15 K or more"];
  const ticks = (kind === "bt" ? BT_TICKS : kind === "ssim" ? SSIM_TICKS : ERR_TICKS).filter((t) => t >= lo && t <= hi);
  const gradient = kind === "bt" ? btGradient(colormap) : kind === "ssim" ? SSIM_GRADIENT : ERROR_GRADIENT;

  return (
    <figure className="min-w-0 text-xs text-ink-muted">
      <figcaption className="mb-1 text-ink">{title}</figcaption>
      <div
        role="img"
        aria-label={`${title} colour scale from ${lo}${unit} (${ends[0]}) to ${hi}${unit} (${ends[1]})`}
        className="h-3 w-full border border-rule"
        style={{ background: gradient }}
      />
      <div aria-hidden className="relative mt-1 h-7 tabular">
        {ticks.map((t, i) => (
          <span
            key={t}
            className="absolute top-0 flex flex-col text-xs leading-tight whitespace-nowrap"
            style={{
              left: pos(t),
              transform: i === 0 ? "none" : i === ticks.length - 1 ? "translateX(-100%)" : "translateX(-50%)",
              alignItems: i === 0 ? "flex-start" : i === ticks.length - 1 ? "flex-end" : "center",
            }}
          >
            <span className="text-ink">{kind === "ssim" ? t.toFixed(2) : `${Math.round(t)} K`}</span>
            {kind === "bt" ? (
              <span className={i % 2 ? "hidden sm:inline" : undefined}>
                {Math.round(kelvinToCelsius(t))}°C
              </span>
            ) : null}
          </span>
        ))}
      </div>
      {kind === "bt" ? (
        <div aria-hidden className="relative mt-1 hidden h-4 border-t border-rule sm:block">
          {BT_ZONES.filter((z) => z.from >= lo && z.to <= hi).map((z) => (
            <span
              key={z.label}
              className="absolute top-0.5 truncate text-center text-xs"
              style={{ left: pos(z.from), width: `calc(${pos(z.to)} - ${pos(z.from)})` }}
            >
              {z.label}
            </span>
          ))}
        </div>
      ) : null}
    </figure>
  );
}
