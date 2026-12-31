import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { answerEnded, askBrowser, LONG_MS, noticeState, turnNotice } from "./answer_notice";
import { tabMark } from "./tab_mark.svelte";

let shown: { head: string; body?: string }[] = [];
let asked = 0;

function browser(permission: string, answer = permission, secure = true) {
  shown = [];
  asked = 0;
  tabMark.says = "";
  const kept = new Map<string, string>();
  class FakeNotification {
    static permission = permission;
    static requestPermission(): Promise<string> {
      asked += 1;
      FakeNotification.permission = answer;
      return Promise.resolve(answer);
    }
    onclick: (() => void) | null = null;
    constructor(head: string, options?: { body?: string }) {
      shown.push({ head, body: options?.body });
    }
  }
  const page = { hidden: true, documentElement: { lang: "en" } };
  vi.stubGlobal("Notification", FakeNotification);
  vi.stubGlobal("window", { isSecureContext: secure });
  vi.stubGlobal("document", page);
  vi.stubGlobal("localStorage", { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => kept.set(key, value), removeItem: (key: string) => kept.delete(key) });
  return page;
}

const longAgo = () => Date.now() - LONG_MS - 1;

describe("the notification of a long answer", () => {
  beforeEach(() => void browser("default", "granted"));
  afterEach(() => vi.unstubAllGlobals());

  it("is off until it is turned on, and the browser is asked only then", async () => {
    expect(noticeState()).toBe("off");
    answerEnded(longAgo(), "Trip");
    expect([shown.length, asked]).toEqual([0, 0]);
    expect(turnNotice(true)).toBe("waiting"); // kept before the browser is answered: it may never be
    expect(await askBrowser()).toBe("on");
    expect(asked).toBe(1);
    answerEnded(longAgo(), "Trip");
    expect(shown.map((one) => one.body)).toEqual(["Trip"]);
    expect(turnNotice(false)).toBe("off");
    answerEnded(longAgo(), "Trip");
    expect(shown.length).toBe(1);
  });

  it("is off when the browser already allowed it for something else", () => {
    browser("granted");
    expect(noticeState()).toBe("off");
  });

  it("says nothing of a short answer, or of one the person is looking at", async () => {
    const page = browser("default", "granted");
    turnNotice(true);
    await askBrowser();
    answerEnded(Date.now(), "Quick");
    page.hidden = false;
    answerEnded(longAgo(), "Seen");
    expect(shown).toEqual([]);
    expect(tabMark.says).toBe("");
  });

  it("is never refused: the tab says it when the browser does not", () => {
    for (const permission of ["default", "denied"]) {
      browser(permission);
      expect(turnNotice(true)).toBe(permission === "denied" ? "blocked" : "waiting");
      answerEnded(longAgo(), "Trip");
      expect(shown).toEqual([]);
      expect(tabMark.says).not.toBe("");
      expect(turnNotice(false)).toBe("off");
    }
  });

  it("says when the browser refuses or cannot", async () => {
    browser("default", "denied");
    turnNotice(true);
    expect(await askBrowser()).toBe("blocked");
    browser("default", "granted", false);
    expect(noticeState()).toBe("off");
    expect(turnNotice(true)).toBe("unavailable");
    vi.stubGlobal("Notification", undefined);
    expect(noticeState()).toBe("unavailable");
  });
});
