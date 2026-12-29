const $ = (selector) => document.querySelector(selector);
const data = JSON.parse($("#review-data").textContent);
const form = $("#review-form");
const type = $("#doc-type");
const note = $("#review-note");
const copy = (value) => structuredClone(value);
const groupingRequired = data.issues.includes("ambiguous_boundary");
const locked = !data.can_edit || groupingRequired || Boolean(data.candidate);

function element(tag, text) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  return node;
}

function button(label, run, description) {
  const node = element("button", label);
  node.type = "button";
  if (description) node.setAttribute("aria-label", description);
  node.addEventListener("click", run);
  return node;
}

const scroll = $("#pdf-scroll");
const sheet = $("#pdf-sheet");
const status = $("#pdf-status");
const pageInput = $("#pdf-page");
let pdfjs, pdf, rendering;
let current = data.pages[0],
  zoom = 1,
  angle = 0,
  renderId = 0;
// Where values are printed. Fetched after load: a scan's first view runs OCR.
let regions = { headers: {}, rows: {}, orientation: {} };
// The clockwise quarter turn that shows a page upright: recorded at intake, or
// found by regions for sources analysed before intake recorded it.
const upright = (number) => data.orientation[number] ?? regions.orientation[number] ?? 0;
let shown = null; // The rendered page: its number, pdf.js page, viewport and highlight layer.
let marked = null; // The highlighted value: {page, rects, reveal}. Rects are unrotated top-left PDF points.
// Fallback when regions have no position: {page, value} or {page, line, product} matched in the text layer.
let cue;

// Highlight only a unique, literal text-layer match on the recorded evidence page.
function markEvidence() {
  sheet.querySelector(".source-match")?.remove();
  const label = `Page ${current} · ${data.pages.includes(current) ? "Current document" : "Other group"}`;
  status.textContent = label;
  if (cue?.page !== current) return;
  // PDF.js can emit each column of a printed row as a separate span.
  const lines = [[]];
  for (const node of sheet.querySelectorAll(".rv-text > :is(span,br)")) {
    if (node.tagName === "BR") lines.push([]);
    else lines.at(-1).push(node);
  }
  const matches = lines.filter((line) => {
    const text = line
      .map((span) => span.textContent)
      .join("")
      .trim();
    if (cue.line) {
      const cells = text.split("|").map((value) => value.trim());
      return cells.length === 8 && cells[0] === cue.line && cells[1] === cue.product;
    }
    return cue.value && (text === cue.value || text.endsWith(`: ${cue.value}`));
  });
  if (matches.length !== 1) return;
  const range = new Range();
  range.setStartBefore(matches[0][0]);
  range.setEndAfter(matches[0].at(-1));
  const bounds = range.getBoundingClientRect();
  const origin = sheet.getBoundingClientRect();
  const marker = element("div");
  marker.className = "source-match";
  marker.setAttribute("aria-hidden", "true");
  Object.assign(marker.style, {
    top: `${bounds.top - origin.top}px`,
    left: `${bounds.left - origin.left}px`,
    width: `${bounds.width}px`,
    height: `${bounds.height}px`,
  });
  sheet.append(marker);
  status.textContent = `${label} · ${cue.line ? "Printed row" : "Source text"} highlighted`;
  const frame = scroll.getBoundingClientRect();
  if (bounds.top < frame.top || bounds.bottom > frame.bottom) {
    scroll.scrollTop += bounds.top - frame.top - frame.height / 3;
  }
}

async function showPage(number = current) {
  if (!Number.isInteger(number) || number < 1 || number > data.page_count) return;
  if (current !== number) scroll.scrollTo(0, 0);
  current = number;
  pageInput.value = current;
  $("#ocr-text").hidden = !data.ocr[current];
  $("#ocr-text pre").textContent = data.ocr[current] ?? "";
  $("#prev-page").disabled = current === 1;
  $("#next-page").disabled = current === data.page_count;
  if (!pdf) return;
  const id = ++renderId;
  rendering?.cancel();
  status.textContent = `Loading page ${current}…`;
  sheet.replaceChildren();
  shown = null;
  try {
    const page = await pdf.getPage(number);
    if (id !== renderId) return;
    const rotation = (page.rotate + upright(number) + angle) % 360;
    const unit = page.getViewport({ scale: 1, rotation });
    const scale = (zoom * (scroll.clientWidth - 20)) / unit.width;
    const viewport = page.getViewport({ scale, rotation });
    const ratio = Math.min(devicePixelRatio, 2, Math.sqrt(16000000 / (viewport.width * viewport.height)));
    const canvas = element("canvas");
    canvas.width = viewport.width * ratio;
    canvas.height = viewport.height * ratio;
    canvas.style.width = `${viewport.width}px`;
    canvas.setAttribute("aria-label", `Source page ${number}`);
    rendering = page.render({
      canvasContext: canvas.getContext("2d"),
      viewport,
      transform: [ratio, 0, 0, ratio, 0, 0],
    });
    await rendering.promise;
    if (id !== renderId) return;
    const text = element("div");
    text.className = "rv-text";
    text.style.setProperty("--scale-factor", scale);
    const marks = element("div");
    marks.className = "rv-marks";
    marks.setAttribute("aria-hidden", "true");
    sheet.replaceChildren(canvas, text, marks);
    shown = { number, page, viewport, marks };
    drawMark();
    status.textContent = `Page ${number} · ${data.pages.includes(number) ? "Current document" : "Other group"}`;
    const layer = new pdfjs.TextLayer({ textContentSource: page.streamTextContent(), container: text, viewport });
    await layer.render();
    if (id === renderId) markEvidence();
  } catch {
    if (id === renderId)
      status.textContent = sheet.firstChild
        ? `Page ${number} · Text selection unavailable`
        : "Cannot render page. Use Open PDF to inspect the source.";
  }
}

