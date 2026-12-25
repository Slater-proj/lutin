// The worker that colours code (lib/highlight.ts starts it with the first block of a known language). It receives text and answers with runs of text and their
// kinds: nothing here touches the page.
import type { Answered, Asked } from "./highlight";
import { tokenizer } from "./highlight_engine";

const states = new Map<number, unknown>(); // what each block being written left open

addEventListener("message", ({ data }: MessageEvent<Asked>) => void answer(data));

async function answer({ block, grammar, code }: Asked): Promise<void> {
  if (code === null) {
    states.delete(block);
    return;
  }
  let lines: Answered["lines"] = null;
  try {
    const read = (await tokenizer(grammar))(code, states.get(block));
    states.set(block, read.state);
    lines = read.lines;
  } catch {
    // a grammar that could not be fetched, or read: the code stays plain
  }
  (postMessage as (message: Answered) => void)({ block, lines });
}
