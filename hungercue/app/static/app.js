// Registers the service worker (sw.js), which lets phones install HungerCue
// to the home screen and shows a friendly page instead of an error when offline.
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/app/sw.js", { scope: "/app/" }).catch(() => {
    // Not fatal: the site works normally without it, just not offline or installed.
  });
}
