/**
 * Open the app-shell's workspace assistant (the Ask panel) from anywhere — e.g. the Documents "New tab"
 * welcome screen — optionally with a prompt pre-filled in its composer (the user still presses Send).
 */
export const OPEN_ASK_EVENT = 'docstride:open-ask';

export function openAsk(prompt?: string) {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent<{ prompt?: string }>(OPEN_ASK_EVENT, { detail: { prompt } }));
}
