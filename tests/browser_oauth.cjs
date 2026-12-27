// Submit a real form over loopback. Intercept the redirect at its source.
const { chromium } = require("playwright-core");
const fs = require("fs"),
  crypto = require("crypto");
async function run() {
  const { base, submit } = JSON.parse(fs.readFileSync(0, "utf8"));
  if (new URL(base).hostname !== "127.0.0.1") throw Error("loopback only");
  const browser = await chromium.launch({
    channel: "chrome",
    headless: true,
    args: ["--disable-background-networking", "--disable-component-update"],
  });
  try {
    const page = await browser.newPage({
      ignoreHTTPSErrors: true,
      viewport: { width: 400, height: 810 },
    });
    page.setDefaultTimeout(10000);
    const origin = new URL(base).origin;
    let external = 0,
      callback = null;
    await page.route("**/*", async (route) => {
      const u = new URL(route.request().url());
      if (u.origin !== origin) {
        external++;
        return await route.abort();
      }
      if (!u.pathname.endsWith("/consent")) return await route.continue();
      const form = await route.fetch({ maxRedirects: 0 });
      if (form.status() === 303) callback = new URL(form.headers().location);
      return await route.fulfill({ status: 200, body: "local receipt" });
    });
    const verifier = crypto.randomBytes(42).toString("base64url");
    const state = crypto.randomBytes(18).toString("base64url");
    const client_id = "https://chatgpt.com/oauth/client.json";
    const redirect_uri =
      "https://chatgpt.com/connector_platform_oauth_redirect";
    const params = new URLSearchParams({
      client_id,
      redirect_uri,
      scope: "chatkeeps.propose offline_access",
      response_type: "code",
      code_challenge_method: "S256",
      resource: base,
      code_challenge: crypto
        .createHash("sha256")
        .update(verifier)
        .digest("base64url"),
      state,
    });
    const r = await page.goto(base + "/auth/authorize?" + params);
    if (r.status() !== 200) throw Error("authorization request");
    await page.locator('input[name="key"]').fill(submit);
    if (!(await page.locator("form").evaluate((f) => f.checkValidity())))
      throw Error("form constraint");
    await page.getByRole("button", { name: /^Connect/ }).click();
    await page.getByText("local receipt").waitFor();
    if (
      external ||
      !callback ||
      callback.origin + callback.pathname !== redirect_uri ||
      callback.searchParams.get("state") !== state ||
      callback.searchParams.get("iss") !== base + "/auth"
    )
      throw Error("consent callback");
    const reply = await page.request.post(base + "/auth/token", {
      maxRedirects: 0,
      form: {
        client_id,
        redirect_uri,
        code: callback.searchParams.get("code"),
        grant_type: "authorization_code",
        resource: base,
        code_verifier: verifier,
      },
    });
    const data = await reply.json();
    if (!reply.ok() || !data.refresh_token || !data.access_token)
      throw Error("grant");
    const rpc = async (method, params, id) => {
      const response = await page.request.post(base, {
        maxRedirects: 0,
        data: { method, params, jsonrpc: "2.0", id },
        headers: {
          Authorization: "Bearer " + data.access_token,
          Accept: "application/json, text/event-stream",
          "MCP-Protocol-Version": "2025-11-25",
        },
      });
      const obj = await response.json();
      if (!response.ok() || !obj.result) throw Error("MCP " + method);
      return obj.result;
    };
    await rpc(
      "initialize",
      {
        protocolVersion: "2025-11-25",
        capabilities: {},
        clientInfo: { name: "qa", version: "1.0" },
      },
      1,
    );
    const tools = (await rpc("tools/list", {}, 2)).tools;
    if (tools.length !== 1 || tools[0].name !== "propose_memory")
      throw Error("scope");
    const result = (
      await rpc(
        "tools/call",
        {
          name: "propose_memory",
          arguments: { text: "偏好折线图用三种颜色。" },
        },
        3,
      )
    ).structuredContent;
    if (!result.queued || result.approved || result.published)
      throw Error("permission");
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e.name, "Chrome consent smoke test failed");
  process.exitCode = 2;
});
