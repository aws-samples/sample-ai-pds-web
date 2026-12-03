// Skill preview client. Plain DOM, no framework: the page is part of the shared template,
// never edited by the build agent. All text from the model or the mock tools is inserted as
// text (textContent), never as HTML — Markdown is turned into elements by markdown.mjs.
import { parse, toDom } from "./markdown.mjs";
import { shouldSend } from "./keys.mjs";
import { currentSession, resetSession, sessionLabel } from "./session.mjs";
import { ACCEPT, MAX_FILES, classify, dataConsentKey, docxUrl } from "./attach.mjs";
const TEXT = {
  ko: {
    chat: "채팅", send: "보내기", writing: "AI가 답을 쓰는 중",
    mySession: (l) => `내 세션 ${l}`,
    attach: "파일 첨부", removeFile: "첨부 빼기",
    attachConsent: "이 미리보기는 생성한 표본 데이터로 검증하는 화면입니다. 실데이터, 고객 문서, 개인정보가 든 파일은 올리지 마세요.\n\n표본 파일만 첨부합니다. 계속할까요?",
    attachLimit: `한 메시지에 ${MAX_FILES}개까지 첨부할 수 있습니다.`,
    attachError: { type: "지원하지 않는 형식입니다. 이미지, PDF, Word, 텍스트 파일(MD·TXT·CSV·JSON 등)을 올릴 수 있습니다.",
      sheet: "Excel 파일은 Claude에서도 코드 실행을 켜야 받고, 코드로 분석합니다. 이 미리보기에는 코드 실행이 없으니 CSV로 저장해 올려 주세요.",
      unsupported: "Claude가 받지 않는 형식입니다(PowerPoint·한글). PDF로 저장해 올려 주세요.",
      legacy: "예전 Word 형식(.doc)입니다. .docx로 저장해 올려 주세요.",
      size: { image: "이미지는 3.75MB까지 첨부할 수 있습니다.", pdf: "PDF는 4.5MB까지 첨부할 수 있습니다.",
        text: "텍스트 파일은 2MB까지 첨부할 수 있습니다.", docx: "Word 파일은 10MB까지 첨부할 수 있습니다." },
      empty: "글자가 없는 문서입니다.", busy: "지금 읽는 파일이 많습니다. 잠시 뒤 다시 시도하세요.",
      failed: "파일을 읽지 못했습니다." },
    converting: "읽는 중",
    attachHint: "실데이터·개인정보가 든 파일은 올리지 마세요.",
    resetConfirm: "내 세션을 초기화할까요? 지금까지의 대화는 화면에서 사라지고 새 대화로 시작합니다. 기록처에 남은 내용은 그대로입니다.", steps: "실행 과정", records: "기록처", newChat: "새 대화",
    placeholder: "실제 업무처럼 요청해 보세요 (Enter 전송, Shift+Enter 줄바꿈)", busy: "지금 대화가 많습니다. 잠시 뒤 다시 보내 주세요.",
    failed: "답변을 받지 못했습니다. 다시 시도해 주세요.", skill: "skill", tool: "도구", thinking: "생각",
    denied: "거부됨", input: "입력", output: "출력", references: "함께 읽은 reference",
    summary: (s) => `skill ${s.skills.length ? s.skills.join(", ") : "없음"} · 도구 호출 ${s.toolCalls}회 · 기록처 쓰기 ${s.recordWrites}건`,
    noRecords: "아직 기록이 없습니다.", noSteps: "요청을 보내면 불린 skill과 도구 호출이 여기에 나옵니다.",
    fidelity: "이 미리보기는 Claude Agent SDK로 실행됩니다. Claude 계열 도구(Claude Code, Claude 데스크톱, claude.ai)에서는 거의 같게 동작하고, ChatGPT·Kiro·AWS Quick에서는 근사치입니다. 셸, 파일 접근, 웹 검색은 없고, 데이터는 생성한 표본입니다.",
  },
  en: {
    chat: "Chat", send: "Send", writing: "AI is writing",
    mySession: (l) => `My session ${l}`,
    attach: "Attach a file", removeFile: "Remove attachment",
    attachConsent: "This preview is validated with generated sample data. Do not upload real data, customer documents or files with personal information.\n\nI am attaching sample files only. Continue?",
    attachLimit: `Up to ${MAX_FILES} files per message.`,
    attachError: { type: "That format is not supported. Images, PDFs, Word and text files (MD, TXT, CSV, JSON…) can be attached.",
      sheet: "Claude takes Excel files only with code execution on, and analyses them with code. This preview has no code execution — save as CSV and attach that.",
      unsupported: "Claude does not take this format (PowerPoint, HWP). Save as PDF and attach that.",
      legacy: "This is the old Word format (.doc). Save as .docx and attach that.",
      size: { image: "Images can be up to 3.75MB.", pdf: "PDFs can be up to 4.5MB.",
        text: "Text files can be up to 2MB.", docx: "Word files can be up to 10MB." },
      empty: "The document has no text.", busy: "Many files are being read. Try again shortly.",
      failed: "The file could not be read." },
    converting: "reading",
    attachHint: "Do not upload real data or personal information.",
    resetConfirm: "Reset my session? This conversation leaves the screen and a new one starts. What is in the system of record stays.", steps: "Execution", records: "System of record", newChat: "New chat",
    placeholder: "Ask the way you would at work (Enter to send, Shift+Enter for a new line)", busy: "Many conversations are running. Send again in a moment.",
    failed: "No answer came back. Try again.", skill: "skill", tool: "tool", thinking: "thinking",
    denied: "denied", input: "Input", output: "Output", references: "Reference files loaded",
    summary: (s) => `skills ${s.skills.length ? s.skills.join(", ") : "none"} · ${s.toolCalls} tool call(s) · ${s.recordWrites} record write(s)`,
    noRecords: "No records yet.", noSteps: "Skills invoked and tool calls appear here once you send a request.",
    fidelity: "This preview runs on the Claude Agent SDK. Claude-family tools (Claude Code, Claude desktop, claude.ai) behave almost the same; ChatGPT, Kiro and AWS Quick are an approximation. There is no shell, file access or web search, and the data is generated samples.",
  },
};

