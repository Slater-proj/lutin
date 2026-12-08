import { describe, expect, it } from "vitest";
import { exportHtmlName, toHtml } from "./export_html";

const LABELS = { you: "You", lutin: "Lutin", tool: "Tool", images: "{} image(s) not included" };

const page = (messages: Parameters<typeof toHtml>[1], title = "Facturation"): string => toHtml(title, messages, LABELS, "en");

describe("the HTML export of a conversation", () => {
  it("names the file after the title and the day", () => {
    expect(exportHtmlName("Réécrire la facturation !", new Date("2026-11-18T10:00:00Z"))).toBe("conversation-reecrire-la-facturation-2026-11-18.html");
  });

  it("is one self-contained document: inline style, no script, nothing fetched", () => {
    const html = page([
      { role: "user", content: "Bonjour" },
      { role: "assistant", content: "Voici **un point** et [un lien](https://example.org/a?b=1&c=2)." },
    ]);
    expect(html.startsWith("<!DOCTYPE html>")).toBe(true);
    expect(html).toContain('<html lang="en">');
    expect(html).toContain("<style>");
    expect(html).toContain("Content-Security-Policy");
    expect(html).toContain("default-src 'none'");
    expect(html).not.toMatch(/<script|<link|<img|<iframe|<object|<embed|@import|url\(/i);
    expect(html).toContain("<strong>un point</strong>");
    expect(html).toContain('href="https://example.org/a?b=1&amp;c=2"');
    expect(html).toContain('rel="noopener noreferrer"');
  });

  it("never lets the content run as markup", () => {
    const hostile = '<script>alert(1)</script><img src=x onerror=alert(2)> "quote" & <b>bold</b>';
    const html = page(
      [
        { role: "user", content: hostile },
        { role: "assistant", content: hostile + "\n\n```html\n<script>x()</script>\n```\n\n| a | b |\n|---|---|\n| <i>c</i> | d |" },
        { role: "tool", tool_name: "<b>lire</b>", content: hostile },
        { role: "assistant", content: "", tool_calls: [{ function: { name: "<u>x</u>" } }] },
      ],
      '<script>alert("t")</script>',
    );
    expect(html).not.toContain("<script>");
    expect(html).not.toMatch(/<img/i);
    expect(html).not.toContain("<b>bold</b>");
    expect(html).not.toContain("<i>c</i>");
    expect(html).not.toContain("<u>x</u>");
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).toContain("&lt;script&gt;alert(&quot;t&quot;)&lt;/script&gt;");
  });

  it("drops a link that is not http, https or mailto, and escapes the ones it keeps", () => {
    const html = page([{ role: "assistant", content: '[x](javascript:alert(1)) [y](https://e.org/"onmouseover="z) [m](mailto:a@b.c)' }]);
    expect(html).not.toMatch(/href="javascript/i);
    expect(html).not.toContain('"onmouseover="');
    expect(html).toContain('href="mailto:a@b.c"');
  });

  it("keeps the code, lists, quotes and tables readable", () => {
    const html = page([
      { role: "assistant", content: "# Titre\n\n- un\n- deux\n\n> cité\n\n```python\nprint('a < b')\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |" },
    ]);
    expect(html).toContain("<h2>Titre</h2>");
    expect(html).toContain("<li>");
    expect(html).toContain("<blockquote>");
    expect(html).toContain("<pre><code");
    expect(html).toContain("print(&#39;a &lt; b&#39;)");
    expect(html).toContain("<table>");
  });

  it("says which tools were called, cuts long results, hides reasoning and system messages, and says that pictures are not included", () => {
    const html = page([
      { role: "user", content: "Lis a.py", images: ["a", "b"] } as never,
      { role: "assistant", content: "", tool_calls: [{ function: { name: "lire" } }] },
      { role: "tool", tool_name: "lire", content: "x".repeat(1300) },
      { role: "assistant", content: "Voilà.", thinking: "secret reasoning" } as never,
      { role: "system", content: "never shown" },
    ]);
    expect(html).toContain("Tool lire");
    expect(html).toContain(" […]");
    expect(html).toContain("2 image(s) not included");
    expect(html).not.toContain("secret reasoning");
    expect(html).not.toContain("never shown");
  });
});
