// Runs before first paint so that the page does not flash in the wrong theme.
(function () {
  var choice = null;
  try {
    choice = localStorage.getItem("theme");
  } catch (e) {}
  var dark =
    choice === "dark" ||
    (choice !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
})();
