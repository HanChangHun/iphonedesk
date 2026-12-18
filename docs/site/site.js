"use strict";

// Keep the selected guide section when switching between the two static pages.
const language = document.querySelector(".language");
function syncSection() {
  const id = location.hash.slice(1);
  const section = document.getElementById(id);
  language.hash = section ? id : "";
  if (section instanceof HTMLDetailsElement) section.open = true;
}
window.addEventListener("hashchange", syncSection);
syncSection();
for (const item of document.querySelectorAll("details[id]")) {
  item.addEventListener("toggle", () => {
    if (item.open) language.hash = item.id;
    else if (language.hash === "#" + item.id) language.hash = item.closest("section").id;
  });
}

function initDemo() {
  const demo = document.querySelector(".demo");
  const video = demo.querySelector("video");
  const poster = demo.querySelector(".poster");
  const controls = demo.querySelector(".playback");
  const toggle = controls.querySelector(".play-toggle");
  const chapters = Array.from(controls.querySelectorAll("[data-time]"));
  const gif = demo.querySelector(".fallback");
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  if (!video.canPlayType("video/mp4")) return;

  let visible = false;
  let enabled = !motion.matches && !navigator.connection?.saveData;
  let failed = false;
  let requestedTime = null;

  function updateButton() {
    toggle.classList.toggle("playing", !video.paused);
    toggle.setAttribute("aria-label", video.paused ? toggle.dataset.play : toggle.dataset.pause);
  }

  function updateChapter() {
    // The poster shows the app switcher. The last gesture returns to Notes.
    const time = video.currentTime;
    const index = time < 4.68 || time >= 10.64 ? 0 : time < 7.65 ? 1 : 2;
    chapters.forEach((button, i) => {
      if (index === i) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
    });
  }

  function seek() {
    if (requestedTime !== null && video.readyState >= 1) {
      video.currentTime = requestedTime;
      requestedTime = null;
    }
  }

  function refresh() {
    if (failed) return;
    if (enabled && visible && !document.hidden) {
      if (!video.hasAttribute("src")) video.src = video.dataset.src;
      seek();
      video.play().catch(error => {
        // A scroll, a manual pause or a hidden tab can interrupt playback.
        if (error.name !== "AbortError") enabled = false;
        updateButton();
      });
    } else {
      video.pause();
    }
  }

  video.addEventListener("loadedmetadata", seek);
  video.addEventListener("timeupdate", updateChapter);
  video.addEventListener("play", updateButton);
  video.addEventListener("pause", updateButton);
  video.addEventListener("error", () => {
    failed = true;
    controls.hidden = true;
    gif.hidden = false;
    video.hidden = true;
    poster.hidden = false;
    video.removeAttribute("src");
    video.load();
  }, { once: true });

  toggle.addEventListener("click", () => {
    enabled = video.paused;
    refresh();
  });
  for (const button of chapters) {
    button.addEventListener("click", () => {
      enabled = true;
      requestedTime = Number(button.dataset.time);
      refresh();
    });
  }
  motion.addEventListener?.("change", () => {
    if (motion.matches) {
      enabled = false;
      refresh();
    }
  });
  document.addEventListener("visibilitychange", refresh);
  poster.hidden = true;
  video.hidden = false;
  controls.hidden = false;
  gif.hidden = true;
  updateChapter();
  updateButton();
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      refresh();
    });
    observer.observe(demo);
  } else {
    visible = true;
    refresh();
  }
}
initDemo();
