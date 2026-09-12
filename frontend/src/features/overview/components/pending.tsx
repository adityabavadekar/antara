import { PageHeader } from "@/components/layout/page-header";

/** Placeholder for a route whose backing endpoint or metric does not exist yet.
 *  States what is missing, so an empty screen is not mistaken for a failure. */
export function Pending({
  title,
  description,
  needs,
}: {
  title: string;
  description: string;
  needs: string;
}) {
  return (
    <>
      <PageHeader title={title} description={description} />
      <div className="p-6">
        <p className="border border-rule bg-surface p-4 text-sm text-ink-muted">
          Not built yet. Needs {needs}.
        </p>
      </div>
    </>
  );
}
