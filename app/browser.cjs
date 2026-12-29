const { chromium, expect } = require("@playwright/test");
const { once } = require("node:events");
const path = require("node:path");

async function run() {
  const baseURL = process.argv[2];
  const password = process.env.LAB_BROWSER_PASSWORD;
  delete process.env.LAB_BROWSER_PASSWORD;
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    const errors = [];
    const signIn = async (username) => {
      const page = await browser.newPage({ baseURL });
      page.setDefaultTimeout(10000);
      page.on("pageerror", (error) => errors.push(error.message));
      await page.route("**/*", (route) =>
        new URL(route.request().url()).origin === baseURL ? route.continue() : route.abort(),
      );
      await page.goto("/intake/");
      await page.getByLabel("Username").fill(username);
      await page.getByLabel("Password").fill(password);
      await page.getByRole("button", { name: "Sign in" }).click();
      return page;
    };

    const page = await signIn("reviewer");
    await page.getByRole("button", { name: "Queue sample batch" }).click();
    const sample = page.locator("[data-batch]").filter({ hasText: "shipping-" });
    await expect(sample).toContainText("3 unique sources");
    await page
      .getByLabel("Choose PDFs")
      .setInputFiles(
        ["supplier-a.pdf", "exceptions.pdf"].map((file) => path.resolve(__dirname, "..", "phase1", "fixtures", file)),
      );
    await page.getByRole("button", { name: "Queue files" }).click();
    const supplier = page.locator("article").filter({ hasText: "supplier-a.pdf" });
    await expect(supplier).toContainText("Received");

    // The Django test runs the worker against the live server's test database.
    process.stdout.write("uploaded\n");
    await once(process.stdin, "data");
    process.stdin.pause();
    await expect(sample).toContainText("6 logical documents");
    const samplePO = await sample.locator(".batch-links a").first().innerText();
    await sample.getByRole("link", { name: /Overstock Sheet/ }).click();
    await expect(page.locator(".rv-text")).toContainText(`File with order ${samplePO}`);
    await expect(page.locator("#header-PO_NUMBER")).toHaveValue("");
    await page.locator("#header-PO_NUMBER").fill(samplePO);
    await page.getByLabel("Review note").fill("Verified against the dock note on page 4.");
    await page.getByRole("button", { name: "Approve review" }).click();
    await expect(page.locator(".rv-tag")).toHaveText("Indexed");
    await page.getByRole("link", { name: samplePO, exact: true }).click();
    await expect(page.locator(".results tbody tr")).toHaveCount(6);
    await expect(page.locator(".library")).toContainText("1 indexed · 5 provisional");
    await page.locator(".ledger summary").click();
    await expect(page.locator(".ledger")).toContainText("649.20");
    await expect(page.locator(".ledger")).toContainText("693.60");
    await page.locator(".ledger").getByRole("link", { name: "00634" }).first().click();
    await expect(page.locator(".ledger tbody tr:has(td)")).toHaveCount(2);
    await expect(page.locator(".ledger")).toContainText("36");
    await expect(page.locator(".ledger")).toContainText("48");
    await page
      .locator(".ledger tbody")
      .filter({ hasText: "Purchase Order" })
      .getByRole("link", { name: /Line 3/ })
      .click();
    await expect(page.locator("#pdf-status")).toContainText("Page 2 · Current document");
    // Located rows are outlined from regions; the text-layer match is the fallback.
    await expect(page.locator("#pdf-sheet :is(.rv-mark, .source-match)").first()).toBeVisible();
    await expect(page.getByLabel("Row 3 ORDERED_QUANTITY")).toHaveValue("48");
    await page.getByLabel("Review note").fill("Checked PO quantities against both pages.");
    await page.getByRole("button", { name: "Approve review" }).click();
    await expect(page.locator(".rv-tag")).toHaveText("Indexed");
    await page.getByRole("link", { name: "Batches" }).click();
    await sample.getByRole("link", { name: /Invoice · pp/ }).click();
    await page.getByLabel("Review note").fill("Checked invoiced items against the original.");
    await page.getByRole("button", { name: "Approve review" }).click();
    await page.getByRole("link", { name: "Compare with purchase order" }).click();
    await expect(page.locator("main")).toContainText("44.40");
    await expect(page.locator("main")).toContainText("00634");
    await page.getByRole("link", { name: "AP exceptions", exact: true }).first().click();
    await expect(page.locator("main h1")).toBeVisible();
    await page.getByRole("link", { name: "Repeat bills", exact: true }).first().click();
    await expect(page.locator("main h1")).toBeVisible();
    await page.getByRole("link", { name: "Batches" }).click();
    // No reload: the intake page polls the worker and refreshes the batch itself.
    await expect(supplier).toContainText("8 documents");
    const exception = page.locator("article").filter({ hasText: "exceptions.pdf" });
    const correctionUrl = await exception
      .getByRole("link", { name: "Pick List · pp. 1", exact: true })
      .getAttribute("href");

    await page.getByRole("link", { name: "Library" }).click();
    await page.locator(".links a").filter({ hasText: "000123-A" }).click();
    await expect(page.locator(".results")).toContainText("BOL-A-001");
    await page.locator(".ledger summary").click();
    await expect(page.locator(".ledger")).toContainText("1.2345");
    await expect(page.locator(".ledger tbody")).toHaveCount(2);
    const bol = page.locator(".results tr").filter({ hasText: "BOL-A-001" });
    await bol.getByRole("button", { name: "Preview" }).click();
    await expect(page.locator("dialog canvas")).toBeVisible();
    await expect(page.locator("dialog")).toContainText("supplier-a.pdf");
    await page.keyboard.press("Escape");
    await expect(bol.getByRole("button", { name: "Preview" })).toBeFocused();
    await bol.getByRole("link", { name: "000124-A" }).click();
    await expect(page.locator(".results tbody tr")).toHaveCount(4);
    await expect(bol).toHaveCount(1);
    await page.getByRole("link", { name: "Review queue" }).click();
    await page.locator(".reasons a").filter({ hasText: "Missing PO number" }).click();
    await expect(page.locator("#id_issue")).toHaveValue("Missing PO_NUMBER");
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await page.setViewportSize({ width: 1280, height: 720 });

    const search = async (po) => {
      await page.getByRole("link", { name: "Library" }).click();
      await page.getByRole("textbox", { name: "PO number" }).fill(po);
      await page.getByRole("combobox", { name: "Document type" }).fill("Purchase Order");
      await page.getByRole("button", { name: "Search" }).click();
      await expect(page.locator(".results tbody tr")).toHaveCount(1);
      await expect(page.locator(".results")).toContainText(po);
    };
    await search("000123-A");
    await page.getByRole("link", { name: "Purchase Order", exact: true }).click();
    const orderUrl = page.url();
    const originalUrl = await page.getByRole("link", { name: "Open PDF" }).getAttribute("href");
    await expect(page.locator("#pdf-sheet canvas")).toBeVisible({ timeout: 15000 });
    await page.getByRole("button", { name: "Next page" }).click();
    await expect(page.locator("#pdf-status")).toContainText("Page 2");

    const po = page.getByLabel("PO_NUMBER", { exact: true });
    const price = page.getByLabel("Row 1 UNIT_PRICE");
    await expect(po).toHaveValue("000123-A");
    await expect(price).toHaveValue("1.2345");
    // Focusing a field highlights the value where pdf.js renders it on its source page.
    const expectHighlight = async (text) => {
      const span = page.locator("#pdf-sheet .rv-text span").filter({ hasText: text }).first();
      await expect(span).toBeAttached();
      await expect(page.locator("#pdf-sheet .rv-mark")).toHaveCount(1);
      const [mark, printed] = await Promise.all(
        [page.locator("#pdf-sheet .rv-mark"), span].map((node) => node.boundingBox()),
      );
      expect(mark.y < printed.y + printed.height && mark.y + mark.height > printed.y).toBe(true);
      expect(mark.x + mark.width).toBeGreaterThan(printed.x);
      expect(mark.x).toBeLessThan(printed.x + printed.width);
    };
    await po.focus();
    await expect(page.locator("#pdf-status")).toContainText("Page 1");
    await expectHighlight("000123-A");
    await page.getByRole("button", { name: "Zoom in" }).click();
    await expectHighlight("000123-A");
    await page.locator("#zoom-fit").click();
    await price.focus();
    await expectHighlight("1.2345");
    await page.getByRole("button", { name: "One row at a time" }).click();
    await page.getByRole("button", { name: "Next row", exact: true }).click();
    await expect(page.getByLabel("Row 2 UNIT_PRICE")).toHaveValue("2.0000");
    await expect(price).toBeHidden();
    await page.getByRole("button", { name: "Show table" }).click();
    await expect(price).toBeVisible();
    const firstRowId = await page.locator("#review-data").evaluate((el) => JSON.parse(el.textContent).rows[0].id);
    const currency = page.getByLabel("Currency", { exact: true });
    const originalCurrency = await currency.inputValue();
    await expect(currency).toHaveValue("USD");
    await currency.selectOption("CAD");
    await expect(page.getByLabel("Row 1 CURRENCY", { exact: true })).toHaveValue("CAD");
    await expect(page.getByLabel("Row 2 CURRENCY", { exact: true })).toHaveValue("CAD");
    await page.getByRole("button", { name: "Save changes" }).click();
    await page.reload();
    await expect(currency).toHaveValue("CAD");
    if (process.env.LAB_BROWSER_SCREENSHOT) {
      await page.locator("#line-items").screenshot({ path: process.env.LAB_BROWSER_SCREENSHOT });
    }
    await currency.selectOption(originalCurrency);
    await page.getByRole("button", { name: "Save changes" }).click();
    await page.locator("#doc-type").selectOption("Invoice");
    await expect(page.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await page.getByRole("button", { name: "Rerun extraction" }).click();
    await expect(page.locator("#comparison")).toContainText("Invoice");
    await expect(page.locator("#doc-type")).toHaveValue("Purchase Order");
    await page.getByRole("button", { name: "Keep saved values" }).click();
    await page.getByRole("button", { name: "Rerun extraction" }).click();
    await page.getByRole("button", { name: "Accept proposal" }).click();
    await expect(page.getByLabel("Proposed row 1 corresponds to")).toBeFocused();
    await page.getByLabel("Proposed row 1 corresponds to").selectOption({ label: "Saved row 1" });
    await page.getByLabel("Proposed row 2 corresponds to").selectOption({ label: "Saved row 2" });
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "Accept proposal" }).click();
    await expect(page.getByText("Compare rerun")).toHaveCount(0);
    await page.getByRole("button", { name: "Split Row 1" }).click();
    await expect(page.locator("#review-rows tbody tr")).toHaveCount(3);
    const saveRows = async () => {
      await Promise.all([
        page.waitForEvent("domcontentloaded"),
        page.getByRole("button", { name: "Save changes" }).click(),
      ]);
    };
    await page.getByLabel("Row 2 DESCRIPTION").fill("Split item");
    await saveRows();
    await expect(page.getByLabel("Row 2 DESCRIPTION")).toHaveValue("Split item");
    await page.getByRole("button", { name: /Row 2: check quantity/ }).click();
    await expect(page.getByLabel("Row 2 ORDERED_QUANTITY")).toBeFocused();
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "Merge Row 2 into previous row" }).click();
    await expect(page.locator("#review-rows tbody tr")).toHaveCount(2);
    await page.getByRole("button", { name: "Add row" }).click();
    await page.getByLabel("Row 3 DESCRIPTION").fill("Added item");
    await page.getByRole("button", { name: "Move Row 3 up" }).click();
    await saveRows();
    await expect(page.getByLabel("Row 2 DESCRIPTION")).toHaveValue("Added item");
    await page.getByRole("button", { name: "Remove Row 2" }).click();
    await po.fill("000123-EDIT");
    await price.fill("1.234567890");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.locator("#review-error")).toContainText("invalid decimal");
    await expect(price).toHaveValue("1.234567890");
    await expect(po).toHaveValue("000123-EDIT");
    await price.fill("1.234500");
    await page.getByLabel("Row 1 DESCRIPTION").fill("Reviewed synthetic item");
    await saveRows();
    await expect(page.locator("#review-rows tbody tr")).toHaveCount(2);
    await expect(page.getByRole("alert")).toHaveText("Review updated.");
    await expect(po).toHaveValue("000123-EDIT");
    await expect(price).toHaveValue("1.234500");
    await page.getByLabel("Review note").fill("Checked against synthetic fixture");
    await page.getByRole("button", { name: "Approve review" }).click();
    await expect(page.locator(".rv-tag")).toHaveText("Indexed");

    await search("000123-EDIT");
    const pending = page.waitForEvent("download");
    await page.getByRole("link", { name: "Export all results" }).click();
    const stream = await (await pending).createReadStream();
    const chunks = [];
    for await (const chunk of stream) chunks.push(chunk);
    const exported = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    expect(exported).toHaveLength(1);
    expect(exported[0]).toMatchObject({
      state: "Indexed",
      provisional: false,
      links: ["000123-EDIT"],
      headers: { PO_NUMBER: ["000123-EDIT"] },
    });
    expect(exported[0].rows[0]).toMatchObject({
      id: firstRowId,
      page: 1,
      cells: { DESCRIPTION: "Reviewed synthetic item", UNIT_PRICE: "1.234500" },
    });

    await page.goto(`${correctionUrl}?issue=missing_required_po`);
    await expect(po).toBeFocused();
    await expect(po).toHaveValue("");
    const reviewNote = page.getByLabel("Review note");
    await reviewNote.fill("Resolved via synthetic supplemental reference");
    await page.getByRole("button", { name: "Approve review" }).click();
    await expect(page.locator("#review-error")).toContainText("Missing PO_NUMBER");
    await expect(reviewNote).toHaveValue("Resolved via synthetic supplemental reference");
    await po.fill("000345-A");
    const leave = page.waitForEvent("dialog");
    const navigate = page.getByRole("link", { name: "Library" }).click({ noWaitAfter: true });
    const prompt = await leave;
    expect(prompt.type()).toBe("beforeunload");
    await prompt.dismiss();
    await navigate;
    await expect(po).toHaveValue("000345-A");

    const competing = await signIn("reviewer");
    await competing.goto(correctionUrl);
    await competing.locator("#header-PO_NUMBER").fill("000345-DRAFT");
    await page.getByRole("button", { name: "Approve review" }).click();
    await expect(page.locator(".rv-tag")).toHaveText("Indexed");
    await competing.getByRole("button", { name: "Save changes" }).click();
    await expect(competing.locator("#review-error")).toContainText("Another edit was saved");
    await expect(competing.locator("#header-PO_NUMBER")).toHaveValue("000345-DRAFT");
    await competing.close();
    await page.reload();
    await expect(po).toHaveValue("000345-A");
    await page.locator("#review-history > summary").click();
    await page.locator("#review-history details summary").filter({ hasText: "approve" }).click();
    await expect(page.locator("#review-history details[open] p")).toHaveText(
      "Resolved via synthetic supplemental reference",
    );
    await expect(page.locator("#review-history .rv-changes")).toContainText("000345-A");

    await page.goto(orderUrl);
    await page.locator("#page-editor summary").click();
    await page.getByRole("button", { name: "Split before page 3", exact: true }).click();
    await reviewNote.fill("Synthetic boundary correction");
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "Apply groups" }).click();
    await expect(page.locator("#superseded")).toContainText("000123-EDIT");
    await expect(po).toHaveValue("000123-A");
    await page.reload();
    await expect(page.locator("#groups h3")).toHaveCount(9);
    const replacement = page.url();

    const viewer = await signIn("observer");
    await viewer.goto(correctionUrl);
    await viewer.reload();
    await expect(viewer.locator("#pdf-sheet canvas")).toBeVisible();
    await expect(viewer.locator("#header-PO_NUMBER")).not.toBeEditable();
    await expect(viewer.locator("[name=action]")).toHaveCount(0);
    expect(
      await viewer.evaluate(async () => {
        const body = new FormData(document.querySelector("#review-form"));
        body.set("action", "approve");
        return (await fetch(location.pathname, { method: "POST", body })).status;
      }),
    ).toBe(403);
    expect((await viewer.goto(replacement)).status()).toBe(404);
    expect((await viewer.goto(`${replacement}?pdf=group`)).status()).toBe(404);
    expect((await viewer.goto(originalUrl)).status()).toBe(404);
    expect(errors).toEqual([]);
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error.stack);
  process.exitCode = 1;
});