let t = TEXT.ko;
let session = currentSession(window.sessionStorage, location.pathname);
const withSession = (init = {}) => ({ ...init, headers: { ...(init.headers ?? {}), "x-skill-session": session } });
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};

/** Render Markdown into `node`, replacing what it held. */
function renderMarkdown(node, text) {
  node.dataset.raw = text;
  node.replaceChildren(toDom(parse(text)));
}

/** One chat row: the user's bubble on the right; the AI's (and errors) after an "AI" avatar on
 *  the left, as in the Discovery chat. Returns the bubble. */
function addMessage(role, text, files = []) {
  const row = el("div", `row ${role === "user" ? "user" : "ai"}`);
  const n = el("div", `msg ${role}`);
  if (files.length) {
    const list = el("div", "files");
    for (const f of files) list.append(el("span", "file", `📎 ${f.name}`));
    n.append(list);
  }
  // The user's own words stay as typed; the assistant's answer is Markdown.
  if (role === "assistant") {
    n.classList.add("md");
    if (text) renderMarkdown(n, text); else n.append(typingDots());
  } else n.append(document.createTextNode(text));
  if (role !== "user") {
    const avatar = el("span", "avatar", "AI");
    avatar.setAttribute("aria-hidden", "true");
    row.append(avatar);
  }
  row.append(n);
  $("messages").append(row);
  $("messages").scrollTop = $("messages").scrollHeight;
  return n;
}

function typingDots() {
  const dots = el("span", "typing");
  dots.setAttribute("aria-label", t.writing);
  dots.append(el("span"), el("span"), el("span"));
  return dots;
}

function appendAnswer(node, text) {
  const raw = node.dataset.raw ? `${node.dataset.raw}\n\n${text}` : text;
  renderMarkdown(node, raw);
  $("messages").scrollTop = $("messages").scrollHeight;
}

function detail(label, value) {
  const d = el("details");
  d.append(el("summary", "", label), el("pre", "", value ?? ""));
  return d;
}

function newTurn(question) {
  const empty = $("steps").querySelector(".empty");
  if (empty) empty.remove();
  const turn = el("div", "turn");
  turn.append(el("div", "q", question));
  $("steps").append(turn);
  return turn;
}

function addStep(turn, step) {
  const row = el("div", `step ${step.kind}`);
  row.id = `step-${step.id}`;
  if (step.kind === "thinking") {
    const body = el("div", "md thought");
    renderMarkdown(body, step.text ?? "");
    row.append(el("span", "tag", t.thinking), body);
    turn.append(row);
    return;
  }
  const tag = step.kind === "skill" ? t.skill : step.kind === "tool" ? t.tool : t.denied;
  row.append(el("span", "tag", tag), el("span", "", step.kind === "skill" ? step.skill : (step.tool ?? step.name)));
  if (step.references?.length) row.append(detail(t.references, step.references.join("\n")));
  row.append(detail(t.input, step.input));
  turn.append(row);
  if (step.output !== undefined) addResult({ id: step.id, output: step.output });
}

