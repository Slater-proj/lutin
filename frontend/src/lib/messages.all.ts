// Both languages at once: for the tests only (vite.config.ts, `setupFiles`). The interface never imports it, so that a page carries one language.
import { setTexts } from "./messages";
import { en } from "./messages.en";
import { fr } from "./messages.fr";

setTexts("en", en);
setTexts("fr", fr);

export const catalogue = { en, fr };
