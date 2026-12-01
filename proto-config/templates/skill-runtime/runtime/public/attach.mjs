// Attachment rules on the page, following what the Claude apps take (support.claude.com, "Upload
// files to Claude"): images, PDFs and text files go as they are (runtime/attachments.mjs); a Word
// document goes as its extracted text, which is what the apps give the model — the browser cannot
// read DOCX, so AI-PDS Web extracts it (backend proto/preview_attachments.py). Nothing is stored.

export const IMAGE_TYPES = { ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
  ".gif": "image/gif", ".webp": "image/webp" };
export const TEXT_EXTS = [".md", ".txt", ".csv", ".tsv", ".json", ".html", ".htm", ".xml",
  ".yaml", ".yml", ".vtt", ".srt", ".log"];
/** Refused, each with its reason (see the page's messages):
 *  - spreadsheets: the apps take them only with code execution on, and analyse them with code;
 *  - slides and HWP: the apps do not take them at all;
 *  - legacy .doc: save as .docx. */
export const REFUSED = { ".xlsx": "sheet", ".xls": "sheet", ".pptx": "unsupported", ".ppt": "unsupported",
  ".hwpx": "unsupported", ".hwp": "unsupported", ".doc": "legacy" };

export const ACCEPT = [...Object.keys(IMAGE_TYPES), ".pdf", ".docx", ...TEXT_EXTS].join(",");
export const MAX_FILES = 3;
export const LIMITS = { image: 3_750_000, pdf: 4_500_000, text: 2_000_000, docx: 10 * 1024 * 1024 };

export function extOf(name) {
  const i = String(name).lastIndexOf(".");
  return i >= 0 ? String(name).slice(i).toLowerCase() : "";
}

/** "image" | "pdf" | "text" | "docx", or a refusal code: sheet | unsupported | legacy | type | size. */
export function classify(name, size) {
  const ext = extOf(name);
  if (REFUSED[ext]) return { error: REFUSED[ext] };
  const kind = IMAGE_TYPES[ext] ? "image" : ext === ".pdf" ? "pdf" : ext === ".docx" ? "docx"
    : TEXT_EXTS.includes(ext) ? "text" : null;
  if (!kind) return { error: "type" };
  if (size > LIMITS[kind]) return { error: "size", kind };
  return { kind, media_type: IMAGE_TYPES[ext] };
}

/** Per-tab flag that the sample-data notice was accepted (keyed by the prototype path). */
export function dataConsentKey(pathname) {
  return `${String(pathname || "/").replace(/\/+$/, "")}/:attach-consent`;
}

/** Where the page sends a Word document for its text: `{prototype path}/__aipds/docx-text`. */
export function docxUrl(pathname) {
  return `${String(pathname || "/").replace(/\/*$/, "/")}__aipds/docx-text`;
}
