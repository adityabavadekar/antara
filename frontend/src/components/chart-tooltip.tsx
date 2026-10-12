/** Value box over an SVG chart; `x`/`y` are in the chart's viewBox units. */
export function ChartTooltip({
  x,
  y,
  width,
  height,
  title,
  rows,
}: {
  x: number;
  y: number;
  width: number;
  height: number;
  title: string;
  rows: { label: string; value: string; swatch?: string }[];
}) {
  const left = (x / width) * 100;
  const top = (y / height) * 100;
  return (
    <div
      role="presentation"
      className="pointer-events-none absolute z-10 min-w-36 rounded-md border bg-popover/95 px-2.5 py-1.5 text-xs shadow-md"
      style={{
        left: `${left}%`,
        top: `${top}%`,
        transform: `translate(${left > 55 ? "calc(-100% - 10px)" : "10px"}, -50%)`,
      }}
    >
      <p className="mb-1 font-medium">{title}</p>
      {rows.map((r) => (
        <p key={r.label} className="flex items-center justify-between gap-3">
          <span className="flex items-center gap-1.5 text-muted-foreground">
            {r.swatch ? <span aria-hidden className={`inline-block size-2 rounded-sm ${r.swatch}`} /> : null}
            {r.label}
          </span>
          <span className="tabular">{r.value}</span>
        </p>
      ))}
    </div>
  );
}
