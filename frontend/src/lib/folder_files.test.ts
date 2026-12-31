import { describe, expect, it } from "vitest";
import { above, downloadUrl, folderOf, folderPath, iconOf, showUrl } from "./folder_files";

describe("the files of a project", () => {
  it("leads back to each folder above, never above where the list starts", () => {
    expect(above("a/b", "")).toEqual([{ name: "a", path: "a" }, { name: "b", path: "a/b" }]);
    expect(above("conversations/jeu-1/img", "conversations/jeu-1")).toEqual([{ name: "img", path: "conversations/jeu-1/img" }]);
    expect(above("", "")).toEqual([]);
    expect(folderOf("a/b/c.txt")).toBe("a/b");
    expect(folderOf("c.txt")).toBe("");
  });

  it("writes a name with accents or signs in an address", () => {
    expect(folderPath("jeu", "à b", "x&y")).toBe("/projects/jeu/folder?path=%C3%A0%20b&q=x%26y");
    expect(showUrl("jeu", "a#1.html")).toBe("/open/@jeu?path=a%231.html");
    expect(downloadUrl("jeu", "a.txt")).toBe("/api/v1/projects/jeu/folder/download?path=a.txt");
  });

  it("gives each kind its picture", () => {
    expect([iconOf("a.HTML"), iconOf("b.png"), iconOf("c.py"), iconOf("d.md"), iconOf("e.pdf")]).toEqual(["web", "eye", "code", "text", "file"]);
  });
});
