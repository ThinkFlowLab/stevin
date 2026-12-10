// An id is `<prefix>-<ms>-<12 hex digits>`: the millisecond and 48 bits from the operating system's random source
// (crypto.getRandomValues), as the agents' and the server's ids are. Math.random is a generator seeded per tab, so it is
// not used: ids made by two tabs, devices or writers in one millisecond must not depend on how each was seeded.
// getRandomValues works on plain HTTP too (the tablet on the hotspot), where crypto.randomUUID does not.
export function newId(prefix) {
  const b = crypto.getRandomValues(new Uint8Array(6));
  let hex = '';
  for (const x of b) hex += x.toString(16).padStart(2, '0');
  return `${prefix}-${Date.now()}-${hex}`;
}