function addResult(ev) {
  const row = document.getElementById(`step-${ev.id}`);
  if (row) row.append(detail(`${t.output}${ev.isError ? " ⚠" : ""}`, ev.output));
}

function addSummary(turn, summary) {
  turn.append(el("div", "summary", t.summary(summary)));
}

async function loadRecords() {
  const res = await fetch("api/records");
  const { records } = await res.json();
  const box = $("records");
  box.replaceChildren();
  if (!records.length) { box.append(el("p", "empty", t.noRecords)); return; }
  for (const r of [...records].reverse()) {
    const card = el("div", "record");
    const dl = el("dl");
    for (const [k, v] of Object.entries(r)) {
      dl.append(el("dt", "", k), el("dd", "", typeof v === "string" ? v : JSON.stringify(v)));
    }
    card.append(dl);
    box.append(card);
  }
}

async function loadHistory() {
  const { turns } = await (await fetch("api/history", withSession())).json();
  for (const turn of turns) {
    addMessage("user", turn.user, turn.attachments ?? []);
    if (turn.answer) addMessage("assistant", turn.answer);
    const box = newTurn(turn.user);
    for (const s of turn.steps) addStep(box, s);
    addSummary(box, turn.summary);
  }
}

// ---- attachments (attach.mjs): read in the browser and sent as they are, nothing stored ----
let pending = [];   // { id, name, status: "converting" | "ready" | "error", value?, error? }
let nextId = 0;

function renderChips() {
  const box = $("chips");
  box.replaceChildren();
  for (const p of pending) {
    const chip = el("span", `chip ${p.status}`);
    chip.append(el("span", "", `📎 ${p.name}`));
    if (p.status === "converting") chip.append(el("span", "muted", ` · ${t.converting}`));
    if (p.status === "error") chip.append(el("span", "err", ` · ${p.error}`));
    const x = el("button", "", "✕");
    x.type = "button";
    x.setAttribute("aria-label", `${p.name} ${t.removeFile}`);
    x.onclick = () => { pending = pending.filter((q) => q.id !== p.id); renderChips(); };
    chip.append(x);
    box.append(chip);
  }
  if (pending.length) box.append(el("span", "muted", t.attachHint));
}

function consented() {
  const key = dataConsentKey(location.pathname);
  try { if (window.sessionStorage.getItem(key) === "1") return true; } catch { /* ask again */ }
  if (!window.confirm(t.attachConsent)) return false;
  try { window.sessionStorage.setItem(key, "1"); } catch { /* asked once for this page */ }
  return true;
}

async function addFiles(files) {
  $("notice").textContent = "";
  if (!files.length || !consented()) return;
  for (const file of files) {
    if (pending.length >= MAX_FILES) { $("notice").textContent = t.attachLimit; break; }
    const item = { id: nextId++, name: file.name, status: "converting" };
    pending.push(item);
    renderChips();
    const verdict = classify(file.name, file.size);
    if (verdict.error) {
      const msg = verdict.error === "size" ? t.attachError.size[verdict.kind] : t.attachError[verdict.error];
      Object.assign(item, { status: "error", error: msg });
    } else {
      try {
        Object.assign(item, { status: "ready", value: await readAttachment(file, verdict) });
      } catch (err) {
        const code = err?.message;
        const msg = code === "size" ? t.attachError.size.docx
          : typeof t.attachError[code] === "string" ? t.attachError[code] : t.attachError.failed;
        Object.assign(item, { status: "error", error: msg });
      }
    }
    renderChips();
  }
}

/** A Word document's text, extracted by AI-PDS Web the way the Claude apps do. */
async function docxAttachment(file) {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(docxUrl(location.pathname), { method: "POST", body: form });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || "failed");
  return { name: file.name, kind: "text", text: body.text, size: file.size };
}

