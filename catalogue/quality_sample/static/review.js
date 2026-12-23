// Saves every click of the review page at once (POST as JSON) and updates the open count.
// Typed text (note, reason) is saved while typing and once more when the page is left.
(function () {
  var rank = document.body.dataset.rank;
  if (!rank) return;
  var openCount = document.getElementById("open");
  var pending = {};   // id -> function that saves typed text not saved yet

  function post(path, body, el) {
    return fetch("/r/" + rank + path, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {}),
      keepalive: true
    }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (data) {
      if (el) el.classList.remove("saving-failed");
      if (openCount && data.open !== undefined) openCount.textContent = data.open;
      return data;
    }).catch(function () {
      if (el) el.classList.add("saving-failed");
      alert("Not saved. Is the review app still running?");
    });
  }

  // Save typed text 600 ms after the last key, on leaving the field, and when the page is left.
  function typed(id, field, save) {
    var timer = null;
    function flush() {
      if (timer === null) return;
      clearTimeout(timer);
      timer = null;
      delete pending[id];
      save(field.value);
    }
    field.addEventListener("input", function () {
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(flush, 600);
      pending[id] = flush;
    });
    field.addEventListener("change", flush);
  }

  window.addEventListener("pagehide", function () {
    Object.keys(pending).forEach(function (id) { pending[id](); });
  });

  document.querySelectorAll(".item").forEach(function (item) {
    var key = item.dataset.key;
    var reason = item.querySelector(".reason input");
    item.querySelectorAll("button[data-verdict]").forEach(function (b) {
      b.addEventListener("click", function () {
        var body = {key: key, verdict: b.dataset.verdict};
        if (b.dataset.target) body.target = parseInt(b.dataset.target, 10);
        if (reason && reason.value && b.classList.contains("bad")) body.reason = reason.value;
        delete pending["reason:" + key];
        post("/item", body, item).then(function (data) {
          if (!data) return;
          item.querySelectorAll("button[data-verdict]").forEach(function (x) { x.classList.remove("on"); });
          b.classList.add("on");
          item.classList.remove("open");
          item.classList.toggle("showreason", b.classList.contains("bad"));
        });
      });
    });
    item.querySelectorAll("input[data-tick]").forEach(function (box) {
      box.addEventListener("change", function () {
        var body = {key: key};
        body[box.dataset.tick] = box.checked;
        post("/item", body, item);
      });
    });
    if (reason) typed("reason:" + key, reason, function (value) { post("/item", {key: key, reason: value}, item); });
  });

  var note = document.getElementById("note");
  if (note) typed("note", note, function (value) { post("/note", {note: value}, note); });

  var rest = document.getElementById("rest");
  if (rest) rest.addEventListener("click", function () {
    Object.keys(pending).forEach(function (id) { pending[id](); });
    post("/rest", {}, rest).then(function (data) { if (data) location.reload(); });
  });
})();
