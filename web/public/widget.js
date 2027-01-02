/* WikiPulse "Trending now" widget.
   <div data-wikipulse-trending data-limit="5"></div>
   <script src="https://YOUR-WIKIPULSE-SITE/widget.js" async></script>
   Replaces each marked element with a small iframe; nothing else runs on the host page. */
(function () {
  var script = document.currentScript;
  var origin = script ? new URL(script.src).origin : "";
  document.querySelectorAll("[data-wikipulse-trending]").forEach(function (el) {
    if (el.getAttribute("data-wikipulse-loaded")) return;
    var limit = Math.min(Math.max(parseInt(el.getAttribute("data-limit") || "5", 10) || 5, 1), 10);
    var frame = document.createElement("iframe");
    frame.src = origin + "/embed/trending?limit=" + limit;
    frame.title = "Trending on Wikipedia (WikiPulse)";
    frame.loading = "lazy";
    frame.style.cssText = "width:100%;max-width:360px;border:1px solid #e2e8f0;border-radius:8px";
    frame.height = String(90 + limit * 52);
    frame.setAttribute("sandbox", "allow-popups allow-popups-to-escape-sandbox");
    el.setAttribute("data-wikipulse-loaded", "1");
    el.appendChild(frame);
  });
})();
