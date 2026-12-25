// The shell of the frame that runs a page the model wrote (ADR 0062), written into the page by lutin.web_app.creation_page.
// It has no origin, no session and no network. It receives the HTML from the interface, writes it over itself, and tells the interface
// what went wrong in it, so that the person can ask for a fix. What it says is only ever shown as text.
(function () {
  "use strict";
  var prelude =
    "<script>(" +
    function () {
      var said = 0;
      function tell(type, text) {
        if (said++ < 50) parent.postMessage({ lutin: "creation", type: type, text: String(text).slice(0, 500) }, "*");
      }
      addEventListener(
        "error",
        function (event) {
          if (event.message) tell("error", event.message + (event.lineno ? " (" + event.lineno + ":" + event.colno + ")" : ""));
          else if (event.target && (event.target.src || event.target.href)) tell("blocked", event.target.src || event.target.href);
        },
        true
      );
      addEventListener("unhandledrejection", function (event) {
        tell("error", (event.reason && event.reason.message) || event.reason);
      });
      document.addEventListener("securitypolicyviolation", function (event) {
        tell("blocked", event.blockedURI || event.violatedDirective);
      });
      // A document without an origin has no storage: reading it throws and stops the page. A store that lasts as long as the page is enough here.
      function store() {
        var kept = new Map();
        return {
          getItem: function (key) { return kept.has(String(key)) ? kept.get(String(key)) : null; },
          setItem: function (key, value) { kept.set(String(key), String(value)); },
          removeItem: function (key) { kept.delete(String(key)); },
          clear: function () { kept.clear(); },
          key: function (index) { return Array.from(kept.keys())[index] || null; },
          get length() { return kept.size; }
        };
      }
      ["localStorage", "sessionStorage"].forEach(function (name) {
        Object.defineProperty(window, name, { value: store() });
      });
      window.alert = function (text) { tell("says", text); };
      window.confirm = function () { return true; };
      window.prompt = function (text, value) { return value === undefined ? "" : value; };
      document.addEventListener("click", function (event) {
        var link = event.target && event.target.closest && event.target.closest("a[href]");
        if (link && !/^#/.test(link.getAttribute("href"))) {
          event.preventDefault();
          tell("blocked", link.href);
        }
      });
      addEventListener("keydown", function (event) {
        if (event.key === "Escape") tell("escape", "");
      });
    } +
    ")()</" + "script>";

  window.addEventListener("message", function (event) {
    if (event.source !== parent || !event.data || typeof event.data.html !== "string") return;
    var html = event.data.html.replace(/^\s*<!doctype[^>]*>/i, "");
    document.open();
    document.write("<!doctype html>" + prelude + html);
    document.close();
  });
  parent.postMessage({ lutin: "creation", type: "ready", text: "" }, "*");
})();
