// A notification of the browser when a long answer ends while the page is out of sight. Off until the person turns it on: the browser is asked at that moment
// only, never when the page opens. It is shown by the browser of this device; nothing goes through a service.
import { t } from "./messages";

const KEY = "lutin.answer-notice";
/** A shorter answer is waited for: nobody has gone elsewhere. */
export const LONG_MS = 10_000;

export type NoticeState = "off" | "on" | "blocked" | "unavailable";

function wanted(): boolean {
  try {
    return localStorage.getItem(KEY) === "on";
  } catch {
    return false;
  }
}

/** What the setting shows: « blocked » when the browser refused, « unavailable » when it cannot (an address without https). */
export function noticeState(): NoticeState {
  if (typeof Notification === "undefined" || !window.isSecureContext) return "unavailable";
  if (Notification.permission === "denied") return "blocked";
  return wanted() && Notification.permission === "granted" ? "on" : "off";
}

export async function turnNotice(on: boolean): Promise<NoticeState> {
  if (on && noticeState() === "off") await Notification.requestPermission();
  try {
    if (on && typeof Notification !== "undefined" && Notification.permission === "granted") localStorage.setItem(KEY, "on");
    else localStorage.removeItem(KEY);
  } catch {
    // storage refused (private window): it stays off
  }
  return noticeState();
}

/** Called when an answer ends. `began`: when it was asked (Date.now()). The answer itself is not in the notification: a locked screen shows it to anyone. */
export function answerEnded(began: number, title: string, failed = false): void {
  if (!document.hidden || Date.now() - began < LONG_MS || noticeState() !== "on") return;
  const head = t(failed ? "notice.failed" : "notice.done");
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
