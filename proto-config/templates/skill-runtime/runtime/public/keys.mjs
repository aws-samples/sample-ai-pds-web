// Composer keys: Enter sends, Shift+Enter breaks the line. An Enter that confirms an IME
// composition (Korean, Japanese, Chinese input) never sends — `isComposing`, and keyCode 229
// for browsers that report the confirming keydown without it.
export function shouldSend(e) {
  return e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229;
}
