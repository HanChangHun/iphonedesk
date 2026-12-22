"use strict";

// Follow the system theme until the reader picks the other one. Loaded in <head>, before the first paint.
(() => {
  const key = "iphonedesk-theme";
  const system = matchMedia("(prefers-color-scheme: dark)");
  const metas = document.querySelectorAll("meta[data-theme]");
  // Switching the rule inside the loaded file avoids a light flash and another request.
  const rule = document.querySelector('link[href$="dark.css"]').sheet?.cssRules[0];
  if (!rule) return;

  function saved() {
    try {
      const theme = localStorage.getItem(key);
      return theme === "dark" || theme === "light" ? theme : null;
    } catch {
      return null;
    }
  }

  let choice = saved();
  const current = () => choice ?? (system.matches ? "dark" : "light");

  function update() {
    const media = theme => !choice ? `(prefers-color-scheme: ${theme})` : theme === choice ? "screen" : "not all";
    rule.media.mediaText = media("dark");
    for (const meta of metas) meta.setAttribute("media", media(meta.dataset.theme));
    document.querySelector(".theme")?.setAttribute("aria-pressed", String(current() === "dark"));
  }
  update();
  system.addEventListener("change", update);

  // The other language page may come back from the browser cache with an old choice.
  window.addEventListener("pageshow", event => {
    if (!event.persisted) return;
    choice = saved();
    update();
  });

  document.addEventListener("DOMContentLoaded", () => {
    const button = document.querySelector(".theme");
    button.hidden = false;
    update();
    button.addEventListener("click", () => {
      const next = current() === "dark" ? "light" : "dark";
      // Picking the system theme again goes back to following it.
      choice = next === (system.matches ? "dark" : "light") ? null : next;
      try {
        if (choice) localStorage.setItem(key, choice);
        else localStorage.removeItem(key);
      } catch {
        // The choice still applies to this page when storage is blocked.
      }
      update();
    });
  });
})();
