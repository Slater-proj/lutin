// A box that keeps a choice on the server shows what the server holds. Refused, the choice did not change: Svelte sees nothing new to draw and the box stays
// as it was pressed, saying the contrary of what is true. `use:held={{ value, busy }}` puts it back once the request has ended, whatever its answer.

export function held(box: HTMLInputElement, _first: { value: boolean; busy: boolean }): { update(now: { value: boolean; busy: boolean }): void } {
  return {
    update(now): void {
      if (!now.busy && box.checked !== now.value) box.checked = now.value;
    },
  };
}
