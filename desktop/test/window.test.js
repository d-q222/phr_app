// Drives the real window over the real server, with an empty record file in a temporary folder.
// Set PHR_PACKAGED_APP to the program inside a built app to test that instead of this checkout.
import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { _electron } from "playwright-core";

const PACKAGED = process.env.PHR_PACKAGED_APP;

let folder;
let app;
let page;

before(async () => {
  folder = await mkdtemp(path.join(tmpdir(), "phr-desktop-"));
  app = await _electron.launch({
    executablePath: PACKAGED,
    args: [...(PACKAGED ? [] : [path.join(import.meta.dirname, "..")]), `--user-data-dir=${path.join(folder, "electron")}`, ...(process.env.CI ? ["--no-sandbox"] : [])],
    env: { ...process.env, PHR_DB_PATH: path.join(folder, "phr.db") },
  });
  page = await app.firstWindow();
});

after(async () => {
  await app?.close();
  await rm(folder, { recursive: true, force: true });
});

test("the window shows the app and may read records", async () => {
  await page.getByText("Family Health Record").first().waitFor();
  assert.equal(await page.evaluate(async () => (await fetch("/api/people")).status), 200);
  assert.equal(await page.getByRole("alert").count(), 0);
});

test("another program on this computer is refused", async () => {
  assert.equal((await fetch(`${new URL(page.url()).origin}/api/people`)).status, 403);
});

test("the page has no Node and cannot reach other addresses", async () => {
  assert.equal(await page.evaluate(() => typeof globalThis.process + typeof globalThis.require), "undefinedundefined");
  assert.equal(await page.evaluate(() => fetch("https://example.com").then(() => "sent", () => "blocked")), "blocked");
  assert.equal(await page.evaluate(() => window.open("https://example.com")), null);
});

test("closing the window stops the server", async () => {
  const { origin } = new URL(page.url());
  await app.close();
  app = undefined;
  for (let tries = 0; tries < 50; tries++) {
    const running = await fetch(origin).then(() => true, () => false);
    if (!running) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  assert.fail("the server is still running");
});
