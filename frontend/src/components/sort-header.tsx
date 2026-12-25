"use client";

/** A sortable table header cell. Clicking sorts by this column; the active column shows a
 *  triangle that flips between descending (▼) and ascending (▲) with a small animation. */
export function SortHeader({
  label,
  active,
  direction,
  onSort,
  align = "right",
}: {
  label: string;
  active: boolean;
  direction: "asc" | "desc";
  onSort: () => void;
  align?: "left" | "right";
}) {
  return (
    <th
      aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : undefined}
      className={`py-2 px-2 font-medium ${align === "right" ? "text-right" : "text-left"}`}
    >
      <button
        onClick={onSort}
        className={`inline-flex items-center gap-1 transition-colors ${
          active ? "text-brand" : "text-muted-foreground hover:text-foreground"
        }`}
      >
        <span>{label}</span>
        {/* Reserve space always (opacity toggle) so headers don't jump when selection changes. */}
        <span
          aria-hidden="true"
          className={`text-[9px] leading-none transition-all duration-200 ${
            active ? "opacity-100" : "opacity-0"
          } ${active && direction === "asc" ? "rotate-180" : "rotate-0"}`}
        >
          ▼
        </span>
      </button>
    </th>
  );
}
