(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var form = $("form"), source = $("source"), fileInput = $("files"), drop = $("drop");
  var dropText = $("drop-text"), bakeBtn = $("bake");
  var progress = $("progress"), elapsedEl = $("elapsed"), progressNote = $("progress-note");
  var errorEl = $("error"), result = $("result");

  var picked = [];
  var lastJson = "", lastName = "croissant";
  var timer = null;

  var RAI_LABELS = {
    data_collection: "collection",
    data_biases: "biases",
    data_limitations: "limitations",
    data_use_cases: "use cases",
    personal_sensitive_information: "personal or sensitive info",
    data_social_impact: "social impact",
    data_release_maintenance_plan: "maintenance plan"
  };

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function setFiles(list) {
    picked = Array.prototype.slice.call(list || []);
    if (!picked.length) {
      drop.classList.remove("has");
      dropText.textContent = "drop files or a .zip, or click";
      return;
    }
    var bytes = picked.reduce(function (a, f) { return a + f.size; }, 0);
    var label = picked.length === 1 ? picked[0].name : picked.length + " files";
    dropText.textContent = label + ", " + (bytes / 1e6).toFixed(1) + " MB";
    drop.classList.add("has");
    source.value = "";
  }

  // file picking
  fileInput.addEventListener("change", function () { setFiles(fileInput.files); });
  drop.addEventListener("keydown", function (e) {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); }
  });
  ["dragenter", "dragover"].forEach(function (t) {
    drop.addEventListener(t, function (e) { e.preventDefault(); drop.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (t) {
    drop.addEventListener(t, function (e) { e.preventDefault(); drop.classList.remove("over"); });
  });
  drop.addEventListener("drop", function (e) {
    if (e.dataTransfer && e.dataTransfer.files.length) setFiles(e.dataTransfer.files);
  });
  source.addEventListener("input", function () {
    if (source.value.trim() && picked.length) { fileInput.value = ""; setFiles([]); }
  });

  // examples
  Array.prototype.forEach.call(document.querySelectorAll(".ex"), function (b) {
    b.addEventListener("click", function () {
      fileInput.value = "";
      setFiles([]);
      source.value = b.getAttribute("data-id");
      form.requestSubmit ? form.requestSubmit() : bake();
    });
  });

  form.addEventListener("submit", function (e) { e.preventDefault(); bake(); });

  function startProgress() {
    var t0 = Date.now();
    progress.hidden = false;
    progress.classList.remove("done");
    progressNote.textContent = "one request, the server runs every stage";
    elapsedEl.textContent = "0s";
    timer = setInterval(function () {
      elapsedEl.textContent = Math.floor((Date.now() - t0) / 1000) + "s";
    }, 250);
  }

  function stopProgress(ok, totalS) {
    clearInterval(timer);
    timer = null;
    if (ok) {
      progress.classList.add("done");
      progressNote.textContent = "done";
      if (totalS != null) elapsedEl.textContent = totalS + "s";
    } else {
      progressNote.textContent = "stopped";
    }
  }

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.hidden = false;
  }

  function bake() {
    var fd = new FormData();
    if (picked.length) {
      picked.forEach(function (f) { fd.append("files", f, f.name); });
    } else if (source.value.trim()) {
      fd.append("source", source.value.trim());
    } else {
      showError("Enter a dataset id or add files.");
      return;
    }

    errorEl.hidden = true;
    result.hidden = true;
    bakeBtn.disabled = true;
    bakeBtn.textContent = "Baking";
    startProgress();

    fetch("/api/bake", { method: "POST", body: fd })
      .then(function (r) {
        return r.json().catch(function () { return { ok: false, error: "Server returned " + r.status }; })
          .then(function (data) { return { status: r.status, data: data }; });
      })
      .then(function (res) {
        var d = res.data || {};
        if (d.ok) {
          stopProgress(true, d.timings && d.timings.total_s);
          render(d);
        } else {
          stopProgress(false);
          var msg = d.detail || d.error || "Something failed.";
          if (d.stage) msg = "Failed at " + d.stage + ".\n" + msg;
          showError(msg);
        }
      })
      .catch(function (err) {
        stopProgress(false);
        showError("Request failed. " + (err && err.message ? err.message : ""));
      })
      .then(function () {
        bakeBtn.disabled = false;
        bakeBtn.textContent = "Bake";
      });
  }

  function statusItem(parent, label, value, cls) {
    var s = el("span");
    s.appendChild(document.createTextNode(label + " "));
    var b = el("b", cls || "", value);
    s.appendChild(b);
    parent.appendChild(s);
  }

  function render(d) {
    var f = d.filled || {};
    var t = d.timings || {};

    // status line
    var st = $("status");
    st.textContent = "";
    var name = el("span", "name");
    name.appendChild(el("b", "", d.name || "dataset"));
    if (d.url) {
      name.appendChild(document.createTextNode("  "));
      var a = el("a", "", d.url.replace(/^https?:\/\//, ""));
      a.href = d.url; a.rel = "noopener"; a.target = "_blank";
      a.style.color = "inherit";
      name.appendChild(a);
    }
    st.appendChild(name);
    statusItem(st, "valid", d.valid ? "yes" : "no", d.valid ? "yes" : "no");
    statusItem(st, "files", d.files_used + " of " + d.files_total);
    statusItem(st, "card", d.has_card ? "yes" : "none");
    var parts = ["fetch " + t.fetch_s + "s", "bake " + t.bake_s + "s"];
    if (t.model_s != null) parts.push("model " + t.model_s + "s");
    parts.push("total " + t.total_s + "s");
    statusItem(st, "time", parts.join(", "));

    var me = $("model-error");
    if (d.model_error) { me.textContent = d.model_error; me.hidden = false; }
    else { me.hidden = true; }

    // filled
    fillText($("f-description"), f.description);
    fillText($("f-license"), f.license);
    fillText($("f-keywords"), (f.keywords || []).join(", "));

    // RAI kept
    var tbody = document.querySelector("#rai tbody");
    tbody.textContent = "";
    var rai = f.rai || {};
    var keys = Object.keys(rai);
    keys.forEach(function (k) {
      var tr = el("tr");
      tr.appendChild(el("td", "", RAI_LABELS[k] || k));
      var td = el("td");
      td.appendChild(el("p", "val", rai[k].value));
      var q = el("blockquote");
      q.appendChild(el("span", "", "“" + rai[k].quote + "”"));
      q.appendChild(el("cite", "", "dataset card"));
      td.appendChild(q);
      tr.appendChild(td);
      tbody.appendChild(tr);
    });
    $("rai").hidden = keys.length === 0;
    $("rai-empty").hidden = keys.length !== 0;
    $("rai-empty").textContent = d.model_error || !d.has_card
      ? "No fields filled. " + (!d.has_card ? "This dataset has no card to quote from." : "The model was not run.")
      : "No field had a matching quote in the card.";

    // RAI dropped
    var dropped = f.rai_dropped || {};
    var dk = Object.keys(dropped);
    var det = $("dropped");
    det.hidden = dk.length === 0;
    det.open = false;
    det.querySelector("summary").textContent =
      dk.length + " dropped, no matching quote in the card";
    var ul = det.querySelector("ul");
    ul.textContent = "";
    dk.forEach(function (k) {
      var li = el("li");
      li.appendChild(el("code", "", RAI_LABELS[k] || k));
      li.appendChild(document.createTextNode(": " + (dropped[k].value || "")));
      ul.appendChild(li);
    });

    // JSON
    lastJson = JSON.stringify(d.croissant, null, 2);
    lastName = (d.name || "croissant").replace(/[^\w.-]+/g, "-");
    $("json").textContent = lastJson;
    $("log").textContent = (d.validator_log || "").trim() || "(no output)";

    result.hidden = false;
    result.scrollIntoView({ block: "start" });
  }

  function fillText(node, text) {
    node.textContent = "";
    if (text) node.textContent = text;
    else node.appendChild(el("span", "empty", "not filled"));
  }

  $("copy").addEventListener("click", function () {
    var btn = this;
    var done = function () {
      btn.textContent = "Copied";
      setTimeout(function () { btn.textContent = "Copy"; }, 1500);
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(lastJson).then(done, fallback);
    } else {
      fallback();
    }
    function fallback() {
      var ta = el("textarea");
      ta.value = lastJson;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); done(); } catch (e) { /* ignore */ }
      document.body.removeChild(ta);
    }
  });

  $("download").addEventListener("click", function () {
    var blob = new Blob([lastJson], { type: "application/ld+json" });
    var a = el("a");
    a.href = URL.createObjectURL(blob);
    a.download = lastName + ".croissant.jsonld";
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  });
})();
