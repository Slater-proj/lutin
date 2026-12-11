// One theme everywhere (docs/v2/PLAN_2_2.md §3.8): every colour, shadow, duration and curve of a screen comes from styles/tokens.css, and what
// moves follows the rules of motion. Read from the sources, so a new screen that writes a raw value fails here before anyone sees it.
import { describe, expect, it } from "vitest";

const COMPONENTS: Record<string, string> = import.meta.glob("../**/*.svelte", { query: "?raw", import: "default", eager: true });
const SHEETS: Record<string, string> = import.meta.glob("../styles/*.css", { query: "?raw", import: "default", eager: true });

// The drawing of Lutin's face is the logo's own (src/lutin/web/logo.svg): its colours and the timing of its moods are its character.
const OWN_DRAWING = new Set(["../components/LutinFace.svelte"]);
// A blur behind a small floating control only; never behind a large area (a dialog that opens may, once).
const MAY_BLUR = new Set(["../components/ToBottom.svelte"]);
// What a transition may change: what moves through transform and opacity, and colours. Never a size, a place, a shadow or a filter.
const MAY_TRANSITION = new Set(["opacity", "transform", "color", "background-color", "border-color", "outline-color", "fill", "stroke", "none", "all"]);

function styleOf(name: string, source: string): string {
  const css = name.endsWith(".css") ? source : [...source.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join("\n");
  return css.replace(/\/\*[\s\S]*?\*\//g, ""); // comments name values freely
}

function styles(): [string, string][] {
  return [...Object.entries(COMPONENTS), ...Object.entries(SHEETS)]
    .filter(([name]) => !name.endsWith("/tokens.css"))
    .map(([name, source]): [string, string] => [name, styleOf(name, source)]);
}

function declarations(css: string, property: RegExp): string[] {
  return [...css.matchAll(new RegExp("(?:^|[;{\\s])(" + property.source + ")\\s*:\\s*([^;}]+)", "g"))].map((m) => m[2].trim());
}

const withoutVars = (value: string): string => value.replace(/var\([^()]*\)/g, "").replace(/calc\([^()]*\)/g, "");

describe("the theme of the interface", () => {
  it("is read from the sources", () => {
    expect(Object.keys(COMPONENTS).length).toBeGreaterThan(100);
    expect(Object.keys(SHEETS)).toContain("../styles/tokens.css");
  });

  it("writes no raw colour outside the tokens", () => {
    const raw = styles()
      .filter(([name]) => !OWN_DRAWING.has(name))
      .flatMap(([name, css]) => [...css.matchAll(/#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|light-dark|oklch)\(/g)].map((m) => name + ": " + m[0]));
    expect(raw).toEqual([]);
  });

  it("writes no raw duration or curve outside the tokens", () => {
    const raw = styles()
      .filter(([name]) => !OWN_DRAWING.has(name))
      .flatMap(([name, css]) =>
        declarations(css, /transition(?:-duration|-delay|-timing-function)?|animation(?:-duration|-delay|-timing-function)?/).filter((value) => /(?:^|[\s,(])\.?\d[\d.]*m?s\b|cubic-bezier\(|linear\(|steps\(/.test(withoutVars(value))).map((value) => name + ": " + value),
      );
    expect(raw).toEqual([]);
  });

  it("moves only transform and opacity, and changes only colours", () => {
    const wrong = styles().flatMap(([name, css]) =>
      [...declarations(css, /transition/), ...declarations(css, /transition-property/)].flatMap((value) =>
        value
          .replace(/!important/, "")
          .replace(/\([^()]*\)/g, "()") // the commas of a curve or a var() do not separate transitions
          .split(",")
          .map((part) => part.trim().split(/\s+/)[0])
          .filter((property) => property && !property.startsWith("var(") && !MAY_TRANSITION.has(property))
          .map((property) => name + ": " + property),
      ),
    );
    expect(wrong).toEqual([]);
  });

  it("blurs nothing large", () => {
    const blurs = styles()
      .filter(([name, css]) => /backdrop-filter\s*:\s*blur|filter\s*:\s*blur/.test(css) && !MAY_BLUR.has(name))
      .map(([name]) => name);
    expect(blurs).toEqual([]);
  });

  it("loops only in what shows that Lutin works", () => {
    // An infinite animation is allowed only at the beat of work (--motion-working) or in the face's « thinking » mood; the browser test of the idle page
    // (tests/test_web_app_motion.py) checks that none of them runs while Lutin waits.
    const loops = styles().flatMap(([name, css]) =>
      declarations(css, /animation/)
        .filter((value) => /\binfinite\b/.test(value) && !value.includes("var(--motion-working)"))
        .map((value) => name + ": " + value),
    );
    expect(loops).toEqual(["../components/LutinFace.svelte: search 2.6s ease-in-out infinite", "../components/LutinFace.svelte: blink 3.1s infinite", "../components/LutinFace.svelte: twinkle 1.3s ease-in-out infinite"]);
  });

  it("gives every theme and motion level its rule", () => {
    const tokens = SHEETS["../styles/tokens.css"];
    const base = SHEETS["../styles/base.css"];
    for (const name of ["--motion-fast", "--motion-base", "--motion-slow", "--ease-standard", "--ease-spring", "--motion-rise", "--shadow-1", "--shadow-2", "--shadow-3", "--color-warning", "--color-scrim"]) {
      expect(tokens).toContain(name + ":");
    }
    expect(tokens).toMatch(/--motion-slow:\s*320ms/); // the longest movement
    expect(base).toContain(':root[data-motion="reduced"] *');
    expect(base).toContain(':root[data-motion="none"] *');
    expect(base).toContain(":root[data-hidden] *");
  });
});