function resize(factor) {
  zoom = factor ? Math.min(4, Math.max(0.5, zoom * factor)) : 1;
  $("#zoom-fit").textContent = zoom === 1 ? "Fit" : `${Math.round(zoom * 100)}%`;
  showPage();
}

pageInput.onchange = () => showPage(pageInput.validity.valid && pageInput.value ? pageInput.valueAsNumber : current);
$("#prev-page").onclick = () => showPage(current - 1);
$("#next-page").onclick = () => showPage(current + 1);
$("#zoom-out").onclick = () => resize(0.8);
$("#zoom-fit").onclick = () => resize(0);
$("#zoom-in").onclick = () => resize(1.25);
$("#rotate").onclick = () => {
  angle = (angle + 90) % 360;
  showPage();
};
new ResizeObserver(() => showPage()).observe(scroll);

function drawMark() {
  if (!shown) return;
  shown.marks.replaceChildren();
  if (marked?.page !== shown.number) return;
  const [left, , , top] = shown.page.view;
  const pad = 2;
  // A value printed more than once (e.g. subtotal and total) is outlined everywhere.
  const boxes = marked.rects.map(([x0, y0, x1, y1]) => {
    const [a, b, c, d] = shown.viewport.convertToViewportRectangle([
      left + x0 - pad,
      top - y1 - pad,
      left + x1 + pad,
      top - y0 + pad,
    ]);
    const box = element("div");
    box.className = "rv-mark";
    Object.assign(box.style, {
      left: `${Math.min(a, c)}px`,
      top: `${Math.min(b, d)}px`,
      width: `${Math.abs(c - a)}px`,
      height: `${Math.abs(d - b)}px`,
    });
    return box;
  });
  shown.marks.append(...boxes);
  const box = boxes[0];
  if (!marked.reveal) return;
  marked.reveal = false;
  // Scroll only the preview, never the review form.
  const view = scroll.getBoundingClientRect(),
    mark = box.getBoundingClientRect();
  if (mark.top < view.top || mark.bottom > view.bottom)
    scroll.scrollTop += mark.top - view.top - (view.height - mark.height) / 2;
  if (mark.left < view.left || mark.right > view.right)
    scroll.scrollLeft += mark.left - view.left - (view.width - mark.width) / 2;
}

// Highlight where a value was found on its source page, or clear the highlight.
function mark(region, rects = region?.rects) {
  marked = region && rects?.length ? { page: region.page, rects, reveal: true } : null;
  if (marked) {
    // A located value replaces any text-layer fallback highlight.
    cue = null;
    sheet.querySelector(".source-match")?.remove();
  }
  if (marked && current !== marked.page) showPage(marked.page);
  else drawMark();
}

function evidence(page, target) {
  return button(`p. ${page}`, () => followEvidence(page, target), `View source page ${page}`);
}

function followEvidence(page, target) {
  cue = target && { page, ...target };
  if (cue && marked) {
    marked = null;
    drawMark();
  }
  if (current !== page) showPage(page);
  else if (sheet.querySelector(".rv-text")) markEvidence();
}

const headers = copy(data.headers);
function headerKeys() {
  return (data.required[type.value] ?? ["PO_NUMBER", "VENDOR_NAME", "DOC_DATE"]).filter((key) => key !== "DOC_TYPE");
}

