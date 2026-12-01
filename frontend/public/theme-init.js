/* Blocking, tiny and external so the CSP needs no inline script. Keep in step with src/lib/theme.ts. */
(function () {
  try {
    var preference = window.localStorage.getItem("novara-theme");
    if (preference === "light" || preference === "dark") {
      document.documentElement.setAttribute("data-theme", preference);
    }
  } catch {
    /* Storage blocked: follow the system. */
  }
})();
