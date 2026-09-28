/** High-contrast preference, shared by the root layout (pre-paint script) and the toggle. */
export const CONTRAST_KEY = "antara-contrast";

/** Inlined pre-paint so high-contrast users never see a flash; a string, so it needs no bundle. */
export const contrastBootScript = `try{if(localStorage.getItem("${CONTRAST_KEY}")==="high")document.documentElement.dataset.contrast="high"}catch(e){}`;
