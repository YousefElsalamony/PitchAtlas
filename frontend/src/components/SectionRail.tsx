import Link from "next/link";

export default function SectionRail({ items }: { items: { href: string; label: string }[] }) {
  return (
    <nav
      aria-label="Section navigation"
      className="w-full shrink-0 border-b border-border-subtle pb-3 text-sm md:w-48 md:border-b-0 md:border-r md:pb-0 md:pr-4"
    >
      <ul className="space-y-1">
        {items.map((it) => (
          <li key={it.href}>
            <Link
              href={it.href}
              className="block rounded-md px-2 py-1 text-text-secondary transition-colors hover:bg-elevated hover:text-text-primary"
            >
              {it.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