function renderHeaders() {
  const fields = $("#review-headers");
  fields.replaceChildren();
  const changed = !data.standalone && type.value !== data.doc_type;
  if (data.standalone) {
    $("#line-items").hidden = !["Invoice", "Purchase Order"].includes(type.value) && !rows.length;
  }
  $("#type-notice").hidden = !changed;
  const pending = changed || locked;
  for (const btn of form.querySelectorAll('[value="save"], [value="approve"]')) btn.disabled = pending;
  for (const control of form.querySelectorAll(
    "#add-row, #line-currency, #review-rows select, #review-rows .rv-actions button",
  )) {
    control.disabled = !data.can_edit || pending;
  }
  for (const input of body.querySelectorAll("input")) input.readOnly = !data.can_edit || pending;
  for (const key of headerKeys()) {
    const block = element("div");
    const label = element("label", fieldLabel(key));
    const multiline = key === "PO_NUMBER";
    const input = element(multiline ? "textarea" : "input");
    input.id = label.htmlFor = `header-${key}`;
    input.setAttribute("aria-label", key);
    if (key === "DOC_DATE") input.type = "date";
    if (key === "TOTAL_AMOUNT") input.inputMode = "decimal";
    input.value = multiline ? (headers[key] ?? []).join("\n") : (headers[key] ?? "");
    input.readOnly = !data.can_edit || pending;
    input.oninput = () => {
      headers[key] = multiline ? input.value.split("\n") : input.value;
    };
    block.append(label);
    const source = data.evidence[key];
    const target = source ? { value: multiline ? (data.headers[key] ?? []).join(", ") : data.headers[key] } : undefined;
    if (source) block.append(evidence(source, target));
    const locate = () => {
      const located = regions.headers[key] ?? {}; // Looked up late: regions load after the page.
      // A PO list highlights the PO on the caret's line. Edited values keep no position.
      const caretLine = input.value.slice(0, input.selectionStart).split("\n").length - 1;
      const region = located[multiline ? input.value.split("\n")[caretLine]?.trim() : data.headers[key]];
      mark(region);
      if (!region) followEvidence(source ?? current, target);
    };
    input.onfocus = locate;
    if (multiline) input.onclick = input.onkeyup = locate;
    block.append(input);
    if (multiline) {
      block.append(element("small", "One PO per line. Remove a line to unlink it when saved."));
      for (const link of data.po_links) {
        const item = element("div");
        const file = element("a", link.key);
        file.href = `/?po=${encodeURIComponent(link.key)}&mode=exact`;
        item.append(
          file,
          element(
            "small",
            ` · ${link.reviewed && data.state === "Indexed" ? "Reviewed" : "Provisional"} · ${link.origin} `,
          ),
        );
        if (link.page) item.append(evidence(link.page));
        block.append(item);
      }
    }
    fields.append(block);
  }
}
const typeTarget = { value: data.doc_type };
if (data.evidence.DOC_TYPE) type.before(evidence(data.evidence.DOC_TYPE, typeTarget));
type.onfocus = () => {
  const region = regions.headers.DOC_TYPE?.[data.doc_type];
  mark(region);
  if (!region && data.evidence.DOC_TYPE) followEvidence(data.evidence.DOC_TYPE, typeTarget);
};
type.onchange = renderHeaders;

const rows = copy(data.rows);
const currency = $("#line-currency");
const defaultCurrency = data.table?.currency ?? "USD";
for (const row of rows) row.CURRENCY ||= defaultCurrency;
function currencyOptions(select, value) {
  for (const code of new Set([...data.currencies, ...(value ? [value] : [])])) {
    select.add(new Option(code, code));
  }
  select.value = value;
}
function renderCurrency() {
  if (!currency) return;
  const values = new Set(rows.map((row) => row.CURRENCY));
  const value = values.size === 1 ? [...values][0] : rows.length ? "" : defaultCurrency;
  currency.replaceChildren();
  if (!value) currency.add(new Option("Mixed currencies", ""));
  currencyOptions(currency, value);
}
if (currency) {
  currency.onchange = () => {
    if (!currency.value) return;
    for (const row of rows) row.CURRENCY = currency.value;
    renderRows();
  };
}
const body = $("#review-rows tbody");
const rowView = $("#row-view");
const savedRows = new Map(data.rows.map((row) => [row.id, row]));
function rowCue(row) {
  const saved = savedRows.get(row.id);
  if (!saved?.LINE_NUMBER || !saved.INTERNAL_PRODUCT_NUMBER) return;
  return { line: saved.LINE_NUMBER, product: saved.INTERNAL_PRODUCT_NUMBER };
}
// Rows keep the position they were extracted at, while they stay on that page.
function rowRegion(row) {
  const located = row.id ? regions.rows[row.id] : null;
  return located?.page === row.page ? located : null;
}
function locateRow(row) {
  const region = rowRegion(row);
  mark(region);
  if (!region) followEvidence(row.page, rowCue(row));
}
let singleRow = false;
let activeRow = 0;
for (const th of $("#review-rows thead").querySelectorAll("th")) {
  if (data.row_fields.includes(th.textContent)) th.textContent = fieldLabel(th.textContent);
}

function selectRow(index) {
  activeRow = Math.max(0, Math.min(index, rows.length - 1));
  if (!rows.length) singleRow = false;
  rowView.disabled = !rows.length;
  rowView.textContent = singleRow ? "Show table" : "One row at a time";
  $("#row-nav").hidden = !singleRow;
  $("#line-items").classList.toggle("single", singleRow);
  for (const tr of body.rows) tr.hidden = singleRow && tr.sectionRowIndex !== activeRow;
  if (!singleRow) return;
  $("#row-position").textContent = `Row ${activeRow + 1} of ${rows.length}`;
  $("#previous-row").disabled = activeRow === 0;
  $("#next-row").disabled = activeRow === rows.length - 1;
  locateRow(rows[activeRow]);
}
rowView.onclick = () => {
  singleRow = !singleRow;
  selectRow(activeRow);
};
$("#previous-row").onclick = () => selectRow(activeRow - 1);
$("#next-row").onclick = () => selectRow(activeRow + 1);
body.addEventListener("focusin", (event) => {
  activeRow = event.target.closest("tr").sectionRowIndex;
});

