import { spawn } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const ROOT = path.resolve(import.meta.dirname, "..");
const SAMPLE = path.join(ROOT, "sample_test_data.json");
const NO_MODEL = "http://127.0.0.1:9";
const START_SECONDS = 240;
const ADDED = "Walkthrough vitamin";
const NO_MODEL_NOTICE = "Until then the app writes each answer itself";
const VISIT = "Walkthrough checkup";
const QUESTION = "Is the new vitamin recorded?";
const ADDED_ROWS = { medications: 1, appointments: 1, reminders: 3 };
const PASSWORD = "walkthrough-only";
const LONG_WORD = "Pneumonoultramicroscopicsilicovolcanoconiosis";
const LONG_ADDRESS = `https://phr-app.local/${LONG_WORD}/${LONG_WORD}`;
const PHONE = { width: 390, height: 844 };
const PERSON_COLORS = 6;
const WINDOW = { width: 1280, height: 900 };
const WIDTHS = [320, 390, 833, 900, 1280];

const pictures = path.resolve(process.argv[2] ?? (await mkdtemp(path.join(tmpdir(), "phr-walkthrough-"))));
const folder = await mkdtemp(path.join(tmpdir(), "phr-records-"));
await mkdir(pictures, { recursive: true });

const say = (line) => process.stdout.write(`${line}\n`);
const check = (isTrue, problem) => {
  if (!isTrue) throw new Error(problem);
};

let app;
async function startApp(isDemo = false) {
  const child = spawn(path.join(ROOT, "start.command"), {
    env: { ...process.env, PHR_DB_PATH: path.join(folder, "phr.db"), PHR_OPEN_BROWSER: "0", PHR_OLLAMA_URL: NO_MODEL, PHR_DEMO: isDemo ? "1" : "" },
  });
  app = child;
  let output = "";
  return new Promise((resolve, reject) => {
    const failed = () => reject(new Error(`The app did not start:\n${output.slice(-2000)}`));
    const timer = setTimeout(failed, START_SECONDS * 1000);
    child.once("exit", failed);
    const read = (chunk) => {
      output += chunk;
      const address = /http:\/\/\S+\/api\/open\S+/.exec(output)?.[0];
      if (!address) return;
      clearTimeout(timer);
      child.off("exit", failed);
      resolve(address);
    };
    child.stdout.on("data", read);
    child.stderr.on("data", read);
  });
}

async function stopApp() {
  if (!app || app.exitCode !== null) return;
  const gone = new Promise((resolve) => app.once("exit", resolve));
  app.kill();
  await gone;
}

let browser;
let page;
let problems = [];
let origin;

async function openApp(address) {
  origin = new URL(address).origin;
  const context = await browser.newContext({ viewport: WINDOW, acceptDownloads: true, colorScheme: "dark" });
  page = await context.newPage();
  await page.addInitScript({ path: fileURLToPath(import.meta.resolve("./readable.js")) });
  page.setDefaultTimeout(10_000);
  page.on("pageerror", (error) => problems.push(`script error: ${error.message}`));
  page.on("console", (message) => message.type() === "error" && problems.push(`console: ${message.text()}`));
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.protocol.startsWith("http") && url.origin !== origin) problems.push(`asked another computer: ${url.origin}`);
  });
  page.on("response", (response) => response.status() >= 400 && problems.push(`${response.status()} from ${new URL(response.url()).pathname}`));
  await page.goto(address);
}

const shade = () => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme);
const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });
const dialog = (name) => page.getByRole("dialog", { name });
const picture = (name) => page.screenshot({ path: path.join(pictures, `${name}.png`), fullPage: true });

async function settled() {
  await page.locator("#content h1").first().waitFor();
  await page.waitForFunction(() => ![...document.querySelectorAll("#content p, main p")].some((item) => item.textContent === "Loading"));
}

async function visit(personId, id) {
  await page.evaluate((hash) => (globalThis.location.hash = hash), personId ? `#/${personId}/${id}` : `#/${id}`);
  await page.locator(`#content[data-page="${id}"]`).waitFor();
  if (personId) await page.locator(`.people a[href="#/${personId}/${id}"][aria-current="true"]`).waitFor();
  await settled();
}

