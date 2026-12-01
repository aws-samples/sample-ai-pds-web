// Skill preview client. Plain DOM, no framework: the page is part of the shared template,
// never edited by the build agent. All text from the model or the mock tools is inserted as
// text (textContent), never as HTML — Markdown is turned into elements by markdown.mjs.
import { parse, toDom } from "./markdown.mjs";
import { shouldSend } from "./keys.mjs";
import { currentSession, resetSession, sessionLabel } from "./session.mjs";
const TEXT = {
  ko: {
    chat: "채팅", send: "보내기", writing: "AI가 답을 쓰는 중",
    mySession: (l) => `내 세션 ${l}`,
    resetConfirm: "내 세션을 초기화할까요? 지금까지의 대화는 화면에서 사라지고 새 대화로 시작합니다. 기록처에 남은 내용은 그대로입니다.", steps: "실행 과정", records: "기록처", newChat: "새 대화",
    placeholder: "실제 업무처럼 요청해 보세요 (Enter 전송, Shift+Enter 줄바꿈)", busy: "지금 대화가 많습니다. 잠시 뒤 다시 보내 주세요.",
    failed: "답변을 받지 못했습니다. 다시 시도해 주세요.", skill: "skill", tool: "도구",
    denied: "거부됨", input: "입력", output: "출력", references: "함께 읽은 reference",
    summary: (s) => `skill ${s.skills.length ? s.skills.join(", ") : "없음"} · 도구 호출 ${s.toolCalls}회 · 기록처 쓰기 ${s.recordWrites}건`,
    noRecords: "아직 기록이 없습니다.", noSteps: "요청을 보내면 불린 skill과 도구 호출이 여기에 나옵니다.",
    fidelity: "이 미리보기는 Claude Agent SDK로 실행됩니다. Claude 계열 도구(Claude Code, Claude 데스크톱, claude.ai)에서는 거의 같게 동작하고, ChatGPT·Kiro·Amazon Quick에서는 근사치입니다. 셸, 파일 접근, 웹 검색은 없고, 데이터는 생성한 표본입니다.",
  },
  en: {
    chat: "Chat", send: "Send", writing: "AI is writing",
    mySession: (l) => `My session ${l}`,
    resetConfirm: "Reset my session? This conversation leaves the screen and a new one starts. What is in the system of record stays.", steps: "Execution", records: "System of record", newChat: "New chat",
    placeholder: "Ask the way you would at work (Enter to send, Shift+Enter for a new line)", busy: "Many conversations are running. Send again in a moment.",
    failed: "No answer came back. Try again.", skill: "skill", tool: "tool", thinking: "thinking",
    denied: "denied", input: "Input", output: "Output", references: "Reference files loaded",
    summary: (s) => `skills ${s.skills.length ? s.skills.join(", ") : "none"} · ${s.toolCalls} tool call(s) · ${s.recordWrites} record write(s)`,
    noRecords: "No records yet.", noSteps: "Skills invoked and tool calls appear here once you send a request.",
    fidelity: "This preview runs on the Claude Agent SDK. Claude-family tools (Claude Code, Claude desktop, claude.ai) behave almost the same; ChatGPT, Kiro and Amazon Quick are an approximation. There is no shell, file access or web search, and the data is generated samples.",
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
function addMessage(role, text) {
  const row = el("div", `row ${role === "user" ? "user" : "ai"}`);
  const n = el("div", `msg ${role}`);
  // The user's own words stay as typed; the assistant's answer is Markdown.
  if (role === "assistant") {
    n.classList.add("md");
    if (text) renderMarkdown(n, text); else n.append(typingDots());
  } else n.textContent = text;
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
    addMessage("user", turn.user);
    if (turn.answer) addMessage("assistant", turn.answer);
    const box = newTurn(turn.user);
    for (const s of turn.steps) addStep(box, s);
    addSummary(box, turn.summary);
  }
}

async function send(message) {
  $("notice").textContent = "";
  $("send").disabled = true;
  addMessage("user", message);
  const turn = newTurn(message);
  // The AI bubble appears at once with typing dots, like the Discovery chat.
  const answer = addMessage("assistant", "");
  try {
    const res = await fetch("api/chat", withSession({
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ message }),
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
  $("composer").onsubmit = (e) => {
    e.preventDefault();
    const message = $("input").value.trim();
    if (!message) return;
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
