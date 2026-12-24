"use client";

import { type ReactNode, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, Search } from "lucide-react";

export interface DataTableColumn<T> {
  key: string;
  header: string;
  align?: "left" | "right" | "center";
  sortable?: boolean;
  sortValue?: (row: T) => string | number;
  render: (row: T) => ReactNode;
  className?: string;
}

export interface DataTableProps<T> {
  rows: T[];
  columns: DataTableColumn<T>[];
  rowKey: (row: T, index: number) => string;
  caption?: string;
  searchPlaceholder?: string;
  searchableText?: (row: T) => string;
  toolbarExtra?: ReactNode;
  emptyMessage?: string;
  dense?: boolean;
}

export function DataTable<T>({
  rows,
  columns,
  rowKey,
  caption,
  searchPlaceholder = "Filter records...",
  searchableText,
  toolbarExtra,
  emptyMessage = "No matching records found.",
  dense = false,
}: DataTableProps<T>) {
  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");

  const filteredRows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const base =
      q && searchableText
        ? rows.filter((r) => searchableText(r).toLowerCase().includes(q))
        : rows;
    if (!sortKey) return base;
    const col = columns.find((c) => c.key === sortKey);
    if (!col?.sortValue) return base;
    const getVal = col.sortValue;
    return [...base].sort((a, b) => {
      const av = getVal(a);
      const bv = getVal(b);
      if (av < bv) return sortDir === "asc" ? -1 : 1;
      if (av > bv) return sortDir === "asc" ? 1 : -1;
      return 0;
    });
  }, [rows, query, searchableText, sortKey, sortDir, columns]);

  const toggleSort = (key: string) => {
    if (sortKey === key) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir("asc");
    }
  };

  return (
    <div className="rounded-2xl border border-[#dce4ee] bg-white shadow-xs overflow-hidden">
      {(searchableText || toolbarExtra) && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#dce4ee] bg-[#f5f8fc] px-4 py-2.5">
          {searchableText ? (
            <div className="relative flex-1 min-w-[200px] max-w-sm">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={searchPlaceholder}
                aria-label={searchPlaceholder}
                className="w-full rounded-lg border border-[#dce4ee] bg-white py-1.5 pl-8 pr-3 text-xs text-[#101e32] placeholder:text-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2157a8]"
              />
            </div>
          ) : (
            <div />
          )}
          {toolbarExtra && <div className="flex flex-wrap items-center gap-2">{toolbarExtra}</div>}
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          {caption && <caption className="sr-only">{caption}</caption>}
          <thead className="sticky top-0 z-10 bg-[#f5f8fc] text-[11px] font-semibold uppercase tracking-wider text-[#334155] border-b border-[#dce4ee]">
            <tr>
              {columns.map((col) => {
                const isSorted = sortKey === col.key;
                const ariaSort = col.sortable
                  ? isSorted
                    ? sortDir === "asc"
                      ? "ascending"
                      : "descending"
                    : "none"
                  : undefined;
                const alignCls =
                  col.align === "right"
                    ? "text-right"
                    : col.align === "center"
                    ? "text-center"
                    : "text-left";
                return (
                  <th
                    key={col.key}
                    scope="col"
                    aria-sort={ariaSort}
                    className={`px-3.5 ${dense ? "py-2" : "py-2.5"} whitespace-nowrap ${alignCls} ${col.className ?? ""}`}
                  >
                    {col.sortable && col.sortValue ? (
                      <button
                        type="button"
                        onClick={() => toggleSort(col.key)}
                        className="inline-flex items-center gap-1 font-semibold hover:text-[#2157a8] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2157a8] rounded"
                      >
                        <span>{col.header}</span>
                        {isSorted ? (
                          sortDir === "asc" ? (
                            <ArrowUp className="h-3 w-3" aria-hidden="true" />
                          ) : (
                            <ArrowDown className="h-3 w-3" aria-hidden="true" />
                          )
                        ) : (
                          <ArrowUpDown className="h-3 w-3 opacity-45" aria-hidden="true" />
                        )}
                      </button>
                    ) : (
                      col.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-[#eef2f6] text-[#101e32]">
            {filteredRows.length === 0 ? (
              <tr>
                <td
                  colSpan={columns.length}
                  className="px-4 py-8 text-center text-xs text-[#526175]"
                >
                  {emptyMessage}
                </td>
              </tr>
            ) : (
              filteredRows.map((row, idx) => (
                <tr
                  key={rowKey(row, idx)}
                  className="hover:bg-[#f5f8fc]/70 transition-colors duration-150"
                >
                  {columns.map((col) => {
                    const alignCls =
                      col.align === "right"
                        ? "text-right tabular-nums"
                        : col.align === "center"
                        ? "text-center"
                        : "text-left";
                    return (
                      <td
                        key={col.key}
                        className={`px-3.5 ${dense ? "py-2" : "py-2.5"} ${alignCls} ${col.className ?? ""}`}
                      >
                        {col.render(row)}
                      </td>
                    );
                  })}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
