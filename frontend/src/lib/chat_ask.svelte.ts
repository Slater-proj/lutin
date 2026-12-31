// What another part of the page asks of the chat (the Ctrl+K palette): it may not be on screen yet, so the question waits here until the chat reads it.
export type ChatAsk = "temporary" | "style" | "research";

export const chatAsk = $state<{ what: ChatAsk | "" }>({ what: "" });
