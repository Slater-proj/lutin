// The shell of the frame that runs a page the model wrote (ADR 0062), written into the page by lutin.web_app.creation_page.
// It has no origin and no session, and sends nothing. The policy of the page stops every fetch, but not everything a browser can send: WebRTC opens sockets
// and a <link rel="preconnect"> opens a connection, in the page or in a frame it makes. So before the page is written, WebRTC is taken away and those
// elements cannot be made any more, by a tag or by a script (Trusted Types: every way to give HTML to the browser goes through `safe`). It receives the HTML from the interface, writes it over itself, and tells the interface
// what went wrong in it, so that the person can ask for a fix. What it says is only ever shown as text.
(function () {
  "use strict";
  // Nothing they could load is allowed here, so no page loses anything: a frame becomes a plain block, a <link> an empty <meta>.
  function safe(html) {
    return String(html)
      .replace(/http-equiv/gi, "data-http-equiv") // a page that sends itself elsewhere
      .replace(/<!entity/gi, "<!none") // in XML, an entity could hold a tag
      .replace(/<(\/?)(?:[^\s\/<>:]*:)?(?:iframe|frame|frameset|fencedframe|object|embed|portal)(?=[\s\/>])/gi, "<$1div")
      .replace(/<(\/?)(?:[^\s\/<>:]*:)?link(?=[\s\/>])/gi, "<$1meta");
  }
  if (window.trustedTypes) {
    window.trustedTypes.createPolicy("default", {
      createHTML: function (html, type, sink) { return /srcdoc/i.test(sink || "") ? "" : safe(html); },
      createScript: function (text) { return text; },
      createScriptURL: function (url) { return url; } // the policy of the page refuses it anyway
    });
  }
  ["createElement", "createElementNS"].forEach(function (name) {
    var made = Document.prototype[name];
    var at = name === "createElement" ? 0 : 1;
    Object.defineProperty(Document.prototype, name, {
      value: function () {
        var given = Array.prototype.slice.call(arguments);
        given[at] = String(given[at]);
        if (/(?:^|:)(?:iframe|frame|frameset|fencedframe|object|embed|portal)$/i.test(given[at])) given[at] = "div";
        else if (/(?:^|:)link$/i.test(given[at])) given[at] = "meta";
        return made.apply(this, given);
      }
    });
  });
  // XSLT makes elements by their names
  ["RTCPeerConnection", "webkitRTCPeerConnection", "mozRTCPeerConnection", "XSLTProcessor"].forEach(function (name) {
    delete window[name];
    Object.defineProperty(window, name, { value: undefined });
  });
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
    document.write("<!doctype html>" + prelude + safe(html));
    document.close();
  });
  parent.postMessage({ lutin: "creation", type: "ready", text: "" }, "*");
})();
