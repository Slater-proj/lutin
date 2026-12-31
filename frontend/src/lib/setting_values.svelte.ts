// The settings of /api/v1/settings as a screen holds them: read once, each one kept as soon as it is changed. What was typed is checked here first (a
// number, its range); the server checks again and has the last word, and what it answers is what is shown. One per screen (SettingGroup.svelte draws it).
import { api, ApiError } from "./api";
import { t, type MessageKey } from "./messages";
import { parseTyped, settingsPath, shown, type Field, type Value } from "./settings";

export function explainSetting(cause: unknown): string {
  if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
  return t("error.generic", String(cause));
}

export function createSettings() {
  let values = $state<Record<string, Value> | null>(null);
  let problem = $state("");
  let errors = $state<Record<string, string>>({});
  let saved = $state("");
  // A field drawn again after a refusal or a value the server kept within its bounds: the control shows what the server holds (a value that did not
  // change would not redraw it, and the box would go on showing what was typed).
  let redraw = $state<Record<string, number>>({});
  // Who may change what: a field of /settings/tool-safety is for whoever may configure; a read-only device changes nothing.
  let access = $state<{ can_configure: boolean; read_only?: boolean } | null>(null);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const again = (name: string): void => void (redraw = { ...redraw, [name]: (redraw[name] ?? 0) + 1 });

  async function load(): Promise<void> {
    try {
      problem = "";
      values = await api<Record<string, Value>>("GET", "/settings");
    } catch (cause) {
      problem = explainSetting(cause);
    }
  }

  // One change after the other: the answer to a first one, come after the second, would show the second as it was before.
  let turn: Promise<void> = Promise.resolve();
  const save = (field: Field, value: Value): Promise<void> => (turn = turn.then(() => keep(field, value)));

  async function keep(field: Field, value: Value): Promise<void> {
    try {
      problem = "";
      errors = { ...errors, [field.name]: "" };
      values = await api<Record<string, Value>>("PATCH", settingsPath(field.name), { [field.name]: value });
      if (values[field.name] !== value && !(Array.isArray(value) && JSON.stringify(values[field.name]) === JSON.stringify(value))) {
        again(field.name);
        errors = { ...errors, [field.name]: t("settings.kept_within", shown(field, values[field.name]) || "—") };
      }
      saved = t(("settings.f." + field.name) as MessageKey);
      clearTimeout(timer);
      timer = setTimeout(() => (saved = ""), 2500);
    } catch (cause) {
      errors = { ...errors, [field.name]: explainSetting(cause) };
      await load(); // what the server holds is what is shown again
      again(field.name);
    }
  }

  return {
    get values() { return values; },
    get problem() { return problem; },
    get errors() { return errors; },
    /** The name of the setting just kept, for a moment. */
    get saved() { return saved; },
    get redraw() { return redraw; },
    get readOnly() { return access?.read_only === true; },
    locked: (field: Field): boolean => !!access && (!!access.read_only || (settingsPath(field.name) !== "/settings" && !access.can_configure)),
    load,
    save,
    typed(field: Field, text: string): void {
      const result = parseTyped(field, text);
      if (result.ok) void save(field, result.value);
      else errors = { ...errors, [field.name]: t(("settings.error_" + result.error) as MessageKey) };
    },
    /** To be called when the screen opens; what it returns, when it closes. */
    start(): () => void {
      void load();
      api<{ access: { can_configure: boolean; read_only?: boolean } }>("GET", "/status").then((answer) => (access = answer.access), () => undefined);
      return () => clearTimeout(timer);
    },
  };
}

export type SettingValues = ReturnType<typeof createSettings>;