/** The file as the runtime passes it to Claude: text for text files, base64 for images and PDFs. */
function readAttachment(file, verdict) {
  if (verdict.kind === "docx") return docxAttachment(file);
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error);
    reader.onload = () => {
      const base = { name: file.name, kind: verdict.kind, size: file.size };
      if (verdict.kind === "text") return resolve({ ...base, text: String(reader.result) });
      const data = String(reader.result).split(",", 2)[1] ?? "";
      resolve(verdict.kind === "image" ? { ...base, media_type: verdict.media_type, data } : { ...base, data });
    };
    if (verdict.kind === "text") reader.readAsText(file); else reader.readAsDataURL(file);
  });
}

async function send(message) {
  $("notice").textContent = "";
  if (pending.some((p) => p.status === "converting")) { $("notice").textContent = t.converting; return; }
  const files = pending.filter((p) => p.status === "ready").map((p) => p.value);
  pending = [];
  renderChips();
  $("send").disabled = true;
  addMessage("user", message, files);
  const turn = newTurn(message);
  // The AI bubble appears at once with typing dots, like the Discovery chat.
  const answer = addMessage("assistant", "");
  try {
    const res = await fetch("api/chat", withSession({
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ message, attachments: files }),
    }));
    if (res.status === 429) {
      $("notice").textContent = t.busy;
      turn.remove();
      answer.closest(".row").remove();
      return;
    }
    if (!res.ok || !res.body) throw new Error(String(res.status));
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i);
        buf = buf.slice(i + 2);
        if (!line.startsWith("data: ")) continue;
        const ev = JSON.parse(line.slice(6));
        if (ev.type === "text") appendAnswer(answer, ev.text);
        else if (ev.type === "step") addStep(turn, ev);
        else if (ev.type === "result") addResult(ev);
        else if (ev.type === "error") addMessage("error", t.failed);
        else if (ev.type === "done") addSummary(turn, ev.summary);
      }
    }
  } catch {
    addMessage("error", t.failed);
  } finally {
    // A turn that ended without text (only tool calls, or a failure) leaves no empty bubble.
    if (!answer.dataset.raw && answer.isConnected) answer.closest(".row").remove();
    $("send").disabled = false;
    loadRecords().catch(() => {});
  }
}

async function main() {
  const config = await (await fetch("api/config")).json();
  t = TEXT[config.language] ?? TEXT.ko;
  document.documentElement.lang = config.language === "en" ? "en" : "ko";
  document.title = config.title || "Skill preview";
  $("title").textContent = config.title || "";
  $("description").textContent = config.description || "";
  $("records-heading").textContent = config.recordName ? `${t.records} · ${config.recordName}` : t.records;
  $("new-chat").textContent = t.newChat;
  $("input").placeholder = t.placeholder;
  $("send").setAttribute("aria-label", t.send);
  $("fidelity").textContent = t.fidelity;
  for (const n of document.querySelectorAll("[data-i18n]")) n.textContent = t[n.dataset.i18n];
  $("steps").append(el("p", "empty", t.noSteps));
  for (const ex of config.examples || []) {
    const b = el("button", "", ex);
    b.type = "button";
    b.onclick = () => { $("input").value = ex; $("input").focus(); };
    $("examples").append(b);
  }
  // Enter sends, Shift+Enter breaks the line. Not while an IME is composing: the Enter that
  // confirms a Korean or Japanese syllable must not send a half-typed message.
  $("input").addEventListener("keydown", (e) => {
    if (!shouldSend(e)) return;
    e.preventDefault();
    if (!$("send").disabled) $("composer").requestSubmit();
  });
  if (config.attachments !== false) {
    $("attach").hidden = false;
    $("attach").setAttribute("aria-label", t.attach);
    $("attach").title = t.attach;
    $("file").accept = ACCEPT;
    $("attach").onclick = () => $("file").click();
    $("file").onchange = () => {
      const files = Array.from($("file").files ?? []);
      $("file").value = "";
      void addFiles(files);
    };
  }
  $("composer").onsubmit = (e) => {
    e.preventDefault();
    const message = $("input").value.trim();
    if (!message && !pending.some((p) => p.status === "ready")) return;
    $("input").value = "";
    void send(message);
  };
  const showSession = () => { $("session-label").textContent = t.mySession(sessionLabel(session)); };
  showSession();
  $("new-chat").onclick = () => {
    if (!window.confirm(t.resetConfirm)) return;
    session = resetSession(window.sessionStorage, location.pathname);
    showSession();
    $("messages").replaceChildren();
    $("steps").replaceChildren(el("p", "empty", t.noSteps));
    $("notice").textContent = "";
  };
  await Promise.all([loadHistory(), loadRecords()]);
}

void main();