function pagesOf(row) {
  return row.pages ?? data.row_details[row.id]?.pages ?? [row.page];
}

function assignPages(row, selected) {
  row.pages = data.pages.filter((n) => n === row.page || selected.includes(n));
}

function renderRows(focusIndex) {
  body.replaceChildren();
  renderCurrency();
  $("#row-count").textContent = `(${rows.length})`;
  rows.forEach((row, index) => {
    const tr = body.insertRow();
    tr.dataset.row = row.id ?? "";
    const label = `Row ${index + 1}`;
    const title = element("th", index + 1);
    title.scope = "row";
    tr.append(title);
    const page = element("select");
    page.setAttribute("aria-label", `${label} page`);
    for (const n of data.pages) page.add(new Option(n, n));
    page.value = row.page;
    page.required = true;
    page.disabled = locked;
    page.onchange = () => {
      const other = pagesOf(row).filter((n) => n !== row.page);
      row.page = Number(page.value);
      assignPages(row, other);
      showPage(row.page);
      renderRows(index);
    };
    const source = tr.insertCell();
    source.dataset.field = "Source page";
    source.append(
      page,
      button("View", () => locateRow(row), `View ${label} source`),
    );
    if (data.pages.length > 1) {
      const coverage = element("select");
      coverage.multiple = true;
      coverage.size = Math.min(3, data.pages.length);
      coverage.disabled = locked;
      coverage.setAttribute("aria-label", `${label} source pages`);
      for (const n of data.pages) {
        const option = new Option(`p. ${n}`, n, false, pagesOf(row).includes(n));
        option.disabled = n === row.page;
        coverage.add(option);
      }
      coverage.onchange = () => {
        assignPages(
          row,
          [...coverage.selectedOptions].map((o) => Number(o.value)),
        );
        for (const option of coverage.options) option.selected = row.pages.includes(Number(option.value));
      };
      source.append(element("small", "Coverage"), coverage);
    }
    const detail = data.row_details[row.id];
    for (const key of data.row_fields) {
      const input = element(key === "CURRENCY" ? "select" : "input");
      input.setAttribute("aria-label", `${label} ${key}`);
      input.value = row[key] ?? "";
      input.readOnly = locked;
      if (key === "CURRENCY") {
        currencyOptions(input, row[key] ?? defaultCurrency);
        input.disabled = locked;
      }
      if (data.numeric.includes(key)) input.inputMode = "decimal";
      const refs = detail?.evidence.fields?.[key] ?? [];
      input.onfocus = () => {
        const region = rowRegion(row);
        mark(region, region?.cells[key] ?? region?.rects);
        if (!region) {
          followEvidence(refs.find((n) => pagesOf(row).includes(n)) ?? row.page, refs.length ? rowCue(row) : undefined);
        }
      };
      input.oninput = () => {
        row[key] = input.value || null;
        if (key === "CURRENCY") renderCurrency();
      };
      const cell = tr.insertCell();
      cell.dataset.field = fieldLabel(key);
      cell.append(input);
      for (const n of refs) cell.append(evidence(n, rowCue(row)));
      if (detail?.overrides.includes(key)) cell.append(element("small", "Corrected"));
    }
    if (!locked) {
      const actions = tr.insertCell();
      actions.className = "rv-actions";
      for (const delta of [-1, 1]) {
        if (!rows[index + delta]) continue;
        actions.append(
          button(
            delta < 0 ? "↑" : "↓",
            () => {
              rows.splice(index, 1);
              rows.splice(index + delta, 0, row);
              renderRows(index + delta);
            },
            `Move ${label} ${delta < 0 ? "up" : "down"}`,
          ),
        );
      }
      actions.append(
        button(
          "Split",
          () => {
            const blank = Object.fromEntries(data.row_fields.map((field) => [field, null]));
            row.parents ??= row.id ? [row.id] : [];
            rows.splice(index + 1, 0, {
              ...blank,
              CURRENCY: row.CURRENCY,
              page: row.page,
              pages: [...pagesOf(row)],
              parents: [...row.parents],
            });
            renderRows(index + 1);
          },
          `Split ${label}`,
        ),
      );
      if (index > 0)
        actions.append(
          button(
            "Merge up",
            () => {
              if (
                !confirm(
                  "Keep the preceding row's values and fill only its empty cells from this row? Check quantities and amounts manually.",
                )
              )
                return;
              const previous = rows[index - 1];
              assignPages(previous, [...pagesOf(previous), ...pagesOf(row)]);
              previous.parents = [
                ...new Set([
                  ...(previous.parents ?? (previous.id ? [previous.id] : [])),
                  ...(row.parents ?? (row.id ? [row.id] : [])),
                ]),
              ];
              previous.id ??= row.id;
              for (const key of data.row_fields) previous[key] ??= row[key] ?? null;
              rows.splice(index, 1);
              renderRows(index - 1);
            },
            `Merge ${label} into previous row`,
          ),
        );
      actions.append(
        button(
          "Remove",
          () => {
            rows.splice(index, 1);
            renderRows(Math.min(index, rows.length - 1));
          },
          `Remove ${label}`,
        ),
      );
    }
  });
  selectRow(focusIndex ?? activeRow);
  if (focusIndex != null) (body.rows[focusIndex]?.querySelector("input") ?? $("#add-row")).focus();
}
$("#add-row")?.addEventListener("click", () => {
  const row = Object.fromEntries(data.row_fields.map((field) => [field, null]));
  row.CURRENCY = currency?.value || defaultCurrency;
  row.page = data.pages.includes(current) ? current : data.pages[0];
  rows.push(row);
  renderRows(rows.length - 1);
});
renderRows();
renderHeaders();

