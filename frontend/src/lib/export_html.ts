// A conversation written out as ONE self-contained HTML file, to share or keep (next to the Markdown export of lib/export.ts). Pure functions, tested in export_html.test.ts.
// The rules that make it safe to open and to pass on: every piece of text is escaped (a conversation's content is never markup, whatever it holds); the style is inline;
// there is no script, no image, no font, nothing fetched (a Content-Security-Policy in the page says so too); a link is kept only when the Markdown reader keeps it
// (http, https, mailto) and then escaped. Reasoning, system messages and pictures are not written (a note says how many pictures were left out).
import { firstCharacters } from "./format";
import { parseMarkdown, type Align, type Block, type Inline } from "./markdown";
import { exportName, type ExportedMessage } from "./export";

const TOOL_MAX = 1200;

export type HtmlLabels = { you: string; lutin: string; tool: string; images: string }; // `images`: « {} picture(s) not included »

/** The text made safe for an HTML element or a quoted attribute. */
export function escapeHtml(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

/** The file name of the export: the name of the Markdown export, with `.html`. */
export function exportHtmlName(title: string, date: Date): string {
  return exportName(title, date).replace(/\.md$/, ".html");
}

function inline(nodes: Inline[]): string {
  return nodes
    .map((node) => {
      switch (node.kind) {
        case "text":
          return escapeHtml(node.text);
        case "code":
          return `<code>${escapeHtml(node.text)}</code>`;
        case "strong":
          return `<strong>${inline(node.children)}</strong>`;
        case "em":
          return `<em>${inline(node.children)}</em>`;
        case "link":
          return `<a href="${escapeHtml(node.href)}" rel="noopener noreferrer">${inline(node.children)}</a>`;
        case "math":
          return `<code class="math">${escapeHtml(node.text)}</code>`; // the formula as it was written: no drawing without a script
      }
    })
    .join("");
}

const tick = (done: boolean | null): string => (done === null ? "" : done ? "☑ " : "☐ ");
const side = (align: Align | undefined): string => (align ? ` class="${align}"` : "");

function blocks(list: Block[]): string {
  return list
    .map((block) => {
      switch (block.kind) {
        case "paragraph":
          return `<p>${inline(block.children)}</p>`;
        case "heading": {
          const level = Math.min(6, block.level + 1); // the title of the page is the h1
          return `<h${level}>${inline(block.children)}</h${level}>`;
        }
        case "code":
          return `<pre><code${block.language ? ` class="language-${escapeHtml(block.language.replace(/[^\w+#.-]/g, ""))}"` : ""}>${escapeHtml(block.text)}</code></pre>`;
        case "list": {
          const tag = block.ordered ? "ol" : "ul";
          const start = block.ordered && block.start !== 1 ? ` start="${Math.trunc(block.start) || 1}"` : "";
          return `<${tag}${start}>${block.items.map((item, at) => `<li>${tick(block.ticks?.[at] ?? null)}${blocks(item)}</li>`).join("")}</${tag}>`;
        }
        case "quote":
          return `<blockquote>${blocks(block.children)}</blockquote>`;
        case "table":
          return `<table><thead><tr>${block.head.map((cell, at) => `<th${side(block.align?.[at])}>${inline(cell)}</th>`).join("")}</tr></thead><tbody>${block.rows
            .map((row) => `<tr>${row.map((cell, at) => `<td${side(block.align?.[at])}>${inline(cell)}</td>`).join("")}</tr>`)
            .join("")}</tbody></table>`;
        case "math":
          return `<pre class="math">${escapeHtml(block.text)}</pre>`;
        case "rule":
          return "<hr>";
      }
    })
    .join("");
}

const STYLE = `
:root { color-scheme: light dark; }
body { max-width: 46rem; margin: 2rem auto; padding: 0 1rem; font: 16px/1.55 system-ui, sans-serif; background: #fff; color: #1d2430; }
@media (prefers-color-scheme: dark) { body { background: #14181f; color: #e6e9ef; } pre, code, blockquote, .tool { background: #1e242e; } }
h1 { font-size: 1.5rem; }
section { margin: 1.5rem 0; padding-bottom: .5rem; border-bottom: 1px solid #8884; }
section > h2 { margin: 0 0 .5rem; font-size: .8rem; letter-spacing: .06em; text-transform: uppercase; color: #2a7a5a; }
section.you > h2 { color: #4a5a8a; }
pre { overflow-x: auto; padding: .75rem; background: #f3f5f8; border-radius: .4rem; }
code { padding: .1rem .3rem; background: #f3f5f8; border-radius: .25rem; font-family: ui-monospace, Consolas, monospace; font-size: .9em; }
pre code { padding: 0; background: none; }
blockquote { margin: .5rem 0; padding: .1rem .9rem; border-left: 3px solid #8886; background: #f3f5f8; }
table { border-collapse: collapse; } th, td { padding: .3rem .6rem; border: 1px solid #8886; } .center { text-align: center; } .right { text-align: right; }
.tool { margin: .5rem 0; padding: .5rem .75rem; background: #f3f5f8; border-left: 3px solid #8886; font-size: .85rem; white-space: pre-wrap; }
.note { color: #667; font-size: .85rem; font-style: italic; }
`;

/** The whole page. `lang` is the language of the interface (the `lang` attribute of the page). */
export function toHtml(title: string, messages: (ExportedMessage & { images?: unknown[] })[], labels: HtmlLabels, lang: string): string {
  const parts: string[] = [];
  for (const message of messages) {
    const text = (message.content ?? "").trim();
    if (message.role === "user" && text) {
      const pictures = message.images?.length ?? 0;
      parts.push(
        `<section class="you"><h2>${escapeHtml(labels.you)}</h2>${blocks(parseMarkdown(text))}${pictures ? `<p class="note">${escapeHtml(labels.images.replace("{}", String(pictures)))}</p>` : ""}</section>`,
      );
    } else if (message.role === "assistant") {
      const called = (message.tool_calls ?? []).map((call) => call.function?.name ?? "?");
      if (text) parts.push(`<section class="lutin"><h2>${escapeHtml(labels.lutin)}</h2>${blocks(parseMarkdown(text))}</section>`);
      else if (called.length) parts.push(`<p class="note">${escapeHtml(labels.tool + " " + called.join(", "))}</p>`);
    } else if (message.role === "tool" && text) {
      const cut = text.length > TOOL_MAX ? firstCharacters(text, TOOL_MAX) + " […]" : text;
      parts.push(`<div class="tool"><strong>${escapeHtml(labels.tool + " " + (message.tool_name ?? ""))}</strong>\n${escapeHtml(cut)}</div>`);
    }
  }
  return [
    "<!DOCTYPE html>",
    `<html lang="${escapeHtml(lang)}">`,
    "<head>",
    '<meta charset="utf-8">',
    `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">`,
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    `<title>${escapeHtml(title)}</title>`,
    `<style>${STYLE}</style>`,
    "</head>",
    "<body>",
    `<h1>${escapeHtml(title)}</h1>`,
    ...parts,
    "</body>",
    "</html>",
    "",
  ].join("\n");
}
