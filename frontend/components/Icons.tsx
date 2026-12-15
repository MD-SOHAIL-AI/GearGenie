/** Small stroke icons, drawn inline so the app works offline on the shop floor. */
const paths = {
  log: "M6 3h9l4 4v14H6z M14 3v5h5 M9 13h7 M9 17h5",
  quality: "M4 20V10 M10 20V4 M16 20v-7 M21 20H3",
  manual: "M4 4h6a3 3 0 013 3v13a2 2 0 00-2-2H4z M20 4h-6a3 3 0 00-3 3v13a2 2 0 012-2h7z",
  users: "M9 11a4 4 0 100-8 4 4 0 000 8z M2 21a7 7 0 0114 0 M17 11a3 3 0 100-6 M22 20a5 5 0 00-5-5",
  camera: "M3 8h4l2-3h6l2 3h4v12H3z M12 17a4 4 0 100-8 4 4 0 000 8z",
  page: "M6 3h9l4 4v14H6z M14 3v5h5",
  warning: "M12 3l10 18H2z M12 10v5 M12 18h.01",
  check: "M5 12l5 5 9-10",
  info: "M12 22a10 10 0 100-20 10 10 0 000 20z M12 11v6 M12 7h.01",
  x: "M6 6l12 12 M18 6L6 18",
  plus: "M12 5v14 M5 12h14",
  search: "M11 18a7 7 0 100-14 7 7 0 000 14z M21 21l-5-5",
  wrench: "M14.7 6.3a4 4 0 015 5l-2 .7-8.9 8.9a2 2 0 01-2.8-2.8l8.9-8.9z",
  out: "M15 4h4v16h-4 M10 8l-4 4 4 4 M6 12h10",
  compose: "M12 20h9 M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z",
  sidebar: "M3 4h18v16H3z M9 4v16",
  menu: "M4 6h16 M4 12h16 M4 18h16",
  more: "M5 12h.01 M12 12h.01 M19 12h.01",
  pencil: "M4 20h4L19 9l-4-4L4 16z M13 7l4 4",
  trash: "M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13",
  copy: "M9 9h11v11H9z M5 15H4V4h11v1",
  speaker: "M4 9v6h4l5 4V5L8 9z M17 9a4 4 0 010 6 M20 6a8 8 0 010 12",
  up: "M7 10v11H3V10z M7 10l4-7a2 2 0 013 2l-1 5h6a2 2 0 012 2l-2 7a2 2 0 01-2 2H7",
  down: "M17 14V3h4v11z M17 14l-4 7a2 2 0 01-3-2l1-5H5a2 2 0 01-2-2l2-7a2 2 0 012-2h10",
  refresh: "M20 11a8 8 0 10-2.3 5.7 M20 4v7h-7",
  mic: "M12 15a3 3 0 003-3V6a3 3 0 00-6 0v6a3 3 0 003 3z M5 11a7 7 0 0014 0 M12 18v3",
  stop: "M7 7h10v10H7z",
  arrowUp: "M12 19V5 M5 12l7-7 7 7",
  chevronDown: "M6 9l6 6 6-6",
  chevronLeft: "M15 6l-6 6 6 6",
  chevronRight: "M9 6l6 6-6 6",
  sun: "M12 17a5 5 0 100-10 5 5 0 000 10z M12 1v2 M12 21v2 M4.2 4.2l1.4 1.4 M18.4 18.4l1.4 1.4 M1 12h2 M21 12h2 M4.2 19.8l1.4-1.4 M18.4 5.6l1.4-1.4",
  moon: "M21 13A9 9 0 1111 3a7 7 0 0010 10z",
  monitor: "M3 4h18v12H3z M8 20h8 M12 16v4",
  external: "M14 4h6v6 M20 4l-9 9 M18 14v6H4V6h6",
  machine: "M4 7h16v10H4z M8 7V4h8v3 M8 12h.01 M12 12h4",
};

export type IconName = keyof typeof paths;

export default function Icon({ name, label, size }: { name: IconName; label?: string; size?: number }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
      strokeLinecap="round" strokeLinejoin="round" role={label ? "img" : undefined}
      aria-label={label} aria-hidden={label ? undefined : true}
      style={size ? { width: size, height: size } : undefined}>
      <path d={paths[name]} />
    </svg>
  );
}
