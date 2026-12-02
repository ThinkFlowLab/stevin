// The toolbar's icons: inline SVG on a 20-unit grid, drawn with the current colour, so that they need no
// font and no network and look the same in every browser. Every button that carries one also has a title and an
// aria-label; a long press on the tablet shows the title (client/app.js).

const svg = (body) => `<svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;

export const ICONS = {
  pen: svg('<path d="M4 16l1-4 8.5-8.5a1.4 1.4 0 0 1 2 0l1 1a1.4 1.4 0 0 1 0 2L8 15l-4 1z"/><path d="M12 5l3 3"/>'),
  eraser: svg('<path d="M8 16h8"/><path d="M3.5 12.5l7.8-7.8a1.5 1.5 0 0 1 2.1 0l2.9 2.9a1.5 1.5 0 0 1 0 2.1L10 16H7l-3.5-3.5z"/><path d="M7.5 8.5l4 4"/>'),
  lasso: svg('<ellipse cx="10" cy="8" rx="6.5" ry="4.2" stroke-dasharray="2.4 2"/><path d="M6 11.5c-.8 1.6-.2 3 1.2 3.4 1.2.3 1.6 1.2 1 2.1"/>'),
  // a rectangular lasso, and the shapes a drag makes
  marquee: svg('<rect x="3" y="4.5" width="14" height="11" rx=".5" stroke-dasharray="2.4 2"/>'),
  box: svg('<rect x="3.5" y="5" width="13" height="10" rx=".5"/>'),
  arrow: svg('<path d="M4 16L16 4"/><path d="M9.5 4H16v6.5"/>'),
  ellipse: svg('<circle cx="10" cy="10" r="6.5"/>'),
  line: svg('<path d="M4 16L16 4"/>'),
  undo: svg('<path d="M7 5L3.5 8.5 7 12"/><path d="M4 8.5h7.5a4.5 4.5 0 0 1 0 9H9"/>'),
  redo: svg('<path d="M13 5l3.5 3.5L13 12"/><path d="M16 8.5H8.5a4.5 4.5 0 0 0 0 9H11"/>'),
  voice: svg('<rect x="7" y="2.5" width="6" height="10" rx="3"/><path d="M4.5 10a5.5 5.5 0 0 0 11 0"/><path d="M10 15.5V18"/>'),
  width: svg('<path d="M3 5h14" stroke-width="1"/><path d="M3 10h14" stroke-width="2.2"/><path d="M3 15.5h14" stroke-width="3.6"/>'),
  prev: svg('<path d="M12.5 4.5L7 10l5.5 5.5"/>'),
  next: svg('<path d="M7.5 4.5L13 10l-5.5 5.5"/>'),
  newPage: svg('<path d="M5 2.5h6.5L15 6v11.5H5z"/><path d="M11.5 2.5V6H15"/><path d="M10 9v6M7 12h6"/>'),
  boards: svg('<rect x="3" y="3" width="6" height="6" rx="1"/><rect x="11" y="3" width="6" height="6" rx="1"/><rect x="3" y="11" width="6" height="6" rx="1"/><rect x="11" y="11" width="6" height="6" rx="1"/>'),
  trash: svg('<path d="M3.5 5.5h13"/><path d="M8 5.5V3.5h4v2"/><path d="M5 5.5l.8 11h8.4l.8-11"/><path d="M8.3 8.5v5.5M11.7 8.5v5.5"/>'),
  tutor: svg('<path d="M2.5 7.5 10 4l7.5 3.5L10 11z"/><path d="M5.5 9v4c1.2 1.2 2.8 1.8 4.5 1.8s3.3-.6 4.5-1.8V9"/><path d="M17.5 7.5v5"/>'),
  history: svg('<path d="M3.5 10a6.5 6.5 0 1 0 1.9-4.6"/><path d="M3 3.5v3h3"/><path d="M10 6.5V10l2.5 1.8"/>'),
  report: svg('<path d="M5 2.5h6.5L15 6v11.5H5z"/><path d="M11.5 2.5V6H15"/><path d="M7.5 9h5M7.5 11.5h5M7.5 14h3"/>'),
  export: svg('<path d="M10 3v9"/><path d="M6.5 8.5L10 12l3.5-3.5"/><path d="M4 13.5v3h12v-3"/>'),
  books: svg('<rect x="3" y="3.5" width="3.5" height="13" rx=".5"/><rect x="7.5" y="3.5" width="3.5" height="13" rx=".5"/><path d="M12.3 4.6l3.3-.9 2.6 12.3-3.3.8z"/>'),
  fit: svg('<path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4"/><rect x="7" y="7" width="6" height="6" rx="1"/>'),
  gear: svg('<path d="M17.20 7.56 L17.58 9.50 L15.79 10.38 L15.49 11.86 L16.81 13.37 L15.72 15.01 L13.82 14.36 L12.57 15.20 L12.44 17.20 L10.50 17.58 L9.62 15.79 L8.14 15.49 L6.63 16.81 L4.99 15.72 L5.64 13.82 L4.80 12.57 L2.80 12.44 L2.42 10.50 L4.21 9.62 L4.51 8.14 L3.19 6.63 L4.28 4.99 L6.18 5.64 L7.43 4.80 L7.56 2.80 L9.50 2.42 L10.38 4.21 L11.86 4.51 L13.37 3.19 L15.01 4.28 L14.36 6.18 L15.20 7.43z"/><circle cx="10" cy="10" r="2.4"/>'),
  text: svg('<path d="M4 4.5h12M10 4.5V16.5M7.5 16.5h5"/>'),
  chat: svg('<path d="M3.5 4.5h13v8.5H9l-3.5 3v-3h-2z"/><path d="M6.5 8h7M6.5 10.5h4.5"/>'),
  space: svg('<path d="M2.5 10h15" stroke-dasharray="2.5 2"/><path d="M10 7.5V2.5M7.8 4.7L10 2.5l2.2 2.2M10 12.5v5M7.8 15.3l2.2 2.2 2.2-2.2"/>'),
  move: svg('<path d="M10 2.5v15M2.5 10h15"/><path d="M7.5 5L10 2.5 12.5 5M7.5 15l2.5 2.5 2.5-2.5M5 7.5L2.5 10 5 12.5M15 7.5l2.5 2.5-2.5 2.5"/>'),
  duplicate: svg('<rect x="6.5" y="6.5" width="10" height="10" rx="1.5"/><path d="M4 13.5H3.5v-10h10V4"/>'),
  close: svg('<path d="M5 5l10 10M15 5L5 15"/>'),
  // the writing hand (the page with its margin on the side away from the pen), and the page's keys
  handRight: svg('<rect x="2.5" y="3.5" width="15" height="13" rx="1"/><rect x="2.5" y="3.5" width="4.5" height="13" rx="1" fill="currentColor" fill-opacity=".25"/><path d="M10 13.5l1-2.5 4-4 1.5 1.5-4 4z"/>'),
  handLeft: svg('<rect x="2.5" y="3.5" width="15" height="13" rx="1"/><rect x="13" y="3.5" width="4.5" height="13" rx="1" fill="currentColor" fill-opacity=".25"/><path d="M10 13.5l-1-2.5-4-4-1.5 1.5 4 4z"/>'),
  keys: svg('<rect x="2" y="5" width="16" height="10" rx="1.5"/><path d="M5 8h1M8 8h1M11 8h1M14 8h1M5 11h1M14 11h1M8 11h4" stroke-width="1.6"/>'),
  // a row whose last job failed somewhere in its chain: a triangle with an exclamation mark, not a mark
  // a Prove forecast that says "not today" (doc/spec/4-proof/forecast.md): a red cross at the top of the plan
  cross: svg('<path d="M5 5l10 10M15 5L5 15" stroke-width="2.4"/>'),
  warn: svg('<path d="M10 2.8L18 16.8H2z" fill="currentColor" fill-opacity=".14"/><path d="M10 8v4.2" stroke-width="2"/><circle cx="10" cy="14.6" r=".4" fill="currentColor" stroke-width="1.4"/>'),
};

/** Put an icon into a button (or link) and give it the accessible name its title says. */
export function iconify(elm, name) {
  if (!elm || !ICONS[name]) return;
  elm.innerHTML = ICONS[name];
  if (elm.title && !elm.getAttribute('aria-label')) elm.setAttribute('aria-label', elm.title.split('\n')[0]);
}
