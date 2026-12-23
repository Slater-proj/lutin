import { mount } from "svelte";
import App from "./App.svelte";
import { keepCanonical } from "./lib/areas";
import { loadTexts } from "./lib/messages";
import { applyMotion, readMotion, watchMotion } from "./lib/motion";
import { applyTheme, readTheme } from "./lib/theme";
import "./styles/fonts.css";
import "./styles/tokens.css";
import "./styles/base.css";

keepCanonical(); // before any screen reads the address
applyTheme(readTheme()); // before the first paint of the application: no flash of the other theme
applyMotion(readMotion()); // and no animation the person turned off
watchMotion();

const target = document.getElementById("app");
void loadTexts().finally(() => {
  if (target) mount(App, { target });
}); // the page is drawn in one go, in its language

// Lutin installed as an application says that it is stopped instead of showing the browser's error (ADR 0052). Only on this machine or over HTTPS:
// elsewhere the browser refuses it, and nothing is missing from the page.
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/service-worker.js").catch(() => undefined);
