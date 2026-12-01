// The tab's session: one id per browser tab, kept in sessionStorage so a reload continues the
// same conversation and another tab (another participant on the same laptop) gets its own.
// The key carries the page's path: every prototype shares the preview origin, and storage is
// per origin (proto-config/CLAUDE.md, "Cookies and browser storage").

export function storageKey(pathname) {
  const base = String(pathname || "/").replace(/\/+$/, "");
  return `${base}/:skill-session`;
}

export function newSessionId(random = (n) => crypto.getRandomValues(new Uint8Array(n))) {
  return Array.from(random(16), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** The tab's id, creating one the first time. `storage` is sessionStorage (or a stand-in). */
export function currentSession(storage, pathname, make = newSessionId) {
  const key = storageKey(pathname);
  let id = null;
  try { id = storage.getItem(key); } catch { /* storage off: one id for this page load */ }
  if (!/^[a-f0-9]{32}$/.test(id ?? "")) {
    id = make();
    try { storage.setItem(key, id); } catch { /* kept in memory only */ }
  }
  return id;
}

/** A fresh session for this tab (the old conversation stays archived on the server). */
export function resetSession(storage, pathname, make = newSessionId) {
  const id = make();
  try { storage.setItem(storageKey(pathname), id); } catch { /* memory only */ }
  return id;
}

/** Short label shown to the participant ("#a1b2"). */
export function sessionLabel(id) {
  return `#${String(id).slice(0, 4)}`;
}
