// The formulas drawn by KaTeX (ADR 0058), loaded on demand by math.ts. KaTeX places its pieces with inline styles, which the policy of the page refuses in
// markup: the formula is therefore built as elements (`katex.render`), whose styles are set one by one through the DOM, and never as a string of HTML.
// Beside it, KaTeX writes the same formula in MathML, which screen readers read.
import katex, { type KatexOptions } from "katex";
import "katex/dist/katex.min.css";

const MAX_LENGTH = 4000;
const MAX_DEPTH = 40;
// A definition could make a short formula grow without end.
const REFUSED = /\\(?:[gex]?def|let|futurelet|global|long|(?:(?:re)?new|provide)command)(?![A-Za-z])/;

// Models write formulas for a whole LaTeX document: what has no sense here is left out, and environments that number their lines or need a line of their own
// become the one that looks the same.
const ENVIRONMENTS: Record<string, [display: string, inline: string]> = {
  align: ["align*", "aligned"], split: ["split", "aligned"], eqnarray: ["align*", "aligned"], gather: ["gather*", "gathered"], multline: ["gather*", "gathered"],
  equation: ["equation*", "gathered"], alignat: ["alignat*", "alignedat"],
};

type Expander = { consumeArgs: (count: number) => unknown };
/** Leaves out the next `count` arguments of a command, and writes `instead` in its place: what follows stays. */
const without = (count: number, instead = "") => (expander: object): string => {
  (expander as Expander).consumeArgs(count);
  return instead;
};

function options(display: boolean): KatexOptions {
  return {
    displayMode: display,
    output: "htmlAndMathml",
    throwOnError: true, // caught below: the source is shown, not an error in red
    strict: "ignore",
    trust: () => {
      throw new Error("links, pictures and HTML have no place in a formula"); // refused as a whole: KaTeX would otherwise draw the name of the command
    },
    maxExpand: 1000,
    maxSize: 20,
    // A new object each time: KaTeX writes in it. The colours of the tokens are the only ones: one chosen by a model may not be readable on the theme in use.
    macros: {
      "\\label": without(1),
      "\\vspace": without(1),
      "\\color": without(1),
      "\\textcolor": without(1),
      "\\colorbox": without(1, "\\fbox"),
      "\\fcolorbox": without(2, "\\fbox"),
      "\\pmb": "\\boldsymbol{#1}", // KaTeX writes a style attribute for this one
      "\\mbox": "\\text{#1}",
      "\\intertext": "\\text{#1}",
      "\\ensuremath": "{#1}",
      "\\displaylines": "\\begin{gathered}#1\\end{gathered}",
      "\\centering": "",
      ...(display ? {} : { "\\tag": without(1) }),
    },
  };
}

function tooDeep(source: string): boolean {
  let depth = 0;
  for (const character of source) {
    if (character === "{") depth += 1;
    else if (character === "}") depth -= 1;
    if (depth > MAX_DEPTH) return true;
  }
  return false;
}

/** Gives the formula to `make`, one of the two ways KaTeX writes it, and null when it cannot be read. */
export function attempt<T>(source: string, display: boolean, make: (tex: string, options: KatexOptions) => T): T | null {
  if (!source.trim() || source.length > MAX_LENGTH || REFUSED.test(source) || tooDeep(source)) return null;
  const tex = source
    .replace(/\\(begin|end)\{([a-z]+)\*?\}/g, (whole, edge: string, name: string) => (Object.hasOwn(ENVIRONMENTS, name) ? `\\${edge}{${ENVIRONMENTS[name][display ? 0 : 1]}}` : whole))
    .replace(/(\\[\s\S])|%/g, (_, escaped?: string) => escaped ?? "\\%"); // a percent sign: read as a comment, it would hide what follows it
  // Aligned lines are often written without their environment.
  for (const written of tex.includes("&") ? [tex, `\\begin{aligned}${tex}\\end{aligned}`] : [tex]) {
    try {
      return make(written, options(display));
    } catch {
      // not a formula KaTeX reads
    }
  }
  return null;
}

export function draw(source: string, display: boolean): Element | null {
  return attempt(source, display, (tex, how) => {
    const host = document.createElement("span");
    katex.render(tex, host, how);
    return host.firstElementChild;
  });
}

/** The two fonts of nearly every formula, before the first is drawn: its letters do not appear after it. */
export async function fonts(): Promise<void> {
  await Promise.allSettled(["1em KaTeX_Main", "italic 1em KaTeX_Math"].map((font) => document.fonts.load(font)));
}