function comparison() {
  const candidate = data.candidate;
  const table = element("table");
  const head = table.createTHead().insertRow();
  for (const title of ["Field", "Saved", "Proposed"]) head.append(element("th", title));
  const body = table.createTBody();
  const fields = new Set([...Object.keys(data.headers), ...Object.keys(candidate.headers)]);
  fields.delete("DOC_TYPE");
  for (const key of ["DOC_TYPE", ...fields, "rows", "issues"]) {
    const row = body.insertRow();
    row.append(element("th", key));
    for (const version of [data, candidate]) {
      const cell = row.insertCell();
      if (key === "rows") {
        for (const [index, line] of version.rows.entries()) {
          const entry = element("p");
          entry.append(element("strong", `Row ${index + 1} `), evidence(line.page));
          if (version === candidate && data.can_edit) {
            const match = element("select");
            match.className = "rv-match";
            match.multiple = true;
            match.size = Math.min(data.rows.length + 1, 5);
            match.setAttribute("aria-label", `Proposed row ${index + 1} corresponds to`);
            match.add(new Option("New row", "new"));
            for (const [i, saved] of data.rows.entries()) match.add(new Option(`Saved row ${i + 1}`, saved.id));
            entry.append(element("small", "Select all saved parents (Ctrl for multiple), or New row."), match);
          }
          for (const field of data.row_fields) {
            if (line[field] != null) entry.append(element("div", `${field}: ${line[field]}`));
          }
          cell.append(entry);
        }
        if (!version.rows.length) cell.textContent = "—";
      } else {
        const value = key === "DOC_TYPE" ? version.doc_type : key === "issues" ? version.issues : version.headers[key];
        cell.textContent = (Array.isArray(value) ? value.join("\n") : value) || "—";
        if (version.evidence[key]) cell.append(evidence(version.evidence[key]));
      }
    }
  }
  $("#comparison").append(table);
}
if (data.candidate) comparison();

const groups = copy(data.groups);
const thumbs = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    const canvas = entry.target;
    thumbs.unobserve(canvas);
    pdf
      .getPage(Number(canvas.dataset.page))
      .then((page) => {
        const viewport = page.getViewport({ scale: 180 / page.getViewport({ scale: 1 }).width });
        canvas.width = viewport.width;
        canvas.height = viewport.height;
        return page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
      })
      .catch(() => canvas.remove());
  }
});

function renderGroups(focusPage) {
  const editor = $("#groups");
  thumbs.disconnect();
  editor.replaceChildren();
  groups.forEach((pages, i) => {
    const heading = element("h3", `Document ${i + 1}`);
    if (data.can_edit && i > 0)
      heading.append(
        button("Merge with previous", () => {
          groups[i - 1].push(...groups.splice(i, 1)[0]);
          renderGroups(pages[0]);
        }),
      );
    const list = element("div");
    list.className = "rv-pages";
    pages.forEach((number, j) => {
      const tile = element("div");
      const view = button(`Page ${number}`, () => showPage(number));
      view.id = `thumb-${number}`;
      if (pdf) {
        const canvas = element("canvas");
        canvas.dataset.page = number;
        view.prepend(canvas);
        thumbs.observe(canvas);
      }
      tile.append(view);
      if (data.can_edit) {
        for (const delta of [-1, 1]) {
          const target = pages[j + delta] ? pages : groups[i + delta];
          if (!target) continue;
          const index = target === pages ? j + delta : delta < 0 ? target.length - 1 : 0;
          tile.append(
            button(
              delta < 0 ? "←" : "→",
              () => {
                [target[index], pages[j]] = [number, target[index]];
                renderGroups(number);
              },
              `Move page ${number} ${delta < 0 ? "earlier" : "later"}`,
            ),
          );
        }
        if (j > 0)
          tile.append(
            button(
              "Split before",
              () => {
                groups.splice(i + 1, 0, pages.splice(j));
                renderGroups(number);
              },
              `Split before page ${number}`,
            ),
          );
      }
      list.append(tile);
    });
    editor.append(heading, list);
  });
  if (focusPage) $(`#thumb-${focusPage}`).focus();
}
$("#reset-groups")?.addEventListener("click", () => {
  groups.splice(0, groups.length, ...copy(data.groups));
  renderGroups();
});
renderGroups();

