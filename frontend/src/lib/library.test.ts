import { describe, expect, it } from "vitest";
import { bestVariant, canDownload, checkPath, downloadBody, downloadLabel, downloadPath, entryKey, installedPath, nameHere, recommendedPath, removePath, searchPath, shortName, sizesShown, variantsPath } from "./library";

describe("paths", () => {
  it("encode the engine, the words and the repository", () => {
    expect(searchPath("llamacpp", { words: " qwen 3 " })).toBe("/engines/llamacpp/models/search?q=qwen+3&page=1");
    expect(variantsPath("llamacpp", "author/Qwen3-GGUF")).toBe("/engines/llamacpp/models/variants?ref=author%2FQwen3-GGUF");
    expect(downloadPath("a b")).toBe("/engines/a%20b/models/downloads");
    expect(removePath("ollama", "qwen3:8b")).toBe("/engines/ollama/models/qwen3%3A8b");
    expect([installedPath("colibri"), recommendedPath("colibri"), checkPath("colibri")]).toEqual(["/engines/colibri/models", "/engines/colibri/models/recommended", "/engines/colibri/models/check"]);
  });

  it("send the order, the other authors and a capability only when they are asked", () => {
    expect(searchPath("lmstudio", { words: "", page: 2, order: "recent", community: false })).toBe("/engines/lmstudio/models/search?q=&page=2");
    expect(searchPath("lmstudio", { words: "gemma", order: "popular", community: true })).toBe("/engines/lmstudio/models/search?q=gemma&page=1&order=popular&community=1");
    expect(searchPath("ollama", { words: "", capability: "vision" })).toBe("/engines/ollama/models/search?q=&page=1&capability=vision");
  });
});

describe("canDownload", () => {
  it("refuses only what the server refuses, whatever the fit", () => {
    expect(canDownload({ download: { possible: false, reason: "Too big for this machine." } })).toBe(false);
    expect(canDownload({ download: { possible: true, reason: "" } })).toBe(true);
  });
});

describe("downloadBody", () => {
  it("carries the repository, the file and the confirmation", () => {
    expect(downloadBody("a/b", "m-q4.gguf", false)).toEqual({ ref: "a/b", revision: "m-q4.gguf", confirm: false });
    expect(downloadBody("a/b", "m-q4.gguf", true).confirm).toBe(true);
    expect(downloadBody("qwen3:8b", "", true)).toEqual({ ref: "qwen3:8b", confirm: true });
  });

  it("is said with its precision", () => {
    expect(downloadLabel("a/b", "Q4_K_M")).toBe("a/b @ Q4_K_M");
    expect(downloadLabel("qwen3:8b", "")).toBe("qwen3:8b");
    expect(downloadLabel("qwen3:8b-q8_0", "q8_0")).toBe("qwen3:8b-q8_0");
  });
});

describe("shortName", () => {
  it("drops the author and the GGUF suffix", () => {
    expect(shortName("author/Qwen3-8B-GGUF")).toBe("Qwen3-8B");
    expect(shortName("bartowski/gemma_gguf")).toBe("gemma");
    expect(shortName("noauthor")).toBe("noauthor");
    expect(shortName("a/GGUF")).toBe("GGUF");
  });
});

describe("the Ollama library filters", () => {
  it("asks the server for the uncensored models only when the box is ticked", () => {
    expect(searchPath("llamacpp", { words: "qwen", uncensored: true })).toBe("/engines/llamacpp/models/search?q=qwen&page=1&uncensored=1");
    expect(searchPath("llamacpp", { words: "qwen", uncensored: false })).toBe("/engines/llamacpp/models/search?q=qwen&page=1");
    expect(recommendedPath("ollama", true)).toBe("/engines/ollama/models/recommended?uncensored=1");
    expect(recommendedPath("ollama")).toBe("/engines/ollama/models/recommended");
  });

  it("keeps the tight sizes and hides the too big ones only when asked", () => {
    const sizes = [{ size: "4b", fit: { level: "good" } }, { size: "27b", fit: { level: "tight" } }, { size: "70b", fit: { level: "too_big" } }, { size: "1b", fit: null }];
    expect(sizesShown(sizes, true).map((s) => s.size)).toEqual(["4b", "27b", "1b"]);
    expect(sizesShown(sizes, false)).toHaveLength(4);
  });
});

describe("entryKey", () => {
  it("tells apart two files of one repository", () => {
    expect(entryKey({ id: "a/b", revision: "q2.gguf" })).not.toBe(entryKey({ id: "a/b", revision: "q8.gguf" }));
  });
});

describe("bestVariant", () => {
  const v = (size: number, level: string, possible = true, installed = false) => ({ size_gb: size, fit: { level, text: "" }, download: { possible, reason: "" }, installed });
  it("takes the heaviest precision that runs well here and can be downloaded", () => {
    expect(bestVariant([v(4, "comfortable"), v(9, "good"), v(14, "tight"), v(30, "too_big")])?.size_gb).toBe(9);
    expect(bestVariant([v(4, "comfortable"), v(9, "good", false)])?.size_gb).toBe(4);
    expect(bestVariant([v(4, "comfortable", true, true), v(6, "comfortable")])?.size_gb).toBe(6);
  });
  it("never advises a file too small to hold the model: a part of it (2.0.0rc1 advised the 2 GB multi-token prediction head of a 35B model)", () => {
    expect(bestVariant([v(2, "comfortable"), v(36, "too_big")], 35)).toBeNull();
    expect(bestVariant([v(2, "comfortable"), v(5.2, "good")], 35)?.size_gb).toBe(5.2); // about 1.2 bits a parameter: a real IQ1 file
    expect(bestVariant([v(2, "comfortable")], null)?.size_gb).toBe(2); // the size of the model unknown: nothing to compare with
  });
  it("advises nothing when nothing runs well (the machine not measured yet: no verdict)", () => {
    expect(bestVariant([v(14, "tight"), { size_gb: 5, fit: null, download: { possible: true, reason: "" }, installed: false }])).toBeNull();
  });
});

describe("the name to give the server", () => {
  it("is the one of the engine once the model is here, the one of the list before", () => {
    const repository = { id: "owner/Model-GGUF", installed_as: "Model-Q4_K_M" };
    expect(nameHere({ ...repository, installed: true })).toBe("Model-Q4_K_M");
    expect(nameHere({ ...repository, installed: false })).toBe("owner/Model-GGUF");
    expect(nameHere({ id: "qwen3:8b", installed: true, installed_as: "" })).toBe("qwen3:8b");
  });
});
