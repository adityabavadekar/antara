import Link from "next/link";
export default function Page() {
  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Recorded demo</h1>
      <p className="my-3">No sign-in required.</p>
      <Link className="underline" href="/">
        Open overview
      </Link>
    </div>
  );
}
