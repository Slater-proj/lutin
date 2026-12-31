// A notification of the browser when a long answer ends while the page is out of sight. Off until the person turns it on: the browser is asked at that moment
// only, never when the page opens. It is shown by the browser of this device; nothing goes through a service.
import { t } from "./messages";
import { tabMark } from "./tab_mark.svelte";

const KEY = "lutin.answer-notice";
/** A shorter answer is waited for: nobody has gone elsewhere. */
export const LONG_MS = 10_000;

/** « on »: the browser shows it. The three others are turned on too, but the browser does not show it: it waits for the person's yes, it was told no, or it
 *  cannot at this address (no https). The tab then says it alone (`tabMark.says`), so that the choice is never refused. */
export type NoticeState = "off" | "on" | "waiting" | "blocked" | "unavailable";

function wanted(): boolean {
  try {
    return localStorage.getItem(KEY) === "on";
  } catch {
    return false;
  }
}

export function noticeState(on = wanted()): NoticeState {
  if (!on) return "off";
  if (typeof Notification === "undefined" || !window.isSecureContext) return "unavailable";
  return Notification.permission === "granted" ? "on" : Notification.permission === "denied" ? "blocked" : "waiting";
}

/** The choice is kept at once: the question of the browser may wait for hours (Edge and Chrome often show only a small bell in the address bar). */
export function turnNotice(on: boolean): NoticeState {
  try {
    if (on) localStorage.setItem(KEY, "on");
    else localStorage.removeItem(KEY);
  } catch {
    // storage refused (private window): it cannot be kept
  }
  return noticeState();
}

/** Asks the browser, when it may still be asked. */
export async function askBrowser(): Promise<NoticeState> {
  if (noticeState() === "waiting") await Notification.requestPermission();
  return noticeState();
}

/** Calls `changed` when the person answers the browser, there or in its settings. Returns what ends it. */
export function watchBrowser(changed: () => void): () => void {
  let left = false;
  let permission: PermissionStatus | undefined;
  void navigator.permissions?.query({ name: "notifications" }).then((found) => {
    if (left) return;
    permission = found;
    found.addEventListener("change", changed);
  }).catch(() => undefined);
  addEventListener("focus", changed);
  return () => {
    left = true;
    permission?.removeEventListener("change", changed);
    removeEventListener("focus", changed);
  };
}

/** Called when an answer ends. `began`: when it was asked (Date.now()). The answer itself is not in the notification: a locked screen shows it to anyone. */
export function answerEnded(began: number, title: string, failed = false): void {
  if (!document.hidden || Date.now() - began < LONG_MS) return;
  const state = noticeState();
  if (state === "off") return;
  const head = t(failed ? "notice.failed" : "notice.done");
  if (state !== "on") return void (tabMark.says = head);
  const options = { body: title, icon: "/logo.svg", tag: "lutin-answer" }; // one at a time: the next takes the place of the last
  try {
    const shown = new Notification(head, options);
    shown.onclick = () => {
      window.focus();
      shown.close();
    };
  } catch {
    // Chrome on Android: only a service worker may show one
    void navigator.serviceWorker?.getRegistration().then((worker) => worker?.showNotification(head, options)).catch(() => undefined);
  }
}