async function fits(where) {
  const extra = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check(extra <= 1, `${where} is ${extra}px wider than the screen`);
}

async function canBeHeard(where) {
  const spoken = (await page.locator("body").ariaSnapshot()).split("\n").map((line) => line.trim());
  const nameless = spoken.filter((line) => /^- (button|link|textbox|searchbox|combobox|checkbox|radio|slider|spinbutton|img|dialog)( \[[^\]]*\])*(:.*)?$/.test(line));
  check(nameless.length === 0, `${where} has something without a name: ${nameless.slice(0, 5).join(", ")}`);
  const levels = spoken.flatMap((line) => /^- heading .*\[level=(\d)\]/.exec(line)?.[1] ?? []).map(Number);
  check(levels.filter((level) => level === 1).length === 1, `${where} has ${levels.filter((level) => level === 1).length} main headings`);
  check(levels.every((level, index) => index === 0 || level <= levels[index - 1] + 1), `${where} skips a level of headings: ${levels.join(" ")}`);
}

async function backup() {
  await visit(1, "files");
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Export JSON backup for everyone" }).click()]);
  const saved = path.join(folder, `backup-${Date.now()}.json`);
  await file.saveAs(saved);
  return saved;
}

async function restore(file) {
  const importer = page.getByRole("group", { name: "JSON backup" });
  await importer.getByLabel("Choose a file").setInputFiles(file);
  await importer.getByLabel("Replace everything already here").check();
  await button("Restore backup", importer).click();
  await button("Delete everything and import", dialog("Replace everything already here?")).click();
  await page.getByText("Backup restored.").waitFor();
  await button("Close this message").click();
}

const tablesOf = async (file) => JSON.parse(await readFile(file, "utf8")).tables;
const sample = await tablesOf(SAMPLE);
const [alex, maya] = sample.people;
const NAMED_BY = { medications: "name", allergies: "allergen", lab_results: "test_name", health_entries: "title", appointments: "provider" };
const recordsOf = (person) => Object.entries(NAMED_BY).flatMap(([table, field]) => sample[table].filter((row) => row.person_id === person.id && row[field]).map((row) => row[field]));
const everythingOf = (person) => JSON.stringify([person, ...Object.values(sample).flatMap((rows) => rows.filter((row) => row.person_id === person.id))]);
const onlyIn = (person, other) => recordsOf(person).filter((words) => !everythingOf(other).includes(words));
async function pageIds(personId) {
  await visit(personId, "all");
  return page.locator("nav.pages a, .index a").evaluateAll((links, id) => links.map((link) => link.getAttribute("href").slice(2)).filter((href) => href.startsWith(`${id}/`)).map((href) => href.split("/")[1]), personId);
}
const dayFromNow = (days) => new Date(Date.now() + days * 86_400_000).toLocaleDateString("sv");

