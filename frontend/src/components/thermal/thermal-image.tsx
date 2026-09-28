import type { ThermalImage as Img } from "@/lib/api";
import { cn } from "@/lib/utils";

/** A server-rendered frame. NaN pixels are transparent, so the page ground shows through. */
export function ThermalImage({
  image,
  alt,
  className,
}: {
  image: Img;
  alt: string;
  className?: string;
}) {
  return (
    // Data URIs gain nothing from next/image optimisation.
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={`data:image/png;base64,${image.png_b64}`}
      width={image.width}
      height={image.height}
      alt={alt}
      draggable={false}
      className={cn("block h-auto w-full bg-page", className)}
    />
  );
}
