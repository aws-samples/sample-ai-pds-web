// Attachment rules on the page. The formats are the Discovery chat's (frontend/lib/uploads.ts
// UPLOAD_GROUPS; backend parsers/uploads.ALLOWED is the source of truth and a backend test keeps
// this list equal to it). Conversion happens at AI-PDS Web, under the prototype's own path, so
// the access cookie goes along; nothing is stored there.

export const ACCEPT = [
  ".md", ".txt", ".csv", ".xlsx", ".docx", ".pptx", ".hwpx", ".pdf",
  ".html", ".htm", ".vtt", ".srt", ".png", ".jpg", ".jpeg", ".gif", ".webp",
].join(",");

export const MAX_FILES = 3;

/** Where the page sends a file for conversion: `{prototype path}/__aipds/attachment`. */
export function convertUrl(pathname) {
  return `${String(pathname || "/").replace(/\/*$/, "/")}__aipds/attachment`;
}

/** Per-tab flag that the sample-data notice was accepted (keyed by the prototype path). */
export function dataConsentKey(pathname) {
  return `${String(pathname || "/").replace(/\/+$/, "")}/:attach-consent`;
}
