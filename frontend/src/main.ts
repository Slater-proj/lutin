import { mount } from "svelte";
import App from "./App.svelte";
import { applyMotion, readMotion, watchMotion } from "./lib/motion";
import { applyTheme, readTheme } from "./lib/theme";
import "./styles/fonts.css";
import "./styles/tokens.css";
import "./styles/base.css";

applyTheme(readTheme()); // before the first paint of the application: no flash of the other theme
applyMotion(readMotion()); // and no animation the person turned off
watchMotion();

const target = document.getElementById("app");
if (target) {
  mount(App, { target });
}