let saved;
const steps = {
  "a new install starts by adding a profile": async () => {
    await page.getByRole("heading", { name: "Welcome" }).waitFor();
    await page.getByLabel("Name").fill("First Person");
    await button("Add profile").click();
    await page.getByRole("link", { name: "First Person" }).waitFor();
  },
  "a backup replaces everything": async () => {
    await visit(1, "files");
    await restore(SAMPLE);
    await page.getByRole("link", { name: maya.name }).waitFor();
    check((await page.getByRole("link", { name: "First Person" }).count()) === 0, "the earlier profile is still there");
  },
  "every page opens for everyone and shows only their records": async () => {
    for (const [person, other] of [[alex, maya], [maya, alex]]) {
      const ids = await pageIds(person.id);
      check(ids.length >= 19, `only ${ids.length} pages can be reached`);
      for (const id of ids) {
        await visit(person.id, id);
        check((await page.locator("#content .notice-problem").filter({ hasNotText: NO_MODEL_NOTICE }).count()) === 0, `${id} shows a problem for ${person.name}`);
        const text = await page.locator("#content").innerText();
        check(text.length > 40, `${id} is empty for ${person.name}`);
        const leaked = onlyIn(other, person).find((words) => text.includes(words));
        check(!leaked, `${id} for ${person.name} shows "${leaked}", which belongs to ${other.name}`);
        await fits(`${id} for ${person.name}`);
        await picture(`${person.name.split(" ")[0].toLowerCase()}-${id}`);
      }
    }
    await visit(null, "family");
    await picture("profiles");
  },
  "every page can be read, bright and dark, in every person's color": async () => {
    check((await shade()) === "light", "a computer set to dark made the app dark");
    for (const [colors, next] of [["bright", "Use dark colors"], ["dark", "Use bright colors"]]) {
      for (const id of await pageIds(alex.id)) {
        await visit(alex.id, id);
        const found = await page.evaluate((people) => globalThis.hardToRead(people), PERSON_COLORS);
        check(found.length === 0, `${id} in ${colors} colors is hard to read:\n${found.slice(0, 8).join("\n")}`);
      }
      await button(next).click();
      await page.reload();
      check((await shade()) === (colors === "bright" ? "dark" : "light"), `"${next}" was not remembered`);
    }
  },
  "a screen reader finds a name for every control and headings in order": async () => {
    for (const id of await pageIds(alex.id)) {
      await visit(alex.id, id);
      await canBeHeard(id);
    }
  },
  "each health insight is its own report, for one person": async () => {
    for (const [person, other] of [[alex, maya], [maya, alex]]) {
      await visit(person.id, "insights");
      const seen = new Set();
      const choices = await page.locator(".pick").allInnerTexts();
      check(choices.length === 8, `there are ${choices.length} choices`);
      for (const name of choices) {
        const [answer] = await Promise.all([page.waitForResponse((response) => response.url().endsWith("/insights")), name === choices[0] ? page.reload() : page.locator(".pick", { hasText: name }).click()]);
        const { groups } = await answer.json();
        await page.locator("section.insight h2", { hasText: name }).waitFor();
        await settled();
        const report = await page.locator("section.insight").innerText();
        check(groups.every(({ heading }) => report.includes(heading)), `${name} for ${person.name} is not all shown`);
        const leaked = onlyIn(other, person).find((words) => report.includes(words));
        check(!leaked, `${name} for ${person.name} shows "${leaked}", which belongs to ${other.name}`);
        const found = await page.evaluate((people) => globalThis.hardToRead(people), PERSON_COLORS);
        check(found.length === 0, `${name} is hard to read:\n${found.slice(0, 8).join("\n")}`);
        seen.add(report.slice(report.indexOf("\n")));
        await picture(`insight-${person.id}-${name.split(" ")[0].toLowerCase()}`);
        if (name !== choices[0]) await Promise.all([page.waitForResponse((response) => response.url().endsWith("/insights")), page.locator(".pick", { hasText: name }).click()]);
      }
      check(seen.size === choices.length, `two choices gave ${person.name} the same report`);
    }
  },
  "the body turns, shows a system, and says where the records are": async () => {
    for (const size of [WINDOW, PHONE]) {
      await page.setViewportSize(size);
      await visit(alex.id, "body-map");
      await page.locator('.stage-3d[aria-busy="false"] canvas').waitFor({ timeout: 30_000 });
      const stage = page.locator(".stage-3d canvas");
      const look = async () => {
        await page.waitForTimeout(1500);
        return (await stage.screenshot()).toString("base64");
      };
      const front = await look();
      await button("Turn right").click();
      check(front !== (await look()), "the body did not turn");
      await page.getByRole("button", { name: /^Heart and blood vessels/ }).click();
      await page.getByRole("heading", { level: 2, name: "Heart and blood vessels" }).waitFor();
      await button("Whole body").click();
      const row = page.locator(".part-list button").first();
      const [name, count] = [await row.locator("strong").innerText(), parseInt(await row.locator("small").innerText())];
      await row.click();
      await page.getByRole("heading", { level: 2, name, exact: true }).waitFor();
      await settled();
      await page.locator(".counts dd").first().waitFor();
      const counted = await page.locator(".counts dd").first().innerText();
      check(Number(counted) === count, `${name} has ${counted} records, but the list said ${count}`);
      const top = await button("All parts").evaluate((element) => element.getBoundingClientRect().top);
      check(top >= 0 && top < size.height, `the part opens ${Math.round(top)}px down, off the screen`);
      await picture(`body-${size.width}`);
      await button("All parts").press("Enter");
      await page.getByRole("heading", { name: "Where the records are" }).waitFor();
      check((await page.evaluate(() => document.activeElement.innerText)).startsWith(name), "going back lost your place in the list");
    }
    await page.setViewportSize(WINDOW);
  },
  "wide tables stay tables on a computer": async () => {
    for (const id of ["medications", "lab_results", "reminders", "health_entries", "appointments", "wearable_records"]) {
      await visit(alex.id, id);
      check((await page.locator(".cards").count()) === 0, `${id} no longer fits as a table`);
    }
  },
  "every page fits a phone": async () => {
    await page.setViewportSize(PHONE);
    for (const id of await pageIds(maya.id)) {
      await visit(alex.id, id);
      await fits(`${id} on a phone`);
      if (["dashboard", "results", "visits", "lab_results"].includes(id)) await picture(`phone-${id}`);
    }
    await page.setViewportSize(WINDOW);
  },
  "sorting on a phone keeps your place": async () => {
    const context = await browser.newContext({ viewport: PHONE, isMobile: true, hasTouch: true, storageState: await page.context().storageState() });
    const phone = await context.newPage();
    await phone.goto(`${origin}/#/${alex.id}/medications`);
    const menu = phone.getByLabel("Sort by");
    await menu.evaluate((element) => element.scrollIntoView());
    const place = () => phone.evaluate(() => globalThis.scrollY);
    const before = await place();
    check(before > 0, "the phone page is too short to scroll");
    await menu.selectOption("dose");
    await button("Reverse the order", phone).waitFor();
    const after = await place();
    check(Math.abs(after - before) < 5, `the page moved from ${before} to ${after}`);
    await context.close();
  },
  "a new medication is kept, for one person only": async () => {
    await visit(alex.id, "medications");
    await button("Add medication").click();
    const form = dialog("Add medication");
    await form.getByLabel("Medication name").fill(ADDED);
    await form.getByLabel("Dose").fill("5 mg");
    await button("Add medication", form).click();
    await page.locator("td").getByText(ADDED, { exact: true }).waitFor();
    await picture("added-medication");
    await visit(maya.id, "medications");
    check((await page.getByText(ADDED).count()) === 0, `${maya.name} was given it too`);
  },
  "a visit's folder keeps what is put in it": async () => {
    await visit(alex.id, "visits");
    await button("Add a visit").click();
    const form = dialog("Add appointment");
    await form.getByLabel("Title").fill(VISIT);
    await form.getByLabel("Appointment date").fill(dayFromNow(1));
    await button("Add appointment", form).click();
    await page.getByRole("heading", { level: 1, name: `${VISIT} tomorrow` }).waitFor();
    await page.locator("label", { hasText: "Medicines and allergies" }).click();
    await page.getByText(/^1 of \d in the folder/).waitFor();
    await page.getByLabel("Your own question").fill(QUESTION);
    await button("Add question").click();
    await page.getByText("Added to the folder.").waitFor();
    await page.reload();
    await page.getByText(/^2 of \d in the folder/).waitFor();
    const paper = page.getByRole("region", { name: "What will be printed" });
    await paper.getByText(QUESTION).waitFor();
    await paper.getByText(ADDED).waitFor();
    await picture("folder");
    await visit(maya.id, "visits");
    check((await page.getByText(VISIT).count()) + (await page.getByText(QUESTION).count()) === 0, `${maya.name} was given the visit too`);
  },
  "a concern becomes a question for the visit": async () => {
    await visit(alex.id, "dashboard");
    const concern = page.locator(".concern").first();
    await concern.locator("summary").click();
    const ask = await concern.locator(".concern-ask").innerText();
    await concern.getByRole("button", { name: "Put the question in the visit folder" }).click();
    await concern.getByRole("link", { name: "in the visit folder" }).click();
    await page.locator(".questions").getByText(ask).waitFor();
  },
  "the date slider answers the keyboard and the mouse": async () => {
    await visit(alex.id, "results");
    const slider = page.getByRole("slider", { name: "Date" });
    const now = await slider.getAttribute("aria-valuetext");
    await slider.press("ArrowLeft");
    const before = await slider.getAttribute("aria-valuetext");
    check(before !== now, "the left arrow changed nothing");
    const box = await slider.boundingBox();
    await page.mouse.click(box.x + 16, box.y + box.height / 2);
    check((await slider.getAttribute("aria-valuetext")) !== before, "a click on the slider changed nothing");
    await picture("slider");
  },
  "the timeline moves through the months": async () => {
    await visit(alex.id, "health_entries");
    const slider = page.getByRole("slider", { name: "Time" });
    const told = page.locator(".told h2");
    const last = await told.innerText();
    await slider.press("ArrowLeft");
    const before = await told.innerText();
    check(before !== last, "the left arrow told the same month again");
    const box = await page.locator(".timeline-chart svg").first().boundingBox();
    await page.mouse.click(box.x + box.width * 0.1, box.y + 40);
    check((await told.innerText()) !== before, "a touch on the picture changed nothing");
    await picture("timeline");
  },
  "the emergency card opens over any page": async () => {
    await button("Emergency card").click();
    const card = dialog(`Emergency card for ${alex.name}`);
    await card.getByText(recordsOf(alex).find((name) => sample.allergies.some((row) => row.allergen === name))).first().waitFor();
    await picture("emergency-card");
    await button("Close", card).click();
  },
  "without a model, a question is answered from the records": async () => {
    await visit(alex.id, "chat");
    await page.getByLabel("Your question").fill("What medications am I currently taking?");
    await button("Send question").click();
    await page.getByRole("log").getByText(ADDED).first().waitFor();
    await picture("answer");
  },
  "a backup holds everything and restores to the same records": async () => {
    saved = await backup();
    const before = await tablesOf(saved);
    for (const [table, rows] of Object.entries(sample)) {
      const expected = rows.length + (ADDED_ROWS[table] ?? 0);
      check(before[table].length === expected, `the backup has ${before[table].length} ${table}, not ${expected}`);
    }
    await restore(saved);
    const after = await tablesOf(await backup());
    check(JSON.stringify(after) === JSON.stringify(before), "records changed on the way out and back");
  },
  "a password hides a profile on every page": async () => {
    const ids = await pageIds(alex.id);
    await visit(null, "family");
    await button("Set password", page.getByRole("listitem", { name: maya.name })).click();
    const form = dialog(`Password for ${maya.name}`);
    await form.getByLabel("New password", { exact: true }).fill(PASSWORD);
    await form.getByLabel("New password again").fill(PASSWORD);
    await button("Save password and lock", form).click();
    await page.getByRole("listitem", { name: `Locked profile ${maya.id}` }).waitFor();
    const secrets = [maya.name, ...onlyIn(maya, alex)];
    for (const id of ids) {
      await visit(maya.id, id);
      const text = await page.locator("body").innerText();
      check(text.includes("This profile is locked"), `${id} is not locked`);
      for (const secret of secrets) check(!text.includes(secret), `${id} shows "${secret}" while locked`);
    }
    await picture("locked");
  },
  "a restart keeps the records and the lock": async () => {
    await page.context().close();
    await stopApp();
    await openApp(await startApp());
    await visit(alex.id, "medications");
    await page.locator("td").getByText(ADDED, { exact: true }).waitFor();
    await visit(maya.id, "medications");
    await page.getByRole("heading", { name: "This profile is locked" }).waitFor();
  },
  "only the right password opens it": async () => {
    check(problems.length === 0, problems.join("; "));
    await page.getByLabel("Password").fill("wrong");
    await button("Unlock profile").click();
    await page.getByRole("alert").waitFor();
    const refused = problems.splice(0);
    check(refused.some((problem) => /^4\d\d from .*\/unlock$/.test(problem)), "the server did not refuse a wrong password");
    await page.getByLabel("Password").fill(PASSWORD);
    await button("Unlock profile").click();
    await page.getByRole("heading", { name: "Medications" }).waitFor();
  },
  "long words stay on the screen": async () => {
    const today = dayFromNow(0);
    const hard = {
      medications: { name: LONG_WORD, dose: LONG_WORD, status: "Active", reason: LONG_WORD, notes: LONG_ADDRESS },
      allergies: { allergen: LONG_WORD, reaction: LONG_WORD, severity: LONG_WORD, notes: LONG_ADDRESS },
      conditions: { condition_name: LONG_WORD, notes: LONG_ADDRESS },
      lab_results: { test_name: LONG_WORD, result_value: LONG_WORD, unit: LONG_WORD, flag: "High", lab_date: today, notes: LONG_ADDRESS },
      health_entries: { title: LONG_WORD, entry_date: today, severity: 8, note: LONG_ADDRESS },
      appointments: { title: LONG_WORD, provider: LONG_WORD, location: LONG_WORD, appointment_date: dayFromNow(1), status: "Scheduled", notes: LONG_ADDRESS },
      reminders: { title: LONG_WORD, due_date: today, reminder_type: LONG_WORD, notes: LONG_ADDRESS },
    };
    for (const [table, record] of Object.entries(hard)) {
      const status = await page.evaluate(async ([where, body]) => (await fetch(where, { method: "POST", headers: { "Content-Type": "application/json" }, body })).status, [`/api/people/${alex.id}/records/${table}`, JSON.stringify(record)]);
      check(status === 201, `the long ${table} record was answered with ${status}`);
    }
    const ids = await pageIds(alex.id);
    for (const width of WIDTHS) {
      await page.setViewportSize({ ...WINDOW, width });
      for (const id of ids) {
        await visit(alex.id, id);
        await fits(`${id} with long words, ${width}px wide,`);
      }
      for (const id of ["results", "conditions"]) {
        await page.evaluate((hash) => (globalThis.location.hash = hash), `#/${alex.id}/${id}/${LONG_WORD}`);
        await page.locator("#content").getByRole("heading", { name: LONG_WORD }).first().waitFor();
        await settled();
        await fits(`one of ${id} with a long name, ${width}px wide,`);
      }
    }
    await page.setViewportSize(PHONE);
    await visit(alex.id, "emergency-snapshot");
    await picture("long-words");
  },
  "a pasted lab report saves only what stays ticked": async () => {
    await visit(alex.id, "files");
    const area = page.getByRole("region", { name: "Read a lab report" });
    await area.getByLabel("Or paste the text of the report").fill("Patient: RIVERA, ALEX\nCollected: 03/14/2026 08:12 AM\nFERRITIN 15 L 38-380 ng/mL\nFOLATE, SERUM 12.4 >5.4 ng/mL\nFerritin 15 22 ng/mL 38-380");
    await area.getByRole("button", { name: "Read the report" }).click();
    await area.getByText("2 results found").waitFor();
    await area.getByText("1 line with a number, not read").waitFor();
    await fits("a lab report that was read");
    await area.getByRole("checkbox", { name: /FOLATE/ }).uncheck();
    await picture("lab-report");
    await area.getByRole("button", { name: "Add 1 result" }).click();
    await area.getByText("lab results: 1").waitFor();
    await page.evaluate((hash) => (globalThis.location.hash = hash), `#/${alex.id}/results/FERRITIN`);
    await page.locator("#content").getByText("Low").first().waitFor();
    await visit(alex.id, "results");
    check(!(await page.locator("#content").innerText()).includes("FOLATE"), "a result that was not ticked was saved");
  },
  "a lab report PDF is read and a footnote never joins a number": async () => {
    const printer = await page.context().newPage();
    await printer.setContent(
      `<p>Patient: RIVERA, ALEX</p><p>Collected: 02/03/2026 08:12 AM</p><table cellpadding="5">
        <tr><td>TRANSFERRIN<sup>01</sup></td><td>241</td><td>mg/dL</td><td>200-360</td></tr>
        <tr><td>PREALBUMIN</td><td>18<sup>1</sup></td><td>mg/dL</td><td>20-40</td></tr></table>`,
    );
    const buffer = await printer.pdf();
    await printer.close();
    await visit(alex.id, "files");
    const area = page.getByRole("region", { name: "Read a lab report" });
    await area.getByLabel("PDF of the report").setInputFiles({ name: "labs.pdf", mimeType: "application/pdf", buffer });
    await area.getByText("1 result found").waitFor();
    await area.getByText("1 line with a number, not read").waitFor();
    await fits("a lab report PDF that was read");
    await picture("lab-report-pdf");
    await area.getByRole("button", { name: "Add 1 result" }).click();
    await area.getByText("lab results: 1").waitFor();
    await page.evaluate((hash) => (globalThis.location.hash = hash), `#/${alex.id}/results/TRANSFERRIN`);
    await page.locator("#content").getByText("241").filter({ visible: true }).first().waitFor();
    await visit(alex.id, "results");
    check(!(await page.locator("#content").innerText()).includes("PREALBUMIN"), "a number with a footnote mark was saved");
  },
  "a computer without 3D graphics shows a flat body": async () => {
    const plain = await chromium.launch({ channel: "chrome", args: ["--disable-3d-apis"] });
    try {
      const flat = await (await plain.newContext({ storageState: await page.context().storageState() })).newPage();
      const said = [];
      flat.on("console", (message) => message.type() === "error" && said.push(message.text()));
      await flat.goto(`${origin}/#/${alex.id}/body-map`);
      await flat.locator(".is-flat").getByRole("button").first().waitFor();
      check(said.length === 0, `the console says ${said[0]}`);
    } finally {
      await plain.close();
    }
  },
  "what a visitor changes in the demo is theirs until they reload": async () => {
    await stopApp();
    await openApp(await startApp(true));
    const labs = page.locator("#content");
    await visit(alex.id, "lab_results");
    await button("Add lab result").click();
    await dialog("Add lab result").getByLabel("Test name").fill("Ferritin");
    await dialog("Add lab result").getByLabel(/^Result/).first().fill("15");
    await dialog("Add lab result").locator("button.primary").click();
    await labs.getByText("Ferritin added.").waitFor();
    await labs.getByRole("cell", { name: "Ferritin" }).first().waitFor();
    const visitor = await page.context().newPage();
    for (const tab of [visitor, page]) {
      await tab.goto(`${origin}/#/${alex.id}/lab_results`);
      await tab.reload();
      await tab.locator("#content").getByRole("cell", { name: "LDL Cholesterol" }).first().waitFor();
      check((await tab.locator("#content").getByRole("cell", { name: "Ferritin" }).count()) === 0, "a change was still there for another visitor or after a reload");
    }
    await visitor.close();
  },
};

let failed = 0;
const passed = [];
try {
  browser = await chromium.launch({ channel: "chrome" });
  await openApp(await startApp());
  for (const [name, step] of Object.entries(steps)) {
    const began = Date.now();
    try {
      await step();
      check(problems.length === 0, [...new Set(problems)].join("; "));
      passed.push(name);
      say(`ok    ${name}  ${((Date.now() - began) / 1000).toFixed(1)}s`);
    } catch (error) {
      failed = 1;
      await picture("FAILED").catch(() => {});
      say(`FAIL  ${name}\n      ${[...new Set([...problems, error.message])].join("\n      ")}`);
      break;
    }
  }
} catch (error) {
  failed = 1;
  say(`FAIL  ${error.message}`);
} finally {
  await browser?.close();
  await stopApp();
  await rm(folder, { recursive: true, force: true });
}
await writeFile(path.join(pictures, "steps.json"), JSON.stringify({ passed, all: Object.keys(steps) }));
say(`Pictures: ${pictures}`);
process.exitCode = failed;
