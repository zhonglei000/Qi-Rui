const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function checkWorkspace(browser) {
  const origin = process.env.QI_TEST_ORIGIN;
  const [name, value] = process.env.QI_TEST_COOKIE.split("=");
  const context = await browser.newContext({ viewport: { width: 1440, height: 960 } });
  await context.addCookies([{ name, value, url: origin }]);
  const page = await context.newPage();
  page.setDefaultTimeout(9000);
  const errors = [];
  page.on("pageerror", error => { errors.push(error.message); console.error(error.message); });

  try {
    await page.goto(origin + "/#/home");
    await page.locator("#home .home-head").waitFor();
    assert.equal(await page.locator("#ui-sidebar").evaluate(el => getComputedStyle(el).backgroundColor),
      "rgb(17, 38, 53)");
    assert.equal(await page.locator(".home-question-submit").evaluate(el => getComputedStyle(el).backgroundColor),
      "rgb(8, 118, 107)");

    await page.locator("#home-check").getByRole("button", { name: /待复核手册/ }).click();
    await page.getByRole("button", { name: /查看手册 重启 nginx/ }).waitFor();
    assert.match(page.url(), /kind=pending_review/);
    await page.locator("#audit-view").getByText("适用环境变化", { exact: true }).waitFor();
    await page.getByRole("button", { name: /查看手册 重启 nginx/ }).click();
    await page.getByRole("button", { name: "去复核", exact: true }).click();
    const version = "Kubernetes 1.33 / containerd 2.0 / Ubuntu 24.04 / build 2026-12";
    assert.equal(await page.locator("#verify-env").inputValue(), "生产 / 华东集群");
    assert.equal(await page.locator("#verify-version").inputValue(), version);
    await page.locator("#verify-env").fill("lab");
    await page.locator("#verify-evidence").fill("实验验证");
    await page.locator("#verify-submit").click();
    await page.locator("#verify-scrim").waitFor({ state: "hidden" });
    await page.getByText("已登记，仍待复核", { exact: true }).waitFor();
    await page.getByRole("button", { name: "去复核", exact: true }).click();
    assert.equal(await page.locator("#verify-env").inputValue(), "生产 / 华东集群");
    await page.locator("#verify-evidence").fill("生产验证");
    await page.locator("#verify-submit").click();
    await page.locator("#verify-scrim").waitFor({ state: "hidden" });
    await page.getByText("复核已通过", { exact: true }).waitFor();
    await page.getByRole("button", { name: "复核运行手册", exact: true }).click();
    await page.locator(".review-history summary").click();
    await page.locator(".review-history").getByText(/生产验证/).waitFor();
    await page.locator(".review-history").getByText(/实验验证/).waitFor();
    await page.getByRole("button", { name: "关闭", exact: true }).last().click();
    await page.goBack();
    const pendingPager = page.getByRole("group", { name: "待复核手册分页" });
    await pendingPager.getByText("第 1/2 页").waitFor();
    assert.equal(await page.getByRole("button", { name: /查看手册 重启 nginx/ }).count(), 0);
    await pendingPager.getByRole("button", { name: "下一页" }).click();
    await pendingPager.getByText("第 2/2 页").waitFor();
    await page.getByRole("button", { name: "查看手册 待复核 200" }).waitFor();
    await page.reload();
    await pendingPager.getByText("第 2/2 页").waitFor();

    const pager = page.locator("#pager");
    const rows = page.locator("#list .item");
    await page.route("**/api/folders", route =>
      route.fulfill({ status: 503, json: { error: "模拟文件夹树失败" } }));
    await page.goto(origin + "/#/list?folder=Target");
    await pager.getByText("共 1 篇 · 第 1/1 页").waitFor();
    await rows.filter({ hasText: "分页笔记 00" }).waitFor();
    await page.unroute("**/api/folders");
    const filters = ["pinned=1", "status=draft", "component=Kubernetes"];
    for (const filter of filters) {
      await page.goto(origin + "/#/list?" + filter);
      await pager.getByText("共 51 篇 · 第 1/2 页").waitFor();
      assert.equal(await rows.count(), 50);
      await pager.getByRole("button", { name: "下一页" }).click();
      await pager.getByText("共 51 篇 · 第 2/2 页").waitFor();
      assert.ok(page.url().includes(filter));
      assert.match(page.url(), /page=2/);
      await page.reload();
      await pager.getByText("共 51 篇 · 第 2/2 页").waitFor();
      assert.equal(await rows.count(), 1);
    }
    const lastId = await rows.first().getAttribute("data-id");
    const status = await page.evaluate(async id =>
      (await fetch("/api/entry/" + encodeURIComponent(id), { method: "DELETE" })).status, lastId);
    assert.equal(status, 200);
    await page.reload();
    await pager.getByText("共 50 篇 · 第 1/1 页").waitFor();
    assert.ok(page.url().includes("component=Kubernetes"));
    assert.doesNotMatch(page.url(), /page=2/);

    let fail = true;
    await page.route("**/api/entries?page=*", route => fail
      ? route.fulfill({ status: 503, json: { error: "模拟列表请求失败" } })
      : route.continue());
    await page.goto(origin + "/#/list?type=runbook");
    await page.locator("#list").getByText("列表加载失败：模拟列表请求失败").waitFor();
    assert.ok(await pager.isHidden());
    fail = false;
    await page.locator("#list").getByRole("button", { name: "重试" }).click();
    await rows.filter({ hasText: "重启 nginx" }).waitFor();
    await page.unroute("**/api/entries?page=*");
    let releaseOld;
    let markOldStarted;
    const oldStarted = new Promise(resolve => { markOldStarted = resolve; });
    await page.route("**/api/entries?page=*&type=incident", async route => {
      await new Promise(release => { releaseOld = release; markOldStarted(); });
      await route.continue();
    });
    await page.evaluate(() => { location.hash = "#/list?type=incident"; });
    await oldStarted;
    await page.evaluate(() => { location.hash = "#/list?type=runbook"; });
    await rows.filter({ hasText: "重启 nginx" }).waitFor();
    const oldResponse = page.waitForResponse(response => response.url().includes("type=incident"));
    releaseOld();
    await (await oldResponse).finished();
    // Let the old response complete its body and render handlers before checking.
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await rows.filter({ hasText: "重启 nginx" }).count(), 1);

    const noteId = process.env.QI_TEST_ENTRY;
    await page.evaluate(async noteId => {
      const ids = [noteId, "pager-49", "pager-50"];
      const response = await fetch("/api/ai/citation-versions", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({ids})
      });
      if (!response.ok) { throw new Error("Cannot look up citations"); }
      const {items} = await response.json();
      const cites = items.map((item, index) => ({id: item.id, version: item.version, title: ["原始手册", "更新笔记", "删除笔记"][index]}));
      if (items.some(item => item.state !== "present")) { throw new Error("Missing fixtures"); }
      const source = await (await fetch("/api/entry/pager-49")).json();
      const updated = await fetch("/api/entry/pager-49", {
        method: "PUT", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({revision: source.revision, body: "更新后的证据", meta: {status: ""}})
      });
      const removed = await fetch("/api/entry/pager-50", {method: "DELETE"});
      if (!updated.ok || !removed.ok) { throw new Error("Cannot set up changed citations"); }
      localStorage.setItem("kb.ai.session_id", "9999999999999999");
      localStorage.setItem("kb.ai.sessions", JSON.stringify({v: 1, active: "fixture", list: [{
        id: "fixture", title: "旧会话", mode: "qa", at: Date.now(),
        thread: [{q: "历史问题", d: {answer: "排障结论", cites,
          passages: cites.map(cite => ({...cite, text: "原文快照"}))}}]
      }]}));
    }, noteId);
    await page.locator("#btn-ask").click();
    await page.locator("#ai-expand").click();
    const cite = (label, status) => page.locator('#wb-thread .w1-cite[data-cite-status="' + status + '"]').filter({hasText: label});
    const source = (label, status) =>
      page.locator('#wb-ctx [data-cite-status="' + status + '"]').filter({hasText: label});
    for (const [label, status] of [["原始手册", "current"], ["更新笔记", "changed"], ["删除笔记", "missing"]]) {
      await cite(label, status).waitFor();
      await source(label, status).waitFor();
    }
    await source("删除笔记", "missing").click();
    await page.getByText("来源已删除", {exact: true}).waitFor();
    assert.ok(await page.locator("#wb").isVisible());
    await source("更新笔记", "changed").click();
    await page.locator("#wb").waitFor({state: "hidden"});
    await page.getByText("已打开当前笔记", {exact: true}).waitFor();

    const requests = [];
    const sidA = "1111111111111111";
    const sidB = "2222222222222222";
    await page.route("**/api/ai/ask", async route => {
      const body = route.request().postDataJSON();
      requests.push(body);
      const sid = body.session_id || (body.q === "追问旧工单" ? sidA : sidB);
      await route.fulfill({status: 200, json: {
        answer: "模拟回答 " + requests.length, cites: [], session_id: sid
      }});
    });
    const openWorkbench = async () => {
      if (!(await page.locator("#ai-expand").isVisible())) { await page.locator("#btn-ask").click(); }
      await page.locator("#ai-expand").click();
    };
    const submit = async (q, count) => {
      await page.locator("#wb-input").fill(q);
      await page.locator("#wb-send").click();
      await page.locator("#wb-thread").getByText("模拟回答 " + count, {exact:true}).waitFor();
    };
    await openWorkbench();
    await submit("追问旧工单", 1);
    assert.equal(requests[0].session_id, undefined);
    assert.equal(requests[0].history[0].q, "历史问题");
    await page.locator("#wb-new").click();
    await submit("新工单", 2);
    assert.equal(requests[1].session_id, undefined);
    assert.deepEqual(requests[1].history, []);
    await page.reload();
    await openWorkbench();
    await submit("继续新工单", 3);
    assert.equal(requests[2].session_id, sidB);
    assert.deepEqual(requests[2].history.map(turn => turn.q), ["新工单"]);
    await page.locator("#wb-hist-list").getByRole("button", {name: /旧会话/}).click();
    await submit("回到旧工单", 4);
    assert.equal(requests[3].session_id, sidA);
    assert.deepEqual(requests[3].history.map(turn => turn.q), ["历史问题", "追问旧工单"]);
    await page.locator("#wb-back").click();

    await page.evaluate(() => { location.hash = "#/list?type=guide"; });
    await page.locator("#list").getByText(/列表加载失败：请求超时/).waitFor({ timeout: 24000 });
    assert.deepEqual(errors, []);
  } finally {
    await context.close();
  }
}

async function main() {
  const browser = await chromium.launch({
    executablePath: process.env.QI_CHROMIUM_PATH,
    args: JSON.parse(process.env.QI_CHROMIUM_ARGS || "[]"),
  });
  try {
    await checkWorkspace(browser);
    console.log("Workspace browser regressions passed");
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
