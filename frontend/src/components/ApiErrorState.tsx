"use client";

export default function ApiErrorState({
  title = "Data unavailable",
  message = "The PitchAtlas API is offline or returned an error.",
  onRetry,
}: {
  title?: string;
  message?: string;
  onRetry?: () => void;
}) {
  return (
    <div role="alert" className="rounded-xl border border-border-subtle bg-elevated p-6">
      <h3 className="font-display text-lg font-semibold text-text-primary">{title}</h3>
      <p className="mt-2 text-sm text-text-secondary">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-4 rounded-md border border-border-strong bg-surface px-4 py-2 text-sm font-semibold text-text-primary transition-colors hover:border-accent-emerald hover:text-accent-emerald"
        >
          Retry
        </button>
      )}
    </div>
  );
}
