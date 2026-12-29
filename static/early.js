/* Runs before the page is drawn, so it's kept small. */
/* someone who picked the classic look gets it before the first paint */
try { if (localStorage.getItem("design") === "classic") {
  var l = document.getElementById("design-css"); l.dataset.new = l.href; l.href = l.dataset.classic;
  document.documentElement.dataset.design = "classic";
  document.querySelector('meta[name="theme-color"]').content = "#151729";
} } catch (e) {}
/* a poster that won't load is taken out, so there's no broken image icon */
document.addEventListener("error", function (e) { if (e.target.tagName === "IMG") e.target.remove(); }, true);
