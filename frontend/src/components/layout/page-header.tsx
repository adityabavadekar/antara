export function PageHeader({ actions }: { title?: string; description?: string; actions?: React.ReactNode }) {
  if (!actions) return null;
  return (
    <div className="flex flex-wrap items-center justify-end gap-2 px-4 pt-4 sm:px-6 print-hidden">{actions}</div>
  );
}
