import { describe, expect, it } from "vitest";
import { inkOn, previewOf } from "./creation_preview";

const said = (preview: ReturnType<typeof previewOf>): string => JSON.stringify(preview);

describe("the picture of a document", () => {
  it("shows its words without the marks of Markdown, and not its title twice", () => {
    const preview = previewOf("document", "# A hedge\n\nPlant it in **autumn**.\n\n- hazel\n- [x] holly\n\n| Plant | Height |\n|---|---:|\n| Hazel | 4 m |", "A hedge");
    expect(preview.lines).toEqual([
      { kind: "text", text: "Plant it in autumn." },
      { kind: "item", text: "hazel" },
      { kind: "tick", text: "holly", done: true },
      { kind: "row", cells: ["Plant", "Height"] },
      { kind: "row", cells: ["Hazel", "4 m"] },
    ]);
  });
});

describe("the picture of a page", () => {
  const PAGE = `<!doctype html><html><head><title>Shop</title><style>
    :root { --bg: #0b1b2b; } body { margin: 0; background: var(--bg); } button { background: #ff8800; color: red }</style>
    <script>alert("no <b>script</b>")</script></head><body onload="steal()"><h1>Fresh &amp; local</h1><p>Open <b>every</b> day</p>
    <input placeholder="Your e-mail" onfocus="x()"><button onclick="buy()">Order</button><img src="https://example.org/a.png"><ul><li>One</li></ul>
    <table><tr><td>a</td><td>b</td></tr></table></body></html>`;

  it("is its text, its buttons and its colours: no tag, no script, no address", () => {
    const preview = previewOf("page", PAGE, "Shop");
    expect(preview.lines).toEqual([
      { kind: "title", text: "Fresh & local" },
      { kind: "text", text: "Open every day" },
      { kind: "field", text: "Your e-mail" },
      { kind: "button", text: "Order" },
      { kind: "picture" },
      { kind: "item", text: "One" },
      { kind: "row", cells: ["a", "b"] },
    ]);
    expect(preview.paper).toEqual({ background: "#0b1b2b", ink: "#ffffff", accent: "#ff8800", onAccent: "#000000" });
    expect(said(preview)).not.toMatch(/<|script|alert|steal|example\.org|onclick/);
  });

  it("stays clean wherever the text is cut", () => {
    for (let end = 0; end < PAGE.length; end += 7) expect(said(previewOf("page", PAGE.slice(0, end), "Shop"))).not.toMatch(/<\/?[a-z]|alert|steal|example\.org|onclick|margin/);
  });

  it("takes no colour it cannot read", () => {
    expect(previewOf("page", "<style>body{background:url(https://x.y/z)}</style><p>a</p>", "").paper).toBeNull();
    expect(previewOf("page", "<style>body{background:linear-gradient(90deg,#fff,#000)}</style>", "").paper?.background).toBe("#ffffff");
    expect([inkOn("#ffffff"), inkOn("#000000"), inkOn("#126a57")]).toEqual(["#000000", "#ffffff", "#ffffff"]);
  });
});

describe("the picture of a diagram", () => {
  it("is its first boxes, by their label, without what is written on the links", () => {
    const boxes = previewOf("diagram", "graph TD\n  A[Start] --> B{Is it dry?}\n  B -->|yes| C[Water it]\n  B -->|no| D((Wait))\n  style A fill:#f00", "").boxes;
    expect(boxes.map((box) => box.label)).toEqual(["Start", "Is it dry?", "Water it", "Wait"]);
  });

  it("knows who speaks in a sequence, and the slices of a pie", () => {
    expect(previewOf("diagram", "sequenceDiagram\n  participant P as Person\n  P->>Lutin: A question about B\n  Lutin-->>P: An answer", "").boxes.map((box) => box.label)).toEqual(["Person", "Lutin"]);
    expect(previewOf("diagram", 'pie title Time\n  "Sleep" : 30\n  "Work" : 10', "").boxes).toEqual([{ label: "Sleep", share: 0.75 }, { label: "Work", share: 0.25 }]);
  });
});

describe("the picture of code", () => {
  it("keeps every character of its first lines, with a tone for each piece", () => {
    const source = 'def sort(folder):  # by year\n    return "2026" + 12';
    const { code } = previewOf("code", source, "sort");
    expect(code.map((line) => line.map((piece) => piece.text).join("")).join("\n")).toBe(source);
    expect(code[0][0]).toEqual({ text: "def", tone: "keyword" });
    expect(code[0].at(-1)).toEqual({ text: "# by year", tone: "comment" });
    expect(code[1].map((piece) => piece.tone)).toEqual(["plain", "keyword", "plain", "string", "plain", "number"]);
  });
});
