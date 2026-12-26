// A searchable time zone picker built on the browser's own IANA data (Intl), with no extra dependency.
import { useEffect, useRef, useState } from "react";

import { classNames, currentName, isValidZone } from "../lib/utils";

interface Zone {
  id: string;
  offset: string;
  /** Minutes east of UTC right now, so daylight saving is reflected and the list sorts by offset. */
  minutes: number;
  city: string;
  region: string;
  /** The zone's everyday name, such as "India Standard Time"; it often names the country. */
  name: string;
}

function describe(id: string, now: Date): Zone {
  const part = (timeZoneName: "longOffset" | "longGeneric") =>
    new Intl.DateTimeFormat("en", { timeZone: id, timeZoneName }).formatToParts(now).find((p) => p.type === "timeZoneName")?.value ?? "";
  const gmt = part("longOffset"); // "GMT+05:30", or "GMT" at zero
  const match = /GMT([+-])(\d{2}):(\d{2})/.exec(gmt);
  const minutes = match ? (match[1] === "-" ? -1 : 1) * (Number(match[2]) * 60 + Number(match[3])) : 0;
  const pieces = id.split("/");
  return {
    id,
    offset: match ? `UTC${match[1]}${match[2]}:${match[3]}` : "UTC+00:00",
    minutes,
    city: (pieces.at(-1) ?? id).replace(/_/g, " "),
    region: pieces.length > 1 ? pieces.slice(0, -1).join(" / ").replace(/_/g, " ") : "",
    name: id === "UTC" ? "Coordinated Universal Time" : part("longGeneric"),
  };
}

/** Every zone the browser knows, under current IANA names, plus UTC and the saved value. */
function loadZones(keep: string): Zone[] {
  const known = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  const ids = new Set(known.map(currentName));
  ids.add("UTC");
  // A saved legacy name stays listed as itself, so existing settings keep their exact value.
  if (keep && isValidZone(keep)) ids.add(keep);
  const now = new Date();
  return [...ids].map((id) => describe(id, now)).sort((a, b) => a.minutes - b.minutes || a.id.localeCompare(b.id));
}

function zoneLabel(zone: Zone): string {
  return `(${zone.offset}) ${zone.city}${zone.region ? `, ${zone.region}` : ""}${zone.name && zone.id !== "UTC" ? ` · ${zone.name}` : ""}`;
}

/**
 * A combobox: type to filter by city, zone id or name; arrows and Enter choose; Escape closes.
 * The value only changes to a listed zone, so free text can never be submitted.
 */
export function TimezoneSelect({
  id,
  value,
  onChange,
  invalid = false,
}: {
  id: string;
  value: string;
  onChange: (zone: string) => void;
  invalid?: boolean;
}) {
  const [zones] = useState(() => loadZones(value));
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const list = useRef<HTMLUListElement>(null);
  const selected = zones.find((z) => z.id === value);
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  // Matches whole words first, so "india" lists India Standard Time before Indiana.
  const shown = terms.length
    ? zones
        .map((z) => {
          const text = `${z.id} ${z.city} ${z.region} ${z.name} ${z.offset}`.toLowerCase().replace(/[_/]/g, " ");
          const words = new Set(text.split(/[\s,()·]+/));
          return { z, hit: terms.every((t) => text.includes(t)), exact: terms.filter((t) => words.has(t)).length };
        })
        .filter((m) => m.hit)
        .sort((a, b) => b.exact - a.exact)
        .map((m) => m.z)
    : zones;
  const listId = `${id}-zones`;

  useEffect(() => {
    if (open) list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  const openList = () => {
    setQuery("");
    setActive(Math.max(0, zones.findIndex((z) => z.id === value)));
    setOpen(true);
  };
  const choose = (zone: Zone | undefined) => {
    if (zone) onChange(zone.id);
    setOpen(false);
  };
  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp" || event.key === "Enter") {
        event.preventDefault();
        openList();
      }
      return;
    }
    const last = shown.length - 1;
    const moves: Record<string, number> = {
      ArrowDown: Math.min(active + 1, last),
      ArrowUp: Math.max(active - 1, 0),
      PageDown: Math.min(active + 10, last),
      PageUp: Math.max(active - 10, 0),
      Home: 0,
      End: last,
    };
    if (event.key in moves) {
      event.preventDefault();
      setActive(moves[event.key] ?? 0);
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(shown[active]);
    } else if (event.key === "Escape") {
      // Closes the list only; a surrounding dialog stays open.
      event.stopPropagation();
      event.nativeEvent.stopImmediatePropagation();
      setOpen(false);
    }
  };

  return (
    <div className="relative">
      <input
        id={id}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && shown[active] ? `${listId}-${active}` : undefined}
        aria-invalid={invalid || undefined}
        autoComplete="off"
        spellCheck={false}
        value={open ? query : selected ? zoneLabel(selected) : value}
        placeholder={selected ? zoneLabel(selected) : "Search by city, country or zone"}
        onFocus={openList}
        onClick={() => !open && openList()}
        onBlur={() => setOpen(false)}
        onChange={(e) => {
          setQuery(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onKeyDown={onKeyDown}
        className={classNames(
          "block w-full truncate rounded-md border bg-surface px-3 py-2 text-sm text-fg shadow-xs placeholder:text-fg-4 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none",
          invalid ? "border-red-400" : "border-line-strong",
        )}
      />
      {open && (
        <ul
          ref={list}
          id={listId}
          role="listbox"
          aria-label="Time zones"
          className="animate-pop absolute z-50 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-line bg-surface p-1 shadow-lg"
        >
          {shown.length === 0 && <li className="px-2.5 py-2 text-sm text-fg-3">No time zone matches “{query}”.</li>}
          {shown.map((zone, index) => (
            <li
              key={zone.id}
              id={`${listId}-${index}`}
              data-index={index}
              role="option"
              aria-selected={zone.id === value}
              // Keeps focus in the input, so the blur does not close the list before the click lands.
              onMouseDown={(e) => e.preventDefault()}
              onMouseEnter={() => setActive(index)}
              onClick={() => choose(zone)}
              className={classNames(
                "flex cursor-pointer items-baseline gap-2 rounded-md px-2.5 py-1.5 text-sm",
                index === active ? "bg-muted text-fg" : "text-fg-2",
                zone.id === value && "font-medium text-accent",
              )}
            >
              <span className="w-[5.5rem] shrink-0 font-mono text-xs text-fg-3 tabular-nums">{zone.offset}</span>
              <span className="min-w-0 flex-1 truncate">
                {zone.city}
                {zone.region && <span className="text-fg-3">, {zone.region}</span>}
                {zone.name && zone.id !== "UTC" && <span className="text-fg-3"> · {zone.name}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
