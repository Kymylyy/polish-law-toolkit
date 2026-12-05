// Scroll each evidence pane to the passage the card is about.  Progressive
// enhancement: without it the panes simply open at the top and every mark is
// still there.
//
// `scrollTop`, never `scrollIntoView` - that one scrolls the document as well
// as the pane, and would throw a reader who opened the page at the first card
// down to the last one.  An observer rather than a pass over every card,
// because the static export puts *every* difference of an act on this page.
//
// One file, included by `kontrola.html` for the served page and by the
// offline export's script for the exported one.  It used to sit in the template
// outside the `export_mode` guard, which made three docstrings wrong about the
// export carrying no script; the behaviour was wanted in both places, so it is
// shared rather than deleted or duplicated.
(function () {
  var seen = new WeakSet();
  function centre(pane) {
    if (seen.has(pane)) return;
    seen.add(pane);
    var mark = pane.querySelector('tr.here, .unit.here, mark');
    if (!mark || pane.scrollHeight <= pane.clientHeight) return;
    pane.scrollTop = mark.offsetTop - pane.offsetTop
                   - pane.clientHeight / 2 + mark.offsetHeight / 2;
  }
  var panes = document.querySelectorAll('.diff-pane');
  if (!window.IntersectionObserver) return;
  var watcher = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) { if (e.isIntersecting) centre(e.target); });
  }, {rootMargin: '200px'});
  panes.forEach(function (pane) { watcher.observe(pane); });
})();
