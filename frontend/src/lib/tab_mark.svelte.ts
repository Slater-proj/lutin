// What the tab of the browser says about Lutin, shared between the shell (App.svelte, which draws it for every screen) and the Chat.
// The mark follows what the server says runs on this machine (GET /status); the Chat adds the answer its own page is writing, which the
// server may not have listed yet, and says when that answer ended while the tab was hidden.
export const tabMark = $state<{ writing: string | null; doneUnseen: boolean }>({ writing: null, doneUnseen: false });
