// Markdown → a plain node tree, for the preview's chat and execution panes.
//
// Model output is untrusted text, so this never produces HTML strings: `parse` returns
// `{ tag, attrs?, children }` / string nodes, and the page builds DOM elements from them with
// textContent (app.js `toDom`). Links are kept only for http(s) and mailto. No dependency: the
// page is served under a strict CSP (`script-src 'self'`) and the template ships no bundler.
//
// Covers what chat answers use: headings, paragraphs with line breaks, bold/italic/strike, inline
// code, fenced code, ordered and unordered lists (nested by indentation), block quotes, tables
// and horizontal rules.

const SAFE_URL = /^(?:https?:\/\/|mailto:)/i;

/** Inline markdown → nodes. */
export function inline(text) {
  const out = [];
  let rest = text;
  const rules = [
    [/^`([^`]+)`/, (m) => ({ tag: "code", children: [m[1]] })],
    [/^\*\*([^*]+(?:\*(?!\*)[^*]*)*)\*\*/, (m) => ({ tag: "strong", children: inline(m[1]) })],
    [/^__([^_]+)__/, (m) => ({ tag: "strong", children: inline(m[1]) })],
    [/^~~([^~]+)~~/, (m) => ({ tag: "del", children: inline(m[1]) })],
    [/^\*([^*\s][^*]*)\*/, (m) => ({ tag: "em", children: inline(m[1]) })],
    [/^_([^_\s][^_]*)_(?![A-Za-z0-9])/, (m) => ({ tag: "em", children: inline(m[1]) })],
    [/^\[([^\]]+)\]\(([^)\s]+)\)/, (m) => (SAFE_URL.test(m[2])
      ? { tag: "a", attrs: { href: m[2], target: "_blank", rel: "noopener noreferrer" },
          children: inline(m[1]) }
      : `${m[1]} (${m[2]})`)],
  ];
  let plain = "";
  while (rest.length) {
    let hit = null;
    // A rule may only start at a word boundary for `_` emphasis; others anywhere.
    for (const [re, make] of rules) {
      const m = rest.match(re);
      if (m) { hit = [m, make]; break; }
    }
    if (hit) {
      if (plain) { out.push(plain); plain = ""; }
      out.push(hit[1](hit[0]));
      rest = rest.slice(hit[0][0].length);
    } else {
      plain += rest[0];
      rest = rest.slice(1);
    }
  }
  if (plain) out.push(plain);
  return out;
}

function withBreaks(lines) {
  const out = [];
  lines.forEach((line, i) => {
    if (i) out.push({ tag: "br", children: [] });
    out.push(...inline(line));
  });
  return out;
}

const RE = {
  fence: /^\s*(```|~~~)\s*([\w+-]*)\s*$/,
  heading: /^(#{1,6})\s+(.*?)\s*#*\s*$/,
  hr: /^\s*(?:-\s*){3,}$|^\s*(?:\*\s*){3,}$|^\s*(?:_\s*){3,}$/,
  quote: /^\s*>\s?(.*)$/,
  ul: /^(\s*)[-*+]\s+(.*)$/,
  ol: /^(\s*)(\d+)[.)]\s+(.*)$/,
  tableSep: /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/,
};

function cells(row) {
  let s = row.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  return s.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
}

function list(lines, start) {
  // Collect consecutive list lines (and their indented continuations) into nested lists.
  const first = lines[start].match(RE.ul) || lines[start].match(RE.ol);
  const indent = first[1].length;
  const ordered = !!lines[start].match(RE.ol) && !lines[start].match(RE.ul);
  const node = { tag: ordered ? "ol" : "ul", children: [] };
  if (ordered) {
    const n = Number(lines[start].match(RE.ol)[2]);
    if (n !== 1) node.attrs = { start: String(n) };
  }
  let i = start;
  while (i < lines.length) {
    const line = lines[i];
    const m = line.match(ordered ? RE.ol : RE.ul);
    const other = line.match(ordered ? RE.ul : RE.ol);
    if (m && m[1].length === indent) {
      const item = { tag: "li", children: inline(ordered ? m[3] : m[2]) };
      node.children.push(item);
      i += 1;
      continue;
    }
    const sub = m || other;
    if (sub && sub[1].length > indent && node.children.length) {
      const [child, next] = list(lines, i);
      node.children[node.children.length - 1].children.push(child);
      i = next;
      continue;
    }
    if (!sub && line.trim() && /^\s+/.test(line) && node.children.length) {
      const last = node.children[node.children.length - 1];
      last.children.push({ tag: "br", children: [] }, ...inline(line.trim()));
      i += 1;
      continue;
    }
    break;
  }
  return [node, i];
}

/** Block markdown → nodes. */
export function parse(md) {
  const lines = String(md ?? "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }

    const fence = line.match(RE.fence);
    if (fence) {
      const body = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++]);
      i += 1;
      out.push({ tag: "pre", children: [{ tag: "code", children: [body.join("\n")] }] });
      continue;
    }
    const heading = line.match(RE.heading);
    if (heading) {
      out.push({ tag: `h${heading[1].length}`, children: inline(heading[2]) });
      i += 1;
      continue;
    }
    if (RE.hr.test(line)) { out.push({ tag: "hr", children: [] }); i += 1; continue; }
    if (RE.quote.test(line)) {
      const body = [];
      while (i < lines.length && RE.quote.test(lines[i])) body.push(lines[i++].match(RE.quote)[1]);
      out.push({ tag: "blockquote", children: parse(body.join("\n")) });
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && RE.tableSep.test(lines[i + 1])) {
      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(cells(lines[i++]));
      out.push({ tag: "table", children: [
        { tag: "thead", children: [{ tag: "tr", children: head.map((c) => ({ tag: "th", children: inline(c) })) }] },
        { tag: "tbody", children: rows.map((r) => ({ tag: "tr",
          children: head.map((_, k) => ({ tag: "td", children: inline(r[k] ?? "") })) })) },
      ] });
      continue;
    }
    if (RE.ul.test(line) || RE.ol.test(line)) {
      const [node, next] = list(lines, i);
      out.push(node);
      i = next;
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !RE.fence.test(lines[i]) && !RE.heading.test(lines[i])
      && !RE.hr.test(lines[i]) && !RE.quote.test(lines[i]) && !RE.ul.test(lines[i]) && !RE.ol.test(lines[i])
      && !(lines[i].includes("|") && i + 1 < lines.length && RE.tableSep.test(lines[i + 1]))) {
      para.push(lines[i++]);
    }
    out.push({ tag: "p", children: withBreaks(para) });
  }
  return out;
}

const TAGS = new Set(["p", "br", "strong", "em", "del", "code", "pre", "a", "ul", "ol", "li",
  "blockquote", "hr", "table", "thead", "tbody", "tr", "th", "td",
  "h1", "h2", "h3", "h4", "h5", "h6"]);
const ATTRS = new Set(["href", "target", "rel", "start"]);

/** Nodes → DOM, with textContent for every string. `doc` is the document to build in. */
export function toDom(nodes, doc = globalThis.document) {
  const frag = doc.createDocumentFragment();
  for (const n of nodes) {
    if (typeof n === "string") { frag.append(doc.createTextNode(n)); continue; }
    if (!TAGS.has(n.tag)) continue;
    const el = doc.createElement(n.tag);
    for (const [k, v] of Object.entries(n.attrs ?? {})) if (ATTRS.has(k)) el.setAttribute(k, v);
    el.append(toDom(n.children ?? [], doc));
    frag.append(el);
  }
  return frag;
}
