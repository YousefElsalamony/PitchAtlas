"use client";

export function OpenAuditButton({
  className = "",
  label = "Inspect Audit Trail",
}: {
  className?: string;
  label?: string;
}) {
  return (
    <button
      type="button"
      onClick={() => window.dispatchEvent(new Event("pitchatlas:open-audit"))}
      className={className}
    >
      {label}
    </button>
  );
}

export function OpenCommandButton({
  className = "",
  label = "Search everything",
}: {
  className?: string;
  label?: string;
}) {
  return (
    <button
      type="button"
      onClick={() => window.dispatchEvent(new Event("pitchatlas:open-command"))}
      className={className}
    >
      <span>{label}</span>
      <kbd className="rounded border border-current/25 px-1.5 py-0.5 font-mono text-[10px] opacity-80">
        Ctrl K
      </kbd>
    </button>
  );
}