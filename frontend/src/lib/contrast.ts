/** High-contrast preference, shared by the root layout (pre-paint script) and the toggle. */
export const CONTRAST_KEY = "antara-contrast";

/** Runs before paint (inlined in the root layout) so a high-contrast user never sees a
 *  low-contrast flash. Kept as a string so it needs no bundle. */
export const contrastBootScript = `try{if(localStorage.getItem("${CONTRAST_KEY}")==="high")document.documentElement.dataset.contrast="high"}catch(e){}`;