function focusTarget(node) {
  if (!node) return;
  node.focus({ preventScroll: true });
  node.scrollIntoView({ block: "center", inline: "center" });
}

function goToIssue(issue) {
  const message = issue.toLowerCase().replaceAll("_", " ");
  const rowMatch = message.match(/^row (\d+):/);
  const pageMatch = message.match(/^page (\d+):/);
  if (rowMatch) {
    const row = data.rows[Number(rowMatch[1]) - 1];
    const tr = [...body.rows].find((item) => item.dataset.row === row?.id);
    if (tr) selectRow(tr.sectionRowIndex);
    const quantity = data.doc_type === "Invoice" ? "INVOICED_QUANTITY" : "ORDERED_QUANTITY";
    const field = message.includes("discount percent")
      ? "DISCOUNT_PERCENT"
      : message.includes("product")
        ? "DESCRIPTION"
        : message.includes("quantity")
          ? ([quantity, "UNIT_PRICE", "LINE_AMOUNT"].find((key) => !row?.[key]) ?? quantity)
          : message.includes("amount")
            ? "LINE_AMOUNT"
            : "LINE_NUMBER";
    focusTarget(tr?.querySelector(`[aria-label$=" ${field}"]`) ?? $("#line-items"));
  } else if (message.includes("grouping") || message.includes("boundary") || message.includes("sequence")) {
    $("#page-editor").open = true;
    const page = pageMatch ? Number(pageMatch[1]) : data.pages[0];
    showPage(page);
    focusTarget($(`#thumb-${page}`));
  } else if (pageMatch) {
    showPage(Number(pageMatch[1]));
    focusTarget(message.includes("line item") ? $("#line-items") : $("#pdf-scroll"));
  } else if (message.includes("proposal")) {
    focusTarget($("#proposal summary"));
  } else if (message.includes("type")) {
    focusTarget(type);
  } else if (/line items?|row|currenc/.test(message)) {
    focusTarget($("#line-items"));
  } else {
    const field =
      headerKeys().find((key) => message.includes(key.toLowerCase().replaceAll("_", " "))) ??
      Object.entries({ po: "PO_NUMBER", vendor: "VENDOR_NAME", date: "DOC_DATE", total: "TOTAL_AMOUNT" }).find(
        ([word]) => message.includes(word),
      )?.[1];
    const page = data.pages.find((n) => data.page_issues[n]?.includes(issue));
    showPage(page ?? data.evidence[field] ?? data.pages[0]);
    focusTarget(document.getElementById(`header-${field}`) ?? $("#pdf-scroll"));
  }
}

const blockers = data.eligibility.blockers;
const issues = new Set([...blockers, ...data.issues]);
const issueNames = {
  ambiguous_boundary: "Confirm where this document starts and ends",
  conflicting_po: "Check conflicting PO references",
  placeholder_po: "Replace the placeholder PO number",
  uncertain_row: "Check uncertain line items against the source",
  handwriting_unverified: "Verify handwritten information on the original",
  self_organization_not_vendor: "Enter the supplier, not the receiving organization",
  ocr_unverified: "Verify OCR text against the original",
  orientation_uncertain: "Check which way up the scanned page reads",
  unknown_type: "Choose a document type and rerun extraction",
};
for (const issue of new Set([...blockers, ...(data.display_issues ?? data.issues)])) {
  const item = element("li");
  const label =
    issueNames[issue] ??
    issue
      .replaceAll("_", " ")
      .replace(/^./, (c) => c.toUpperCase())
      .replace(/\bpo\b/i, "PO");
  item.append(
    button(label, () => goToIssue(issue)),
    element("small", blockers.includes(issue) ? " Blocks approval" : " From extraction · verify and explain"),
  );
  $("#issue-links").append(item);
}
const query = new URLSearchParams(location.search);
if (issues.has(query.get("issue"))) goToIssue(query.get("issue"));
else if (query.has("grouping")) goToIssue("grouping");
else if (query.has("row")) {
  singleRow = true;
  goToIssue(`Row ${Number(query.get("row"))}:`);
} else if (query.has("field")) goToIssue(query.get("field"));
if (query.has("page")) showPage(Number(query.get("page")));

form.querySelector('[href="#review-history"]').addEventListener("click", (event) => {
  event.preventDefault();
  $("#review-history").open = true;
  focusTarget($("#review-history > summary"));
});

const actionNames = {
  save: "Changes saved",
  approve: "Review approved",
  rerun: "Extraction rerun",
  accept: "Proposal accepted",
  discard: "Saved values kept",
  retry_sync: "Sync retried",
  Grouped: "Source pages grouped",
  Extracted: "Values extracted",
};
const eventTime = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "long",
});

