// Renders the repository's docs/*.md inside Settings. A tiny Markdown subset (headings,
// paragraphs, lists, tables, quotes, fenced code, inline code/bold/links): no dependency.
import { Fragment, ReactNode } from "react";
import harnesses from "../../../docs/harnesses.md?raw";
import apis from "../../../docs/api.md?raw";

export const DOCS = { harnesses, apis };

function inline(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    const token = match[0];
    parts.push(text.slice(last, match.index));
    if (token.startsWith("`")) parts.push(<code key={match.index}>{token.slice(1, -1)}</code>);
    else if (token.startsWith("**")) parts.push(<b key={match.index}>{token.slice(2, -2)}</b>);
    else {
      const [, label, href] = token.match(/\[([^\]]+)\]\(([^)]+)\)/)!;
      parts.push(<a key={match.index} href={href}>{label}</a>);
    }
    last = match.index! + token.length;
  }
  parts.push(text.slice(last));
  return parts;
}

function render(markdown: string): ReactNode[] {
  const lines = markdown.replace(/\r/g, "").split("\n");
  const out: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.startsWith("```")) {
      const code: string[] = [];
      for (i++; i < lines.length && !lines[i].startsWith("```"); i++) code.push(lines[i]);
      out.push(<pre key={i}><code>{code.join("\n")}</code></pre>);
      i++;
    } else if (/^#{1,3} /.test(line)) {
      const level = line.indexOf(" ");
      const Tag = (["h1", "h2", "h3"] as const)[level - 1];
      out.push(<Tag key={i}>{inline(line.slice(level + 1))}</Tag>);
      i++;
    } else if (line.startsWith("|")) {
      const rows: string[][] = [];
      for (; i < lines.length && lines[i].startsWith("|"); i++) {
        if (!/^\|[\s:|-]+\|$/.test(lines[i])) rows.push(lines[i].slice(1, -1).split("|").map((c) => c.trim()));
      }
      out.push(
        <table key={i}><thead><tr>{rows[0].map((c, k) => <th key={k}>{inline(c)}</th>)}</tr></thead>
          <tbody>{rows.slice(1).map((r, n) => <tr key={n}>{r.map((c, k) => <td key={k}>{inline(c)}</td>)}</tr>)}</tbody></table>,
      );
    } else if (/^(\d+\.|-) /.test(line)) {
      const ordered = /^\d+\./.test(line);
      const items: string[] = [];
      for (; i < lines.length && /^(\d+\.|-) /.test(lines[i]); i++) items.push(lines[i].replace(/^(\d+\.|-) /, ""));
      const List = ordered ? "ol" : "ul";
      out.push(<List key={i}>{items.map((item, k) => <li key={k}>{inline(item)}</li>)}</List>);
    } else if (line.startsWith("> ")) {
      const quote: string[] = [];
      for (; i < lines.length && lines[i].startsWith("> "); i++) quote.push(lines[i].slice(2));
      out.push(<blockquote key={i}>{inline(quote.join(" "))}</blockquote>);
    } else if (line.trim()) {
      const para: string[] = [];
      for (; i < lines.length && lines[i].trim() && !/^(```|#|\||> |\d+\. |- )/.test(lines[i]); i++) para.push(lines[i]);
      out.push(<p key={i}>{inline(para.join(" "))}</p>);
    } else i++;
  }
  return out;
}

export function Markdown({ text }: { text: string }) {
  return <article className="doc">{render(text).map((node, k) => <Fragment key={k}>{node}</Fragment>)}</article>;
}

export default function DocPage({ doc }: { doc: keyof typeof DOCS }) {
  return <Markdown text={DOCS[doc]} />;
}
