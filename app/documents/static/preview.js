document.addEventListener("click", async (event) => {
  const button = event.target.closest("button.preview");
  if (!button) return;

  const row = button.closest("tr");
  const review = row.querySelector("a[href]");
  const source = row.querySelector("small")?.firstChild?.textContent;
  const number = Number(button.dataset.page);
  const dialog = document.createElement("dialog");
  dialog.className = "source-preview";
  dialog.setAttribute("aria-labelledby", "preview-title");
  dialog.setAttribute("aria-describedby", "preview-source");
  dialog.innerHTML = `
    <header>
      <div>
        <h2 id="preview-title"></h2>
        <div id="preview-source"></div>
      </div>
      <a>Open review</a>
      <button type="button" autofocus>Close</button>
    </header>
    <div class="preview-sheet">
      <p role="status">Loading source page…</p>
    </div>`;
  const title = button.dataset.title || review.textContent.trim().replace(/\s+/g, " ");
  const filename = button.dataset.source || source?.split(" · ")[0].trim();
  dialog.querySelector("h2").textContent = title;
  dialog.querySelector("#preview-source").textContent = [filename, `Page ${number}`].filter(Boolean).join(" · ");
  const workspace = new URL(button.dataset.review || review.href, location.href);
  workspace.searchParams.set("page", number);
  dialog.querySelector("a").href = workspace;
  const status = dialog.querySelector("[role=status]");
  let loading;
  dialog.querySelector("button").onclick = () => dialog.close();
  dialog.addEventListener("close", () => {
    loading?.destroy();
    dialog.remove();
    button.focus({ preventScroll: true });
  });
  document.body.append(dialog);
  dialog.showModal();

  try {
    const pdfjs = await import("/static/pdfjs/build/pdf.mjs");
    if (!dialog.open) return;
    pdfjs.GlobalWorkerOptions.workerSrc = "/static/pdfjs/build/pdf.worker.mjs";
    loading = pdfjs.getDocument({ url: button.dataset.url, isEvalSupported: false });
    const pdf = await loading.promise;
    const page = await pdf.getPage(number);
    if (!dialog.open) return;
    const size = page.getViewport({ scale: 1 });
    const viewport = page.getViewport({ scale: 2000 / Math.max(size.width, size.height) });
    const canvas = document.createElement("canvas");
    canvas.width = Math.ceil(viewport.width);
    canvas.height = Math.ceil(viewport.height);
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", `${title}, source page ${number}`);
    await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
    if (!dialog.open) return;
    status.textContent = `Source page ${number} loaded.`;
    status.parentElement.append(canvas);
  } catch {
    if (!dialog.open) return;
    status.className = "preview-error";
    status.textContent = "Could not load the source page. Open review to check the PDF or close and try again.";
  }
});
