import { beforeEach, describe, expect, it, vi } from "vitest";

const calls: { method: string; path: string; body?: unknown }[] = [];
vi.mock("./api", () => ({
  ApiError: class extends Error {},
  api: vi.fn(async (method: string, path: string, body?: unknown) => {
    calls.push({ method, path, body });
    return path === "/models" ? { current: "", models: [] } : {};
  }),
}));

import { api } from "./api";
import { parse } from "./slash";
import { runSlashCommand, type SlashContext } from "./slash_run";

function context(more: Partial<SlashContext> = {}): SlashContext {
  return {
    draft: "/x",
    commandNotice: "",
    commandRunning: false,
    showHelp: false,
    renaming: false,
    models: null,
    changesTick: 0,
    conversation: { id: "c1" } as SlashContext["conversation"],
    where: "",
    busy: false,
    meterContext: null,
    meterSpeed: null,
    guarded: async (action) => {
      await action();
    },
    send: async () => undefined,
    startNew: () => undefined,
    stop: async () => undefined,
    regenerate: () => undefined,
    startRename: () => undefined,
    saveRename: async () => undefined,
    togglePin: async () => undefined,
    remove: () => undefined,
    reloadConversation: async () => undefined,
    changeOptions: async () => true,
    onchanged: () => undefined,
    refreshCommands: async () => undefined,
    ...more,
  } as SlashContext;
}

const run = (text: string, ctx: SlashContext): Promise<void> => runSlashCommand(parse(text)!, ctx);

describe("the « / » commands", () => {
  beforeEach(() => {
    calls.length = 0;
    (globalThis as { location?: { hash: string } }).location = { hash: "" };
  });

  it("say an option is set only when the server kept it", async () => {
    const refused = context({ changeOptions: async () => false });
    await run("/web off", refused);
    expect(refused.commandNotice).toBe("");
    expect(refused.draft).toBe("/x"); // the command stays in the box, the problem says why
    const kept = context();
    await run("/web off", kept);
    expect(kept.commandNotice).toContain("web off");
  });

  it("say that they work, let the person write meanwhile and keep it, and run once", async () => {
    let answer: (value: unknown) => void = () => undefined;
    vi.mocked(api).mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    const ctx = context({ draft: "/compact" });
    const first = run("/compact", ctx);
    expect(ctx.draft).toBe("");
    expect(ctx.commandNotice).toContain("compact");
    ctx.draft = "/test";
    await run("/test", ctx); // refused: the first one has not ended
    expect(calls).toEqual([]);
    expect(ctx.draft).toBe("/test");
    ctx.draft = "written meanwhile";
    answer({ before: 9, after: 2 });
    await first;
    expect(ctx.draft).toBe("written meanwhile");
    expect(ctx.commandNotice).toContain("9");
    expect(ctx.commandRunning).toBe(false);
  });

  it("come back in the field when they are refused, and say nothing over another conversation", async () => {
    const guarded = (action: () => Promise<void>): Promise<void> => action().catch(() => undefined);
    vi.mocked(api).mockRejectedValueOnce(new Error("no"));
    const refused = context({ draft: "/compact", guarded });
    await run("/compact", refused);
    expect([refused.draft, refused.commandNotice]).toEqual(["/compact", ""]);
    let open = "c1";
    const left = context({ draft: "/compact" });
    Object.defineProperty(left, "conversation", { get: () => ({ id: open }) });
    const running = run("/compact", left);
    open = "c2";
    left.commandNotice = "";
    await running;
    expect(left.commandNotice).toBe("");
  });

  it("send what a command of the project says, and leave what was typed meanwhile", async () => {
    const sent: (string | undefined)[] = [];
    const send = async (text?: string): Promise<void> => void sent.push(text);
    vi.mocked(api).mockResolvedValueOnce({ text: "Do the review" });
    const ctx = context({ draft: "/review", send });
    const running = runSlashCommand(parse("/review", ["review"])!, ctx);
    ctx.draft = "written meanwhile";
    await running;
    expect(sent).toEqual(["Do the review"]);
    expect(ctx.draft).toBe("written meanwhile");
  });

  it("do not change the options of a conversation another machine holds", async () => {
    let asked = false;
    const remote = context({ where: "m2", changeOptions: async () => (asked = true) });
    await run("/think on", remote);
    await run("/mode chat", remote);
    expect(asked).toBe(false);
  });

  it("choose a model of this machine, and open the measures for the speed", async () => {
    await run("/model qwen3:8b", context());
    expect(calls.find((call) => call.method === "PATCH")?.body).toEqual({ model: "qwen3:8b", machine: "" });
    await run("/speed", context());
    expect(location.hash).toBe("#/models/measures");
  });
});
