import katex from "katex";
import { describe, expect, it } from "vitest";
import { takeTurns } from "./math";
import { attempt } from "./math_engine";

const markup = (source: string, display = false): string | null => attempt(source, display, (tex, options) => katex.renderToString(tex, options));

/** The MathML of a formula written short, to compare at a glance: tag[attributes](children) or tag:text. Boxes that only group one thing are left out. */
function math(source: string, display = false): string {
  const html = markup(source, display);
  if (html === null) return "null";
  const tags = /<semantics>([\s\S]*)<annotation/.exec(html)![1].matchAll(/<(\/?)([a-z]+)([^>]*)>|([^<]+)/g);
  type Node = { tag: string; attributes: string; children: Node[]; text: string };
  const root: Node = { tag: "", attributes: "", children: [], text: "" };
  const open = [root];
  for (const [, end, tag, attributes, text] of tags) {
    if (text !== undefined) open.at(-1)!.text += text.replace(/&gt;/g, ">").replace(/&lt;/g, "<").replace(/&amp;/g, "&").replace(/&#x27;/g, "'").normalize("NFC");
    else if (end) open.pop();
    else {
      const node: Node = { tag, attributes: [...attributes.matchAll(/([a-z]+)="([^"]*)"/g)].map((m) => m[1] + "=" + m[2]).join(","), children: [], text: "" };
      open.at(-1)!.children.push(node);
      if (!attributes.endsWith("/")) open.push(node);
    }
  }
  const show = (node: Node): string => {
    if (["mrow", "mstyle", "mpadded"].includes(node.tag) && node.children.length === 1) return show(node.children[0]);
    return node.tag + (node.attributes ? "[" + node.attributes + "]" : "") + (node.children.length ? "(" + node.children.map(show).join(" ") + ")" : node.text ? ":" + node.text : "");
  };
  const top = root.children[0];
  return top.tag === "mrow" && !top.attributes ? top.children.map(show).join(" ") : show(top);
}

describe("formulas", () => {
  it("reads letters, numbers and signs", () => {
    expect(math("x = 2a - 3.5")).toBe("mi:x mo:= mn:2 mi:a mo:− mn:3.5");
    expect(math("\\alpha \\le \\Omega \\times \\infty")).toBe("mi:α mo:≤ mi[mathvariant=normal]:Ω mo:× mi[mathvariant=normal]:∞");
    expect(math("f(x)")).toBe("mi:f mo[stretchy=false]:( mi:x mo[stretchy=false]:)");
    expect(math("50\\% \\neq \\$5")).toBe("mn:50 mi[mathvariant=normal]:% mo[mathvariant=normal]:≠ mi[mathvariant=normal]:$ mn:5");
  });

  it("writes what is above and below", () => {
    expect(math("x_i^2")).toBe("msubsup(mi:x mi:i mn:2)");
    expect(math("e^{i\\pi} + x^{}")).toBe("msup(mi:e mrow(mi:i mi:π)) mo:+ msup(mi:x mrow)");
    expect(math("f'(x) + g''")).toBe("msup(mi:f mo[mathvariant=normal,lspace=0em,rspace=0em]:′) mo[stretchy=false]:( mi:x mo[stretchy=false]:) mo:+ msup(mi:g mrow(mo[mathvariant=normal]:′ mo[mathvariant=normal]:′))");
    expect(math("x^2^3")).toBe("null");
    expect(math("{}^2 + \\displaystyle^3")).toBe("msup(mrow mn:2) mo:+ msup(mrow mn:3)");
    expect(math("^2")).toBe("msup(mrow mn:2)"); // as TeX: above nothing
  });

  it("puts limits above and below sums and limits on a line of their own, beside them in a sentence, and always beside integrals", () => {
    expect(math("\\sum_{i=1}^n i", true)).toBe("munderover(mo:∑ mrow(mi:i mo:= mn:1) mi:n) mi:i");
    expect(math("\\sum_{i=1}^n i")).toBe("msubsup(mo:∑ mrow(mi:i mo:= mn:1) mi:n) mi:i");
    expect(math("\\sum\\limits_{i} a")).toBe("munder(mo:∑ mi:i) mi:a");
    for (const display of [false, true]) expect(math("\\int_0^\\infty f", display)).toBe("msubsup(mo:∫ mn:0 mi[mathvariant=normal]:∞) mi:f");
    expect(math("\\lim_{x \\to 0} f(x)", true)).toBe("munder(mrow(mi:lim mo:\u2061) mrow(mi:x mo:→ mn:0)) mi:f mo[stretchy=false]:( mi:x mo[stretchy=false]:)");
  });

  it("reads fractions, roots and binomials, with or without braces", () => {
    expect(math("\\frac{a+b}{2}")).toBe("mfrac(mrow(mi:a mo:+ mi:b) mn:2)");
    expect(math("\\frac12 + \\dfrac ab")).toBe("mfrac(mn:1 mn:2) mo:+ mfrac(mi:a mi:b)");
    expect(math("\\sqrt{x} + \\sqrt[3]{y}")).toBe("msqrt(mi:x) mo:+ mroot(mi:y mn:3)");
    expect(math("\\binom{n}{k}")).toBe("mo[fence=true]:( mfrac[linethickness=0px](mi:n mi:k) mo[fence=true]:)");
  });

  it("tells a function from what it applies to", () => {
    expect(math("\\sin x")).toBe("mi:sin mo:\u2061 mi:x");
    expect(math("\\sin(x)")).toBe("mi:sin mo:\u2061 mo[stretchy=false]:( mi:x mo[stretchy=false]:)");
    expect(math("\\log_2 n")).toBe("msub(mrow(mi:log mo:\u2061) mn:2) mi:n");
    expect(math("\\operatorname{softmax}(z)")).toBe("mi[mathvariant=normal]:softmax mo:\u2061 mo[stretchy=false]:( mi:z mo[stretchy=false]:)");
    expect(math("\\mathrm{d}x")).toBe("mi[mathvariant=normal]:d mi:x");
  });

  it("stretches the brackets of \\left and \\right, and gives \\big its size", () => {
    expect(math("\\left( \\frac{a}{b} \\right]")).toBe("mo[fence=true]:( mfrac(mi:a mi:b) mo[fence=true]:]");
    expect(math("\\left. x \\right|_0")).toBe("msub(mrow(mi:x mo[fence=true]:∣) mn:0)");
    expect(math("\\|v\\|_2")).toBe("mi[mathvariant=normal]:∥ mi:v msub(mi[mathvariant=normal]:∥ mn:2)");
    expect(math("\\big( a )")).toBe("mo[fence=false,stretchy=true,minsize=1.2em,maxsize=1.2em]:( mi:a mo[stretchy=false]:)");
    expect(math("\\left( x")).toBe("null");
  });

  it("writes styled letters", () => {
    expect(math("\\mathbb{R}^n")).toBe("msup(mi[mathvariant=double-struck]:R mi:n)");
    expect(math("\\mathbf{x} \\mathcal{L} \\mathfrak{g}")).toBe("mi[mathvariant=bold]:x mi[mathvariant=script]:L mi[mathvariant=fraktur]:g");
    expect(math("\\boldsymbol{\\beta} \\bm{x} \\pmb{x}")).toBe("mi[mathvariant=bold-italic]:β mi[mathvariant=bold-italic]:x mi[mathvariant=bold-italic]:x");
    expect(math("\\mathbf{\\Gamma}")).toBe("mi[mathvariant=bold]:Γ");
  });

  it("reads text, accents and spaces", () => {
    expect(math("x \\text{ if } y > 0")).toBe("mi:x mtext:\u00a0if\u00a0 mi:y mo:> mn:0");
    expect(math("\\mbox{a b}")).toBe("mtext:a\u00a0b");
    expect(math("\\hat{y} \\vec v \\overline{AB}")).toBe("mover[accent=true](mi:y mo:^) mover[accent=true](mi:v mo:\u20d7) mover[accent=true](mrow(mi:A mi:B) mo[stretchy=true]:‾)");
    expect(math("b\\quad c")).toBe("mi:b mspace[width=1em] mi:c");
    expect(math("\\underbrace{a+b}_{n}")).toBe("munder(munder(mrow(mi:a mo:+ mi:b) mo[stretchy=true]:⏟) mi:n)");
    expect(math("a \\not\\in B \\not= c")).toBe("mi:a mo:∉ mi:B mo:≠ mi:c");
  });

  it("lays out matrices, cases and aligned lines", () => {
    const rows = (source: string, display = false): string => math(source, display).replace(/mtable\[[^\]]*?columnalign=([^,\]]*)[^\]]*\]/g, "mtable[$1]");
    expect(rows("\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}")).toBe("mo[fence=true]:( mtable[center center](mtr(mtd(mi:a) mtd(mi:b)) mtr(mtd(mi:c) mtd(mi:d))) mo[fence=true]:)");
    expect(rows("\\begin{cases} 1 & x > 0 \\\\ 0 & \\text{otherwise} \\end{cases}")).toBe("mo[fence=true]:{ mtable[left left](mtr(mtd(mn:1) mtd(mrow(mi:x mo:> mn:0))) mtr(mtd(mn:0) mtd(mtext:otherwise)))");
    const lines = "mtable[right left](mtr(mtd(mi:a) mtd(mrow(mrow mo:= mi:b))) mtr(mtd(mrow) mtd(mrow(mrow mo:= mi:c))))";
    // the environments of a whole document, and none at all, give the same lines, in a sentence too; none of them numbers its lines
    for (const [open, close] of [["\\begin{aligned}", "\\end{aligned}"], ["\\begin{align}", "\\end{align}"], ["\\begin{align*}", "\\end{align*}"], ["\\begin{split}", "\\end{split}"], ["\\begin{eqnarray}", "\\end{eqnarray}"], ["", ""]]) {
      for (const display of [false, true]) {
        expect(rows(open + " a &= b \\\\ &= c " + close, display), open).toBe(lines);
        expect(markup(open + " a &= b \\\\ &= c " + close, display)).not.toContain("eqn-num");
      }
    }
    for (const name of ["gather", "multline", "gathered"]) for (const display of [false, true]) expect(rows(`\\begin{${name}} a \\\\ b \\end{${name}}`, display), name).toBe("mtable[center](mtr(mtd(mi:a)) mtr(mtd(mi:b)))");
    for (const display of [false, true]) expect(math("\\begin{equation} x \\label{eq:x} \\end{equation}", display)).toMatch(/^mtable\[[^\]]*\]\(mtr\(mtd\(mi:x\)\)\)$/);
    expect(math("a \\\\ b")).toBe("mi:a mspace[linebreak=newline] mi:b");
    expect(math("a \\\\[2pt] [b] \\\\")).toBe("mi:a mspace[linebreak=newline,height=0.2em] mo[stretchy=false]:[ mi:b mo[stretchy=false]:] mspace[linebreak=newline]");
    expect(math("\\begin{pmatrix} a \\end{bmatrix}")).toBe("null");
  });

  it("never guesses what it does not know", () => {
    for (const unknown of ["\\unknowncommand{x}", "\\ce{H2O}", "x }", "{x", "\\frac{a}", "a & b }", "\\begin{tikzpicture} \\end{tikzpicture}", "\\begin{constructor} \\end{constructor}", "\\right)", "", "   ", "x".repeat(4001), "{".repeat(100) + "}".repeat(100)]) {
      expect(math(unknown)).toBe("null");
      expect(math(unknown, true)).toBe("null");
    }
  });

  it("shows a percent sign, and what follows it", () => {
    expect(math("50% + x\\%")).toBe("mn:50 mi[mathvariant=normal]:% mo:+ mi:x mi[mathvariant=normal]:%");
  });

  it("leaves out the colours, the numbers and the names a formula gives itself, and keeps what they are about", () => {
    expect(math("\\color{red} x + \\textcolor{blue}{y} \\label{eq:1}")).toBe("mi:x mo:+ mi:y");
    expect(math("\\colorbox{red}{x} \\fcolorbox{red}{blue}{y}")).toBe("menclose[notation=box](mtext:x) menclose[notation=box](mtext:y)");
    expect(math("x \\tag{1}")).toBe("mi:x");
    expect(math("x \\tag{1}", true)).toContain("mtext:(1)"); // on a line of its own it has its place
  });

  it("refuses links, pictures, HTML and definitions", () => {
    for (const refused of ["\\href{http://x.org}{y}", "\\url{http://x.org}", "\\includegraphics{http://x.org/a.png}", "\\htmlClass{a}{b}", "\\htmlStyle{color: red}{b}", "\\def\\a{b}\\a", "\\gdef\\a{b}\\a", "\\newcommand{\\a}{b}\\a", "\\let\\a=b \\a"]) {
      expect(markup(refused), refused).toBeNull();
    }
    expect(math("\\leftarrow \\delta")).toBe("mo:← mi:δ"); // names that begin like them are not
  });

  it("keeps the source and the MathML beside the drawing, for those who listen, without a style attribute the page would refuse", () => {
    const html = markup("\\frac{\\pmb{a}}{b} \\fcolorbox{red}{blue}{y}", true)!;
    const [spoken, drawn] = html.split('<span class="katex-html" aria-hidden="true">');
    expect(spoken).toContain('<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">');
    expect(spoken).toContain('<annotation encoding="application/x-tex">');
    expect(spoken).not.toMatch(/\sstyle=/); // KaTeX sets those of the drawing one by one through the DOM, but writes those of the MathML as an attribute
    expect(drawn).toContain("mfrac");
  });
});

