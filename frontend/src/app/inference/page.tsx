import { Pending } from "@/features/overview/components/pending";

export default function Page() {
  return <Pending title="Inference" description="Interpolate a frame pair and inspect the result" needs="POST /interpolate" />;
}
