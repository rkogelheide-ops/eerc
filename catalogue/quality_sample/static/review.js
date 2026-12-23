// Saves every click of the review page at once (POST as JSON) and updates the open count.
(function () {
  var rank = document.body.dataset.rank;
  if (!rank) return;
  var openCount = document.getElementById("open");

  function post(path, body, el) {
    return fetch("/r/" + rank + path, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {})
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

  document.querySelectorAll(".item").forEach(function (item) {
    var key = item.dataset.key;
    item.querySelectorAll("button[data-verdict]").forEach(function (b) {
      b.addEventListener("click", function () {
        var body = {key: key, verdict: b.dataset.verdict};
        if (b.dataset.target) body.target = parseInt(b.dataset.target, 10);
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
    var reason = item.querySelector(".reason input");
    if (reason) reason.addEventListener("change", function () { post("/item", {key: key, reason: reason.value}, item); });
  });

  var note = document.getElementById("note");
  if (note) note.addEventListener("change", function () { post("/note", {note: note.value}, note); });

  var rest = document.getElementById("rest");
  if (rest) rest.addEventListener("click", function () {
    post("/rest", {}, rest).then(function (data) { if (data) location.reload(); });
  });
})();
