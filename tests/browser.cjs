const { chromium } = require("playwright-core"),
  cp = require("child_process"),
  fs = require("fs"),
  path = require("path"),
  rl = require("readline");
// Optional browser smoke test. Always runs against isolated synthetic data.
const os = require("os");
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "ck-ui-"));
const shots = process.argv[2];
if (shots) fs.mkdirSync(shots, { recursive: true });
const env = { ...process.env, CHATKEEPS_HOME: path.join(temp, "example") };
delete env.CHATKEEPS_PASSWORD_FILE;
const children = new Set();
async function stopAll() {
  for (const child of children) {
    if (child.exitCode !== null || child.signalCode) continue;
    const done = new Promise((resolve) => child.once("exit", resolve));
    const timeout = setTimeout(() => child.kill("SIGINT"), 2100);
    await done;
    clearTimeout(timeout);
  }
  fs.rmSync(temp, { recursive: true, force: true });
}

async function start(args) {
  const child = cp.spawn("chatkeeps", [...args, "--no-open"], {
    env,
    stdio: ["ignore", "pipe", "pipe"],
  });
  children.add(child);
  const url = await new Promise((resolve, reject) => {
    const lines = rl.createInterface({ input: child.stdout });
    lines.on("line", (l) => {
      if (l.startsWith("http://127.0.0.1:")) resolve(l);
    });
    child.stderr.on("data", (b) => {
      console.log(
        b
          .toString()
          .replace(/#[^ ]+/g, "[omitted]")
          .slice(-200),
      );
    });
    child.on("exit", (c) => reject(Error("server exit " + c)));
  });
  return { url, child };
}
async function run() {
  const browser = await chromium.launch({
    headless: true,
    channel: "chrome",
    args: ["--disable-background-networking", "--disable-component-update"],
  });
  const demo = await start(["demo", "--lang", "en"]);
  try {
    const p = await browser.newPage({
      viewport: { width: 1410, height: 932 },
      locale: "en-US",
      timezoneId: "UTC",
      reducedMotion: "reduce",
      deviceScaleFactor: 1,
    });
    const errors = [],
      external = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (!r.url().startsWith("http://127.0.0.1:")) external.push("external");
    });
    p.setDefaultTimeout(3900);
    await p.goto(demo.url);
    const click = async (name) =>
      p.getByRole("button", { name, exact: true }).first().click();
    const has = async (text) =>
      p.getByText(text, { exact: true }).first().waitFor({ state: "visible" });
    const layout = async (key) => {
      const dims = await p.evaluate(() => [
        document.body.scrollWidth - innerWidth,
        document.querySelector("main")?.scrollWidth -
          document.querySelector("main")?.clientWidth,
      ]);
      if (dims.some((v) => v > 1)) throw Error(key + " overflow " + dims);
    };
    const shot = async (name) =>
      shots &&
      p.screenshot({
        path: path.join(shots, name + ".png"),
        animations: "disabled",
      });
    await has("Review memory");
    await layout("desktop");
    await shot("review");
    console.log(
      "PASS English desktop loads",
      await p.locator(".entry").count(),
      "synthetic memories",
    );
    await click("中文");
    await has("审核记忆");
    await p.locator(".entry").filter({ hasText: "坐标轴名称" }).click();
    await has("我喜欢给图表标上坐标轴名称，并采用色觉友好的配色。");
    await shot("review-zh");
    await click("English");
    await has("Review memory");
    if (p.url().includes("#")) throw Error("token in history");
    await p
      .getByRole("button", { name: /View conversation/ })
      .first()
      .click();
    await p.locator("dialog[open] .bubble").first().waitFor();
    await click("Close");
    await p.getByLabel("Who can read this?").selectOption("studio");
    await p.getByLabel("Memory summary").fill("Review visibility test.");
    await click("Approve & share");
    await p.getByRole("button", { name: /^Saved 3/ }).click();
    await has("Memory details");
    await p
      .getByText("Review visibility test.", { exact: true })
      .first()
      .click();
    await click("Withdraw");
    await p.getByRole("button", { name: /^Withdrawn 1/ }).click();
    await has("Return to inbox");
    await click("Return to inbox");
    await has("Review memory");
    await click("Add memory");
    await p
      .getByRole("dialog")
      .getByRole("textbox")
      .first()
      .fill("I prefer a monthly digest.");
    await click("Add to inbox");
    await has("I prefer a monthly digest.");
    await click("Dismiss");
    await p.getByRole("button", { name: /^Dismissed 1/ }).waitFor();
    await p
      .getByRole("button", { name: /^Conversations/ })
      .first()
      .click();
    await has("Field notes for the coastal atlas");
    await p.getByRole("searchbox").fill("GeoJSON");
    await p
      .getByText("Field notes for the coastal atlas", { exact: true })
      .waitFor({ state: "detached" });
    await p.locator(".entry").first().click();
    await p.locator("dialog .bubble.user").waitFor();
    await click("Close");
    await click("Assistants");
    await has("Connect an MCP client");
    await click("Backups");
    await has("Registered sources");
    await click("Verify archive");
    await p
      .locator("#toast")
      .filter({ hasText: /verified/ })
      .waitFor();
    await p
      .getByRole("button", { name: /^Memories/ })
      .first()
      .click();
    await has("Review memory");
    for (const w of [1120, 960, 800, 412, 360]) {
      await p.setViewportSize({ width: w, height: 823 });
      await layout(w);
    }
    await p.locator(".entry").first().click();
    await has("Review memory");
    await layout("review-phone");
    await click("Back to list");
    await click("Import");
    await has("Start a private archive");
    await click("Close");
    await click("Lock");
    await has("Archive locked");

    const keyFile = path.join(temp, "example.ckkey");
    cp.execFileSync("chatkeeps", ["init", "--generate-key", keyFile], {
      env,
      stdio: "pipe",
    });
    env.CHATKEEPS_PASSWORD_FILE = keyFile;
    const owner = await start(["open", "--lang", "en"]);
    await p.setViewportSize({ width: 1280, height: 890 });
    await p.goto(owner.url);
    await has("Inbox is clear");
    await click("Import");
    const marker =
      "Literal <b>message</b> with <script>window.bad=true</script>";
    const example = {
      id: "guide",
      title: "A birdwatching guide",
      messages: [
        { role: "user", text: "I prefer numbered trail maps." },
        { role: "assistant", text: marker },
      ],
    };
    await p.locator("input[type=file]").setInputFiles({
      name: "sample.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(example)),
    });
    await click("Import locally");
    await has("Review memory");
    if ((await p.getByLabel("Who can read this?").inputValue()) !== "private")
      throw Error("default recipient");
    await click("Save privately");
    await p.getByRole("button", { name: /^Saved 1/ }).click();
    await has("Memory details");
    await p
      .getByRole("button", { name: /View conversation/ })
      .first()
      .click();
    await has(marker);
    if (await p.locator("dialog script, dialog b").count())
      throw Error("markup inserted from transcript");
    await click("Close");
    await click("Assistants");
    await click("Connect ChatGPT");
    await p.getByLabel("Your HTTPS MCP address").fill("http://example.org/mcp");
    await click("Create setup files");
    await p.locator("dialog .error").filter({ hasText: "HTTPS" }).waitFor();
    await p
      .getByLabel("Your HTTPS MCP address")
      .fill("https://example.org/chatkeeps/mcp");
    await click("Create setup files");
    await has("Remote inbox settings");
    const folder = fs
      .readdirSync(temp)
      .find((name) => name.startsWith("ChatKeeps-Setup-"));
    if (!folder || !fs.existsSync(path.join(temp, folder, "ChatKeeps.zip")))
      throw Error("plugin bundle");
    const submitKey = fs
      .readFileSync(path.join(temp, folder, "submit.ckkey"), "utf8")
      .trim();
    if ((await p.locator("body").innerText()).includes(submitKey))
      throw Error("secret in HTML");
    await layout("desktop setup");
    await click("Pause collection");
    await has("Collection is paused on this device.");
    await click("Connection settings");
    await click("Resume collection");
    await p
      .getByRole("button", { name: "Collect proposals", exact: true })
      .waitFor();
    await p
      .getByRole("button", { name: /^Memories/ })
      .first()
      .click();
    await p
      .getByRole("button", { name: "Collect proposals", exact: true })
      .waitFor();
    for (const w of [1220, 980, 786, 412, 360]) {
      await p.setViewportSize({ width: w, height: 824 });
      await layout("connected " + w);
    }
    console.log(
      "PASS private OAuth pairing, offline settings, pause and resume",
    );
    await click("Lock");
    await has("Archive locked");
    const counts = JSON.parse(
      cp.execFileSync("chatkeeps", ["status"], { env }),
    );
    if (counts.approved !== 1 || counts.clients.length)
      throw Error("private save");
    console.log(
      "PASS real file import, literal text rendering and private approval",
    );
    if (errors.length || external.length)
      throw Error(
        "page or network failure " + JSON.stringify(errors).slice(0, 80),
      );
    console.log(
      "PASS bilingual, mobile, context, review, sharing, retraction, private search, demo isolation, integrity verification, lock and zero external requests",
    );
  } finally {
    await browser.close();
  }
}
run()
  .finally(stopAll)
  .catch((e) => {
    console.error(
      e.message
        .replace(/http:\/\/127\.0\.0\.1:\d+\/#[a-zA-Z0-9_-]+/g, "localhost")
        .slice(0, 600),
    );
    process.exitCode = 1;
  });
