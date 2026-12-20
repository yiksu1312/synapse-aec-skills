// Exercise actual offline pages from the installed wheel. No requests to a server.
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

async function checkPreference(browser) {
  const context = await browser.newContext({ locale: "zh-CN", offline: true });
  const errors = [];
  context.on("page", page => page.on("pageerror", error => errors.push(error.message)));
  const key = "synapse-aec.viewer.language";
  const files = [
    ["roundtrip/initial/review.html", "图纸复核", "#rule", /详图目录/],
    ["build/focus/locations.html", "立面索引复核 · 优先队列", "#status", /显示/],
    ["build/frames/views.html", "核对跨页引用范围", "#count", /已选/],
  ];
  const url = file => pathToFileURL(path.resolve(file)).href;
  const read = page => page.evaluate(k => localStorage.getItem(k), key);
  for (const [file, title, selector, text] of files) {
    const page = await context.newPage();
    await page.goto(url(file));
    const toggle = page.locator("#language");
    if (file === files[0][0]) {
      assert.equal(await read(page), null);
      assert.equal(await page.locator("html").getAttribute("lang"), "en");
      await toggle.click();
    }
    // A freshly opened file uses the previous viewer's explicit selection.
    for (const reload of [false, true]) {
      if (reload) await page.reload();
      assert.equal(await read(page), "zh-CN");
      assert.equal(await page.locator("html").getAttribute("lang"), "zh-CN");
      assert.equal(await toggle.innerText(), "English");
      assert.equal(await page.locator("h1").innerText(), title);
      assert.match(await page.locator(selector).innerText(), text);
    }
    await toggle.click();
    await page.reload();
    assert.equal(await read(page), "en");
    assert.equal(await toggle.innerText(), "中文");
    assert.doesNotMatch((await page.locator("body").innerText()).replace("中文", ""), /[一-鿿]/);
    await toggle.click();
    await page.close();
  }

  const page = await context.newPage();
  await page.goto(url(files[0][0]));
  assert.equal(await page.locator("h1").innerText(), "图纸复核");
  await page.evaluate(k => localStorage.setItem(k, "invalid"), key);
  await page.reload();
  assert.equal(await page.locator("h1").innerText(), "Drawing review");
  await page.addInitScript(() => {
    Object.defineProperty(window, "localStorage", {
      get() { throw new DOMException("Storage blocked", "SecurityError"); }
    });
  });
  for (const [file, title] of files) {
    await page.goto(url(file));
    assert.equal(await page.locator("html").getAttribute("lang"), "en");
    await page.locator("#language").click();
    assert.equal(await page.locator("h1").innerText(), title);
  }
  assert.deepEqual(errors, []);
  await context.close();
  console.log("Language preference passed first open, reload, cross-file, reopen and storage fallback checks");
}

async function check(browser) {
  const page = await browser.newPage({
    locale: "zh-CN", offline: true, viewport: { width: 1280, height: 844 }
  });
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const field = selector => page.locator(selector).first();
  async function open(file) {
    await page.goto(pathToFileURL(path.resolve(file)).href);
    assert.deepEqual(errors, []);
    assert.equal(await field("html").getAttribute("lang"), "en");
    assert.equal(await field("#language").innerText(), "中文");
    assert.doesNotMatch((await field("body").innerText()).replace("中文", ""), /[一-鿿]/);
  }
  async function switchTo(lang) {
    await field("#language").click();
    assert.equal(await field("html").getAttribute("lang"), lang);
    assert.equal(await field("#language").innerText(), lang === "en" ? "中文" : "English");
    assert.deepEqual(errors, []);
  }
  async function download() {
    const [file] = await Promise.all([page.waitForEvent("download"), field("#save").click()]);
    return JSON.parse(await fs.readFile(await file.path(), "utf8"));
  }
  async function compareExport() {
    const chinese = await download();
    await switchTo("en");
    const english = await download();
    assert.deepEqual(english, chinese);
    return english;
  }
  async function checkNarrow() {
    await page.setViewportSize({width: 390, height: 844});
    for (const lang of ["zh-CN", "en"]) {
      await switchTo(lang);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        "Horizontal overflow in " + page.url());
    }
    await page.setViewportSize({width: 1280, height: 844});
  }

  await open("roundtrip/initial/review.html");
  assert.equal(await field("h1").innerText(), "Drawing review");
  await field("#filter").selectOption("UNKNOWN");
  await field("#locate").click();
  await field("[data-act=correct]").click();
  await field("#entry").fill("3/L-501");
  await field("#commit").click();
  assert.match(await field("#msg").innerText(), /Explain/);
  const scale = await field("#scale").innerText();
  const note = "图面 · 3/L-501";
  await field("#note").fill(note);
  await switchTo("zh-CN");
  assert.equal(await field("h1").innerText(), "图纸复核");
  assert.match(await field("#msg").innerText(), /依据/);
  assert.equal(await field("#find").getAttribute("aria-label"), "搜索引用");
  assert.equal(await field("#entry").inputValue(), "3/L-501");
  assert.equal(await field("#note").inputValue(), note);
  assert.equal(await field("#filter").inputValue(), "UNKNOWN");
  assert.equal(await field("#scale").innerText(), scale);
  await field("#commit").click();
  await field("#dest button").click();
  const review = await compareExport();
  assert.equal(review.items[0].note, note);
  assert.equal(review.items[0].value, "3/L-501");
  assert.equal(await field("#pages").inputValue(), "2");
  assert.match(await field("#heading").innerText(), /Source/);
  await checkNarrow();

  await open("build/focus/locations.html");
  await field("#all").click();
  await field("#field-sheet").fill("L-502");
  await field("#field-up").fill("E1");
  await switchTo("zh-CN");
  assert.match(await field("h1").innerText(), /优先队列/);
  assert.equal(await field("#field-sheet").inputValue(), "L-502");
  assert.equal(await field("#all").getAttribute("aria-pressed"), "true");
  await field('[data-v="confirm"]').click();
  const locations = await compareExport();
  assert.ok(Object.values(locations.marks).includes("confirm"));
  assert.ok(Object.values(locations.edits).some(e => e.up === "E1" && e.sheet === "L-502"));
  await checkNarrow();

  await open("build/frames/views.html");
  await field(".key input").check();
  await switchTo("zh-CN");
  assert.equal(await field(".key input").isChecked(), true);
  assert.match(await field(".plot button").getAttribute("aria-label"), /详图/);
  assert.equal((await compareExport()).views.length, 1);
  assert.equal(await field(".plot button").getAttribute("aria-pressed"), "true");
  await checkNarrow();
  assert.deepEqual(errors, []);
  console.log("Three offline viewers passed English, Chinese, draft, export and mobile checks");
}

(async () => {
  const browser = await chromium.launch({channel: "chrome"});
  try {
    await checkPreference(browser);
    await check(browser);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
