import { Pending } from "@/features/overview/components/pending";

export default function Page() {
  return <Pending title="Evaluation" description="Metrics per sensor, regime and gap duration" needs="the evaluation metrics endpoint" />;
}
