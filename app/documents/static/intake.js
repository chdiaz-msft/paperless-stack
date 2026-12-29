// Live intake progress: poll the worker's status while any source is queued or
// processing, update it in place, and refresh a batch's section when a source finishes.
(() => {
  const live = document.getElementById("intake-live");
  if (!live) return;
  const statusUrl = live.dataset.statusUrl;
  const ACTIVE = new Set(["Received", "Processing"]);
  const FAST = 1000;
  const SLOW = 5000;

  const pending = () =>
    [...document.querySelectorAll("article[data-source]")].filter((item) => ACTIVE.has(item.dataset.state));

  function describe(info) {
    if (info.state !== "Processing") return info.state;
    const { stage, done, total } = info.progress || {};
    if (!stage) return "Processing";
    return total ? `Processing · ${stage} ${done} of ${total}` : `Processing · ${stage}`;
  }

  function update(article, info) {
    const label = article.querySelector(".source-state");
    const bar = article.querySelector(".source-progress");
    if (label) label.textContent = describe(info);
    if (bar) {
      const { done = 0, total = 0 } = info.progress || {};
      bar.hidden = info.state !== "Processing";
      if (total) {
        bar.max = total;
        bar.value = done;
      } else {
        bar.removeAttribute("value"); // indeterminate while the stage has no count
      }
    }
    article.dataset.state = info.state;
  }

  async function refreshBatches(ids) {
    // Re-render only the affected batch sections so the upload form keeps its selection.
    const response = await fetch(location.href, { headers: { Accept: "text/html" }, cache: "no-store" });
    if (!response.ok || response.redirected) throw new Error(`Refresh failed: ${response.status}`);
    const fresh = new DOMParser().parseFromString(await response.text(), "text/html");
    const batches = new Set(
      ids.flatMap((id) =>
        [...document.querySelectorAll(`article[data-source="${id}"]`)]
          .map((article) => article.closest("section[data-batch]")?.dataset.batch)
          .filter(Boolean),
      ),
    );
    for (const batch of batches) {
      const current = document.querySelector(`section[data-batch="${batch}"]`);
      const replacement = fresh.querySelector(`section[data-batch="${batch}"]`);
      if (!replacement) throw new Error("Batch unavailable.");
      if (current) current.replaceWith(document.adoptNode(replacement));
    }
  }

  async function poll() {
    const articles = pending();
    if (!articles.length) return; // nothing in flight: stop until the next page load
    const ids = [...new Set(articles.map((article) => article.dataset.source))].slice(0, 100);
    let delay = FAST;
    try {
      const query = ids.map((id) => `id=${encodeURIComponent(id)}`).join("&");
      const response = await fetch(`${statusUrl}?${query}`, {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) throw new Error(`Status failed: ${response.status}`);
      const { sources } = await response.json();
      const finished = [];
      for (const article of articles) {
        if (!ids.includes(article.dataset.source)) continue;
        const info = sources[article.dataset.source];
        if (!info) throw new Error("Source unavailable.");
        if (ACTIVE.has(info.state)) update(article, info);
        else finished.push(article.dataset.source);
      }
      if (finished.length) await refreshBatches([...new Set(finished)]);
      document.getElementById("poll-warning")?.remove();
    } catch (error) {
      console.warn(error);
      if (!document.getElementById("poll-warning")) {
        const warning = document.createElement("span");
        warning.id = "poll-warning";
        warning.className = "error";
        warning.setAttribute("role", "status");
        warning.textContent = " Progress unavailable. Retrying in five seconds. Refresh to check your sign-in.";
        live.append(warning);
      }
      delay = SLOW; // server busy or restarting: back off, keep the last known state
    }
    setTimeout(poll, delay);
  }

  poll();
})();
