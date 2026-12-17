import { beforeEach, describe, expect, it, vi } from "vitest";

const calls: { method: string; path: string; body?: unknown }[] = [];
vi.mock("./api", () => ({
  ApiError: class extends Error {},
  api: vi.fn(async (method: string, path: string, body?: unknown) => {
    calls.push({ method, path, body });
    return path === "/models" ? { current: "", models: [] } : {};
  }),
}));

import { parse } from "./slash";
import { runSlashCommand, type SlashContext } from "./slash_run";

function context(more: Partial<SlashContext> = {}): SlashContext {
  return {
    draft: "/x",
    commandNotice: "",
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
