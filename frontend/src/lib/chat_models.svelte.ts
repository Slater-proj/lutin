// The models of this machine, of the paired ones and of the online providers, which one answers, and whether the one in use is in memory.
import { api } from "./api";
import { selector, type MachinesView } from "./machines";
import { byUse } from "./model_card";
import type { OnlineView } from "./online";
import type { InMemory, Models } from "./types";

export function createModels() {
  let models = $state<Models | null>(null);
  let failed = $state(false); // the list could not be read: nothing is known of the models, which is not « none is installed »
  let paired = $state<MachinesView | null>(null); // who answers by default and the names of the paired machines (GET /machines never waits)
  const choices = $derived(models ? selector(models.models.map((model) => model.name), models.current, models.remote ?? [], paired) : null);
  const localByUse = $derived(choices ? byUse(choices.local) : []); // the models of this machine by use, then family and size
  let inMemory = $state<InMemory | null>(null);
  let online = $state<OnlineView | null>(null); // null: not read, or a server that has none

  /** Is the model in use in memory? Asked again every few seconds with the marks of the list, and after a turn or a change of model. `known` false: the engine cannot say, nothing is shown. */
  async function readLoaded(): Promise<void> {
    inMemory = await api<InMemory>("GET", "/models/loaded").catch(() => inMemory);
  }

  async function readOnline(): Promise<void> {
    online = await api<OnlineView>("GET", "/online/providers").catch(() => online);
  }

  async function loadModels(): Promise<void> {
    void readOnline();
    const [found, view] = await Promise.all([api<Models>("GET", "/models").catch((cause: unknown) => {
      failed = true;
      throw cause;
    }), api<MachinesView>("GET", "/machines").catch(() => null)]);
    models = found;
    failed = false;
    paired = view;
    void readLoaded();
  }

  return {
    get models() { return models; },
    set models(value: Models | null) { models = value; },
    get failed() { return failed; },
    get paired() { return paired; },
    get choices() { return choices; },
    get localByUse() { return localByUse; },
    get inMemory() { return inMemory; },
    get online() { return online; },
    readLoaded,
    readOnline,
    loadModels,
  };
}
