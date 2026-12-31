import { describe, expect, it } from "vitest";
import { catalogue } from "./messages.all";
import { countOf, duration, FAILURE_CATEGORIES, jobOutcome, LEFTOVER_KINDS, OUTCOMES, pollDelay, ranked, replayLink, replayTarget, sinceIso, startedAt, textOr, TURN_OUTCOMES, type FollowedJob } from "./diagnostics";

const job = (fields: Partial<FollowedJob>): FollowedJob => ({
  id: "j-0123456789",
  command: "pytest",
  folder: "/work",
  conversation: "",
  pid: 1,
  started: 0,
  ended: null,
  exit: null,
  reason: null,
  timeout: 3600,
  running: false,
  seconds: 0,
  ...fields,
});

describe("jobOutcome", () => {
  it("says a job at work is running, whatever else it carries", () => {
    expect(jobOutcome(job({ running: true, exit: 1, reason: "cancelled" }))).toBe("running");
  });

  it("gives the reason the server wrote before the exit code", () => {
    expect(jobOutcome(job({ exit: 0, reason: "cancelled" }))).toBe("cancelled");
    expect(jobOutcome(job({ exit: null, reason: "lost" }))).toBe("lost");
    expect(jobOutcome(job({ reason: "timeout" }))).toBe("timeout");
  });

  it("reads the exit code when no reason was written", () => {
    expect(jobOutcome(job({ exit: 0 }))).toBe("succeeded");
    expect(jobOutcome(job({ exit: 2 }))).toBe("failed");
  });

  it("never claims a success it does not know", () => {
    expect(jobOutcome(job({ exit: null }))).toBe("unknown");
    expect(jobOutcome(job({ reason: "something_new" }))).toBe("unknown");
  });

  it("has a text in both languages for every outcome", () => {
    for (const outcome of OUTCOMES) {
      expect(catalogue.en, outcome).toHaveProperty("diag.outcome." + outcome);
      expect(catalogue.fr, outcome).toHaveProperty("diag.outcome." + outcome);
    }
  });
});

describe("duration", () => {
  it("counts seconds, minutes and hours", () => {
    expect(duration(4.6, "en")).toBe("5 s");
    expect(duration(125, "fr")).toBe("2 min 5 s");
    expect(duration(3720, "en")).toBe("1 h 2 min");
  });

  it("says nothing when the length is not known", () => {
    expect(duration(null, "en")).toBe("");
    expect(duration(undefined, "fr")).toBe("");
    expect(duration(-1, "fr")).toBe("");
  });
});

describe("startedAt", () => {
  it("turns seconds since 1970 into a local date and time", () => {
    const at = new Date(2026, 11, 5, 9, 7, 0).getTime() / 1000;
    expect(startedAt(at)).toBe("2026-12-05 09:07");
  });

  it("leaves a missing time empty", () => {
    expect(startedAt(0)).toBe("");
  });
});

describe("pollDelay", () => {
  it("asks again while a job runs, and stops asking when none does", () => {
    expect(pollDelay([job({}), job({ running: true })])).toBe(2000);
    expect(pollDelay([job({})])).toBeNull();
    expect(pollDelay([])).toBeNull();
  });
});

describe("replay address", () => {
  it("goes there and back for an id that needs encoding", () => {
    const id = "abc/def 1";
    expect(replayTarget(replayLink(id))).toBe(id);
  });

  it("reads the conversation from the diagnostics section only", () => {
    expect(replayTarget("#/settings/diagnostics/c-12")).toBe("c-12");
    expect(replayTarget("#/settings/diagnostics")).toBeNull();
    expect(replayTarget("#/settings/health/c-12")).toBeNull();
    expect(replayTarget("#/settings/memory/conversation-12")).toBeNull();
    expect(replayTarget("#/chat/c-12")).toBeNull();
  });

  it("does not throw on a broken address", () => {
    expect(replayTarget("#/settings/diagnostics/%E0%A4%A")).toBeNull();
  });
});

describe("ranked", () => {
  it("lists the entries of a table from the most used to the least, ties by name", () => {
    const tools = { lire: { calls: 2 }, executer: { calls: 9 }, chercher: { calls: 2 } };
    expect(ranked(tools, (entry) => entry.calls).map((entry) => entry.name)).toEqual(["executer", "chercher", "lire"]);
  });

  it("takes a missing table as empty", () => {
    expect(ranked(undefined, () => 0)).toEqual([]);
  });
});

describe("leftover kinds", () => {
  it("have a text in both languages", () => {
    for (const kind of LEFTOVER_KINDS) {
      expect(catalogue.en, kind).toHaveProperty("diag.leftover." + kind);
      expect(catalogue.fr, kind).toHaveProperty("diag.leftover." + kind);
    }
  });
});

describe("countOf", () => {
  it("counts a list or takes a number as it is", () => {
    expect(countOf(["a", "b"])).toBe(2);
    expect(countOf(3)).toBe(3);
    expect(countOf(undefined)).toBe(0);
    expect(countOf("x")).toBe(0);
  });
});

describe("sinceIso", () => {
  it("gives the local time some days back, without a time zone, as the server compares it", () => {
    const now = new Date(2026, 11, 5, 9, 7, 3);
    expect(sinceIso(1, now)).toBe("2026-12-04T09:07:03");
    expect(sinceIso(7, now)).toBe("2026-11-28T09:07:03");
  });

  it("gives nothing for the whole history", () => {
    expect(sinceIso(0, new Date())).toBe("");
  });
});

describe("turn outcomes", () => {
  it("have a text in both languages", () => {
    for (const outcome of TURN_OUTCOMES) {
      expect(catalogue.en, outcome).toHaveProperty("diag.turn." + outcome);
      expect(catalogue.fr, outcome).toHaveProperty("diag.turn." + outcome);
    }
  });
});

describe("failure categories", () => {
  it("each say what happened in both languages, never the code alone", () => {
    for (const category of FAILURE_CATEGORIES) {
      expect(catalogue.en, category).toHaveProperty("diag.failure." + category);
      expect(catalogue.fr, category).toHaveProperty("diag.failure." + category);
    }
  });
});

describe("textOr", () => {
  it("gives the sentence of a known value and the value itself otherwise", () => {
    expect(textOr("diag.leftover.", "lost")).toBe(catalogue.en["diag.leftover.lost"]);
    expect(textOr("diag.leftover.", "brand_new_kind")).toBe("brand_new_kind");
  });
});
