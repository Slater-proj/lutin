import { describe, expect, it } from "vitest";
import type { Attachment } from "./attachments";
import { createKeptFields, fieldKey, joined, joinedFiles, typedSince } from "./kept_fields";

const file = (id: string, state: Attachment["state"] = "ready"): Attachment => ({ key: "upload-" + id, kind: "document", name: id + ".txt", id, state });

function storage(full = false): Pick<Storage, "getItem" | "setItem"> & { text: string } {
  const kept = {
    text: "[]",
    getItem: () => kept.text,
    setItem: (_: string, value: string) => {
      if (full) throw new Error("QuotaExceededError");
      kept.text = value;
    },
  };
  return kept;
}

describe("what was written in a conversation and not sent yet", () => {
  it("is kept for each conversation, through a reload, and taken once", () => {
    const tab = storage();
    const fields = createKeptFields(tab);
    fields.keep(fieldKey("a", ""), { draft: "for A", files: [file("1"), file("", "uploading")], queue: ["next for A"] });
    fields.keep(fieldKey("a", "far"), { draft: "for the A of another machine", files: [], queue: [] });
    const reloaded = createKeptFields(tab);
    const taken = reloaded.take("a");
    expect([taken.draft, taken.files.map((one) => one.id), taken.queue]).toEqual(["for A", ["1"], ["next for A"]]);
    expect(reloaded.take("a").draft).toBe("");
    expect(createKeptFields(tab).take("far/a").draft).toBe("for the A of another machine");
  });

  it("holds what comes back without losing what was there", () => {
    const fields = createKeptFields(null);
    fields.keep("a", { draft: "typed since", files: [file("2")], queue: ["waits"] });
    fields.giveBack("a", { draft: "refused", files: [file("1"), file("2")], problem: "The server stopped." });
    fields.giveBack("a", { queue: ["answers"] });
    const taken = fields.take("a");
    expect(taken.draft).toBe("refused\n\ntyped since");
    expect(taken.files.map((one) => one.id)).toEqual(["1", "2"]);
    expect(new Set(taken.files.map((one) => one.key)).size).toBe(2);
    expect(taken.queue).toEqual(["waits", "answers"]);
    expect(taken.problem).toBe("The server stopped.");
  });

  it("keeps the edit of a message, and a file whose upload ends later", () => {
    const tab = storage();
    const fields = createKeptFields(tab);
    const going = { ...file("", "uploading"), key: "upload-7", name: "big.pdf" };
    const failing = { ...file("", "uploading"), key: "upload-8", name: "lost.pdf" };
    fields.keep("a", { draft: "under", files: [going, failing], edit: { from: 2, said: "Hello", draft: "Hello you", files: [] }, queue: [] });
    fields.settle("upload-7", { id: "id7", state: "ready" });
    fields.settle("upload-8", null, "The disk is full.");
    fields.settle("upload-9", { id: "nobody", state: "ready" });
    expect(createKeptFields(tab).take("a").files.map((one) => one.id)).toEqual(["id7"]);
    const taken = fields.take("a");
    expect(taken.files.map((one) => [one.id, one.state])).toEqual([["id7", "ready"]]);
    expect(taken.edit).toMatchObject({ from: 2, said: "Hello", draft: "Hello you" });
    expect(taken.problem).toBe("The disk is full.");
  });

  it("is bounded, and a full storage only loses the reload", () => {
    const tab = storage();
    const fields = createKeptFields(tab);
    for (let index = 0; index < 40; index += 1) fields.keep("c" + index, { draft: "x".repeat(50_000), files: [], queue: [] });
    expect(tab.text.length).toBeLessThanOrEqual(400_000);
    expect(fields.take("c0").draft).toBe("");
    expect(fields.take("c39").draft.length).toBe(50_000);
    const full = createKeptFields(storage(true));
    full.keep("a", { draft: "kept", files: [], queue: [] });
    expect(full.take("a").draft).toBe("kept");
  });

  it("ignores a storage it cannot read", () => {
    expect(createKeptFields({ getItem: () => "{broken", setItem: () => undefined }).take("a").draft).toBe("");
  });

  it("joins two texts, or gives the only one", () => {
    expect(joined("a", "b")).toBe("a\n\nb");
    expect(joined("", "b")).toBe("b");
    expect(joined("a", " ")).toBe("a");
    expect(joinedFiles([], [])).toEqual([]);
  });
});

describe("what is typed after Enter was pressed", () => {
  it("is what was added, or another text", () => {
    expect(typedSince("Once", "Once")).toBe("");
    expect(typedSince("Once", "Once and more")).toBe("and more");
    expect(typedSince("Once", "And then")).toBe("And then");
    expect(typedSince("Once", "")).toBe("");
  });
});