describe("many formulas at once", () => {
  function page(cost: number) {
    let clock = 0;
    const images: (() => void)[] = [];
    const done: number[] = [];
    const turn = takeTurns(() => clock, (run) => void images.push(run));
    const add = (n: number) => turn(() => {
      clock += cost;
      done.push(n);
    });
    return { add, done, images, next: () => images.shift()!() };
  }

  it("draws a few at once, before anything is shown", () => {
    const { add, done } = page(1);
    for (let n = 0; n < 5; n += 1) add(n);
    expect(done).toEqual([0, 1, 2, 3, 4]);
  });

  it("spreads the rest over the next images, in order, and all of them", () => {
    const { add, done, images, next } = page(3);
    for (let n = 0; n < 8; n += 1) add(n);
    expect(done).toEqual([0, 1, 2]);
    expect(images.length).toBe(1);
    next();
    expect(done).toEqual([0, 1, 2, 3, 4, 5]);
    next();
    expect(done).toEqual([0, 1, 2, 3, 4, 5, 6, 7]);
    expect(images.length).toBe(0);
  });

  it("leaves out a formula that is gone, and goes on after one that fails", () => {
    const { add, done, next } = page(9);
    add(0);
    const giveUp = add(1);
    add(2);
    giveUp();
    next();
    expect(done).toEqual([0, 2]);
  });
});
