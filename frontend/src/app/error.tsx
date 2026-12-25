"use client";

import { useEffect } from "react";
import Link from "next/link";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    // Log only sanitized error message/digest, never sensitive state
    console.error("SayVia UI boundary caught an error", error.digest ?? error.name);
  }, [error]);

  return (
    <main className="min-h-[60vh] flex items-center justify-center px-6 py-16">
      <div className="max-w-md w-full rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4 text-center">
        <h1 className="text-lg font-bold text-slate-900">Something went wrong</h1>
        <p className="text-sm text-slate-600">
          SayVia encountered an unexpected issue while loading this view. No patient or clinical data was altered.
        </p>
        <div className="flex items-center justify-center gap-3 pt-2">
          <button
            type="button"
            onClick={() => reset()}
            className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0B476E]"
          >
            Try again
          </button>
          <Link
            href="/"
            className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Return home
          </Link>
        </div>
      </div>
    </main>
  );
}