function fieldLabel(key) {
  return key
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/^./, (c) => c.toUpperCase())
    .replace(/\b(po|sku|uom|upc)\b/gi, (word) => word.toUpperCase());
}

function describeChanges(records, before, after) {
  const table = element("table");
  table.className = "rv-changes";
  const head = table.createTHead().insertRow();
  for (const label of ["Field", "Before", "After"]) {
    const th = element("th", label);
    th.scope = "col";
    head.append(th);
  }
  const body = table.createTBody();
  function change(label, prior, next, oldPage, newPage) {
    if (JSON.stringify(prior) === JSON.stringify(next)) return;
    const row = body.insertRow();
    const field = element("th", label);
    field.scope = "row";
    row.append(field);
    for (const [value, page] of [
      [prior, oldPage],
      [next, newPage],
    ]) {
      const cell = row.insertCell();
      const text = Array.isArray(value) ? value.join("\n") : value;
      if (text == null || text === "") cell.append(element("small", "None"));
      else cell.textContent = text;
      if (page) cell.append(evidence(page));
    }
  }
  if (Array.isArray(before) && after?.groups) {
    const describe = (groups) => groups.map((pages, i) => `${i + 1}: ${pages.join(", ")}`);
    change("Page groups", describe(before), describe(after.groups));
  } else if (before?.headers && after?.headers) {
    change("Review state", before.state, after.state);
    change("Document type", before.doc_type, after.doc_type, before.evidence?.DOC_TYPE, after.evidence?.DOC_TYPE);
    for (const key of new Set([...Object.keys(before.headers), ...Object.keys(after.headers)])) {
      if (key !== "DOC_TYPE") {
        change(fieldLabel(key), before.headers[key], after.headers[key], before.evidence?.[key], after.evidence?.[key]);
      }
    }
    describeRowChanges(before, after, change);
    if (!body.rows.length)
      records.before(element("small", "No changes to review state, header values or line item values."));
  } else if (before?.state && after?.state) {
    change("Sync state", before.state, after.state);
  }
  if (body.rows.length) records.before(table);
}

function describeRowChanges(before, after, change) {
  const index = (rows) => new Map(rows.map((row, i) => [row.id, { row, number: i + 1 }]));
  const previous = index(before.rows ?? []);
  const current = index(after.rows ?? []);
  const names = { split: "Split", merge: "Merge", add: "Added", delete: "Removed" };
  const labels = (ids, rows) => ids.map((id) => `Row ${rows.get(id)?.number ?? "unknown"}`);
  for (const edge of after.row_changes ?? []) {
    change(names[edge.action] ?? edge.action, labels(edge.from, previous), labels(edge.to, current));
  }

  // Row numbers can change. Compare values only across a shared, saved row ID.
  const retained = [...previous.keys()].filter((id) => current.has(id));
  let position = 0;
  for (const id of new Set([...current.keys(), ...previous.keys()])) {
    const old = previous.get(id);
    const next = current.get(id);
    const prior = old?.row;
    const row = next?.row;
    const label = !old ? `Added row ${next.number}` : !next ? `Removed row ${old.number}` : `Row ${next.number}`;
    if (old && next && retained[position++] !== id) change(`${label} position`, old.number, next.number);
    change(`${label} page`, prior?.page, row?.page);
    const oldDetail = before.row_details?.[id];
    const newDetail = after.row_details?.[id];
    const oldPages = oldDetail?.pages;
    const newPages = newDetail?.pages;
    if (oldPages?.length > 1 || newPages?.length > 1) {
      change(`${label} coverage`, oldPages?.join(", "), newPages?.join(", "));
    }
    for (const key of data.row_fields) {
      change(
        `${label} · ${fieldLabel(key)}`,
        prior?.[key] ?? null,
        row?.[key] ?? null,
        oldDetail?.evidence?.fields?.[key]?.[0],
        newDetail?.evidence?.fields?.[key]?.[0],
      );
    }
  }
}

form.querySelectorAll(".rv-event").forEach((event, index) => {
  const { action, before, after, time } = data.history[index];
  event.querySelector("summary strong").textContent = actionNames[action] ?? action;
  event.querySelector("time").textContent = eventTime.format(new Date(time));
  const records = event.querySelector(".rv-audit");
  event.addEventListener("toggle", () => describeChanges(records, before, after), { once: true });
  records.addEventListener(
    "toggle",
    () => {
      records.append(
        element("strong", "Before"),
        element("pre", JSON.stringify(before, null, 2)),
        element("strong", "After"),
        element("pre", JSON.stringify(after, null, 2)),
      );
    },
    { once: true },
  );
});

function valuesChanged() {
  return JSON.stringify(headers) !== JSON.stringify(data.headers) || JSON.stringify(rows) !== JSON.stringify(data.rows);
}
function groupsChanged() {
  return JSON.stringify(groups) !== JSON.stringify(data.groups);
}
let saved = false;
window.addEventListener("beforeunload", (event) => {
  if (
    !saved &&
    data.can_edit &&
    (note.value ||
      type.value !== data.doc_type ||
      valuesChanged() ||
      groupsChanged() ||
      form.querySelector(".rv-match option:checked"))
  ) {
    event.preventDefault();
    event.returnValue = true;
  }
});

