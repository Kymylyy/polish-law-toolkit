/* Formulas of a provision, typeset where the browser can.

   The server writes every formula as <span class="tex" data-latex="...">, with
   the formula's plain rendering inside (a fraction as numerator over a rule, a
   stacked formula as its linear text).  The page is correct without this
   script - the static export carries none - so a failure here must leave that
   plain rendering alone: KaTeX is asked not to throw, and an element it
   cannot draw is left as it was. */
(function () {
  function typeset(root) {
    if (typeof katex === "undefined") return;
    var nodes = (root || document).querySelectorAll(".tex[data-latex]:not([data-typeset])");
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i], source = el.getAttribute("data-latex");
      var shown = el.innerHTML;
      try {
        katex.render(source, el, {throwOnError: true, displayMode: false, strict: "ignore",
                                  trust: false});
        el.setAttribute("data-typeset", "1");
      } catch (e) {
        el.innerHTML = shown;
      }
    }
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { typeset(); });
  } else {
    typeset();
  }
  window.typesetFormulas = typeset;
})();
