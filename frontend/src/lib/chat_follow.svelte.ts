// The thread of the Chat follows the answer while it is written, but only for someone who is at its end.
const FOLLOW_MARGIN = 80; // pixels: closer than this to the end counts as « at the end »

/** `pieces` reads what makes the thread grow (the messages, the answer being written, the message just sent): the end is followed when they change. */
export function createFollow(source: { pieces: () => unknown[]; conversationId: () => string; pending: () => unknown; empty: () => boolean }) {
  let scroller = $state<HTMLElement | null>(null);
  let following = $state(true);
  let pinnedTop = 0; // where the thread was last left, by the person or by pinToEnd: a scroll that does not go above it is not the person leaving the end
  let followedId = ""; // the conversation the person is reading: a reload of the same one (every few seconds) does not bring them back to the end

  function pinToEnd(): void {
    if (!scroller || !following || source.empty()) return; // the welcome of an empty conversation is read from its top
    scroller.scrollTop = scroller.scrollHeight;
    pinnedTop = scroller.scrollTop;
  }

  $effect(() => {
    // Follow the answer while it is written, but only when the person is at the end: someone who scrolled up to read is left where they are, and the
    // « ↓ » button brings them back (as the old page did).
    void source.pieces();
    pinToEnd();
  });

  $effect(() => {
    // The thread also changes size without a new message: a banner shown above it once the status is read, the dock below it growing, a block
    // drawn later. Someone at the end stays there; the size of the thread and of each piece inside it is watched for that.
    const area = scroller;
    if (!area) return;
    const sizes = new ResizeObserver(() => pinToEnd());
    const watchPieces = (): void => {
      sizes.disconnect();
      sizes.observe(area);
      for (const piece of area.children) sizes.observe(piece);
    };
    const pieces = new MutationObserver(watchPieces);
    watchPieces();
    pieces.observe(area, { childList: true });
    return () => {
      pieces.disconnect();
      sizes.disconnect();
    };
  });

  $effect(() => {
    const id = source.conversationId();
    if (id !== followedId) {
      followedId = id;
      following = true;
    }
  });

  $effect(() => {
    if (source.pending()) following = true; // a message just sent: its answer is followed
  });

  return {
    get scroller() { return scroller; },
    set scroller(value: HTMLElement | null) { scroller = value; },
    get following() { return following; },
    onThreadScroll(): void {
      if (!scroller) return;
      const top = scroller.scrollTop;
      // The scroll event comes a frame after pinToEnd: content that grew in between leaves the end far below without the person having moved.
      // Only going up leaves the end; coming back near it follows it again.
      if (scroller.scrollHeight - top - scroller.clientHeight < FOLLOW_MARGIN) following = true;
      else if (top < pinnedTop) following = false;
      pinnedTop = top;
    },
    toBottom(): void {
      following = true;
      pinToEnd();
    },
  };
}
