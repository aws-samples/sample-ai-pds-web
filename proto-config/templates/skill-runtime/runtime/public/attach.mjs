// Attachment rules on the page: the formats Claude takes as they are (runtime/attachments.mjs).
// The browser reads the file and sends it with the message — no conversion anywhere.

export const IMAGE_TYPES = { ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
  ".gif": "image/gif", ".webp": "image/webp" };
export const TEXT_EXTS = [".md", ".txt", ".csv", ".tsv", ".json", ".html", ".htm", ".xml",
  ".yaml", ".yml", ".vtt", ".srt", ".log"];
/** Office formats: no native block, so refused with a hint to save as PDF or CSV. */
export const OFFICE_EXTS = [".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".hwpx", ".hwp"];

export const ACCEPT = [...Object.keys(IMAGE_TYPES), ".pdf", ...TEXT_EXTS].join(",");
export const MAX_FILES = 3;
export const LIMITS = { image: 3_750_000, pdf: 4_500_000, text: 2_000_000 };

export function extOf(name) {
  const i = String(name).lastIndexOf(".");
  return i >= 0 ? String(name).slice(i).toLowerCase() : "";
}

/** "image" | "pdf" | "text", or a refusal code: "office" | "type" | "size". */
export function classify(name, size) {
  const ext = extOf(name);
  const kind = IMAGE_TYPES[ext] ? "image" : ext === ".pdf" ? "pdf" : TEXT_EXTS.includes(ext) ? "text"
    : OFFICE_EXTS.includes(ext) ? "office" : "type";
  if (kind === "office" || kind === "type") return { error: kind };
  if (size > LIMITS[kind]) return { error: "size", kind };
  return { kind, media_type: IMAGE_TYPES[ext] };
}

/** Per-tab flag that the sample-data notice was accepted (keyed by the prototype path). */
export function dataConsentKey(pathname) {
  return `${String(pathname || "/").replace(/\/+$/, "")}/:attach-consent`;
}