async function submitReview(submitter) {
  const error = $("#review-error");
  const submission = new FormData(form, submitter);
  error.hidden = true;
  form.inert = true;
  try {
    const response = await fetch(data.url, {
      method: "POST",
      body: submission,
      redirect: "error",
      headers: { Accept: "application/json", "X-Review-Workspace": "1" },
    });
    const result = response.headers.get("Content-Type")?.includes("application/json") ? await response.json() : {};
    if (response.ok && result.url) {
      saved = true;
      location.replace(result.url);
      return;
    }
    error.textContent = `${result.error ?? "Cannot save. Check your access and session."} Your edits remain here. `;
    if (response.status === 409) {
      const link = element("a", "Open latest version in a new tab to compare and reapply edits");
      link.href = result.url ?? data.url;
      link.target = "_blank";
      link.rel = "noopener";
      error.append(link);
    } else if (response.status === 400 && result.error) {
      error.append(button("Check details", () => goToIssue(result.error)));
    }
  } catch {
    error.textContent = "Save not confirmed. Your edits remain here. Check the latest revision before retrying.";
  }
  form.inert = false;
  error.hidden = false;
  focusTarget(error);
}

// Do not let Enter in a grid cell trigger the first action (possibly Accept).
form.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target.matches("input")) event.preventDefault();
});
note?.addEventListener("input", () => note.setCustomValidity(""));
form.onsubmit = (event) => {
  event.preventDefault();
  const action = event.submitter?.value;
  if (!data.can_edit || !action || form.inert) return;
  if (!data.standalone && ["save", "approve"].includes(action) && type.value !== data.doc_type) return;
  if ((action === "regroup" || (action === "approve" && data.issues.length)) && !note.value.trim()) {
    note.setCustomValidity("Enter a review note before continuing.");
    note.reportValidity();
    note.setCustomValidity("");
    return;
  }
  const warnings = [];
  if (action === "accept") {
    const matches = [];
    for (const select of form.querySelectorAll(".rv-match")) {
      const parents = [...select.selectedOptions].map((option) => option.value);
      if (!parents.length || (parents.length > 1 && parents.includes("new"))) {
        select.setCustomValidity("Choose saved parents or New row, not both.");
        select.reportValidity();
        select.setCustomValidity("");
        return;
      }
      matches.push(parents[0] === "new" ? null : parents);
    }
    form.elements.correspondence.value = JSON.stringify(matches);
    const used = matches.flat();
    const deleted = data.rows.filter((row) => !used.includes(row.id));
    form.elements.deleted.value = JSON.stringify(deleted.map((row) => row.id));
    if (deleted.length) warnings.push(`Remove ${deleted.length} unmatched saved row(s)?`);
    if (used.some((id, i) => id && used.indexOf(id) !== i))
      warnings.push("Split repeated saved rows across the selected proposals?");
    warnings.push("Replace saved fields and rows with this proposal?");
  }
  if (action === "regroup") warnings.push("Re-extract changed groups and retire their current values?");
  if (!["rerun", "save", "approve"].includes(action) && type.value !== data.doc_type)
    warnings.push("Your type selection will not be applied.");
  if (!["save", "approve"].includes(action) && valuesChanged()) {
    warnings.push("Unsaved edits to fields and rows will be lost.");
  }
  if (action !== "regroup" && groupsChanged()) {
    warnings.push("Unapplied page changes will be lost.");
  }
  if (warnings.length && !confirm(`${warnings.join("\n")}\nContinue?`)) return;
  const values = {};
  for (const key of headerKeys()) {
    values[key] =
      key === "PO_NUMBER" ? (headers[key] ?? []).map((v) => v.trim()).filter(Boolean) : headers[key]?.trim() || null;
  }
  form.elements.headers.value = JSON.stringify(values);
  form.elements.rows.value = JSON.stringify(rows);
  form.elements.groups.value = JSON.stringify(groups);
  submitReview(event.submitter);
};

async function loadPdf() {
  try {
    pdfjs = await import("/static/pdfjs/build/pdf.mjs");
    pdfjs.GlobalWorkerOptions.workerSrc = "/static/pdfjs/build/pdf.worker.mjs";
    pdf = await pdfjs.getDocument({ url: data.pdf_url, isEvalSupported: false }).promise;
    showPage();
    renderGroups();
  } catch {
    status.textContent = "PDF unavailable. Try Open PDF to view the source.";
  }
}
loadPdf();

async function loadRegions() {
  try {
    const response = await fetch(data.regions_url, { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const before = upright(current);
    regions = await response.json();
    if (upright(current) !== before) showPage();
  } catch {
    return; // Highlights are an aid: without them fields still jump to their page.
  }
  // Highlight the field already being reviewed.
  document.activeElement?.onfocus?.();
}
loadRegions();
