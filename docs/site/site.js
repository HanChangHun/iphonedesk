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
      if (!video.hasAttribute("src")) {
        // Chrome announces an empty video as "Can't play media", so the picture stays until the first play.
        video.src = video.dataset.src;
        poster.hidden = true;
        video.hidden = false;
      }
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

// Use ordinary MP4 links as the fallback. Load a clip only on an explicit play request.
function initChatExamples() {
  const links = Array.from(document.querySelectorAll(".examples .example"));
  const view = document.getElementById("ai-view");
  const video = view.querySelector("video");
  const still = view.querySelector("img");
  const toggle = view.querySelector(".play-toggle");
  const full = view.querySelector(".ai-full");
  const result = document.getElementById("ai-result");
  let current = links[0];

  function updateButton() {
    toggle.classList.toggle("playing", !video.paused);
    toggle.setAttribute("aria-label", video.paused ? toggle.dataset.play : toggle.dataset.pause);
  }

  function showStill() {
    video.hidden = true;
    still.hidden = false;
    updateButton();
  }

  function select(link) {
    if (current === link) return;
    video.pause();
    current.removeAttribute("aria-current");
    current = link;
    current.setAttribute("aria-current", "true");
    still.src = current.dataset.poster;
    still.alt = current.querySelector("span").firstChild.textContent;
    result.textContent = current.dataset.result;
    full.href = current.href;
    showStill();
  }

  function fromHash() {
    const match = links.find(link => "#" + link.id === location.hash);
    if (match) select(match);
  }
  window.addEventListener("hashchange", fromHash);
  fromHash();
  if (!video.canPlayType("video/mp4")) return;

  function play(restart) {
    if (video.src !== current.href || video.error) video.src = current.href;
    else if (restart || video.ended) video.currentTime = 0;
    video.play().catch(error => {
      if (error.name !== "AbortError") showStill();
    });
  }

  video.addEventListener("playing", () => {
    video.hidden = false;
    still.hidden = true;
  });
  video.addEventListener("pause", updateButton);
  video.addEventListener("play", updateButton);
  video.addEventListener("ended", showStill);
  video.addEventListener("error", () => {
    showStill();
    toggle.hidden = true;
  });
  toggle.hidden = false;
  updateButton();
  toggle.addEventListener("click", () => video.paused ? play(false) : video.pause());
  for (const link of links) {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
      if (current === link && video.error) return;
      event.preventDefault();
      select(link);
      history.replaceState(null, "", "#" + current.id);
      syncSection();
      toggle.hidden = false;
      play(true);
      if (view.getBoundingClientRect().bottom > innerHeight) {
        view.scrollIntoView({ block: "nearest" });
      }
    });
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) video.pause();
  });
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) video.pause();
    }).observe(view);
  }
}
initChatExamples();
