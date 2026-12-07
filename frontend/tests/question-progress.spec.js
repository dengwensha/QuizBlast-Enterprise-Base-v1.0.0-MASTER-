import { test, expect } from "@playwright/test";

for (const who of ["HOST", "DISPLAY", "Ada"]) {
  for (const viewport of [{ width: 1366, height: 768 }, { width: 390, height: 844 }]) {
    test(`UI-LIVE-01C ${who} question progress ${viewport.width}`, async ({ browser }) => {
      const context = await browser.newContext({ viewport });
      const pin = "654321";
      const instanceId = "e".repeat(32);
      await context.addInitScript(({ who, pin, instanceId }) => {
        sessionStorage.setItem("quizblast_active_session", JSON.stringify({ who, pin, instanceId }));
        if (who === "HOST") {
          const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
          localStorage.setItem("quizblast_user", JSON.stringify({ email: "host@example.com", token: `test.${payload}.test` }));
        }
      }, { who, pin, instanceId });
      const page = await context.newPage();
      const errors = [];
      const commands = [];
      let socket;
      let replayOnOpen = false;
      const question = (index, extra = {}) => ({ type: "question", question: `Question ${index + 1}`, options: ["A", "B", "C", "D"], index, question_count: 3, time: 30, ...extra });
      page.on("pageerror", error => errors.push(error.message));
      await page.route("**/api/**", route => {
        if (route.request().method() !== "GET") commands.push({ type: "http-command" });
        return route.fulfill({ json: route.request().url().includes("room-instance") ? { instance_id: instanceId } : [] });
      });
      await page.routeWebSocket("**/ws/**", ws => {
        socket = ws;
        ws.onMessage(message => commands.push(JSON.parse(message)));
        ws.send(JSON.stringify({ type: "players", players: ["HOST", "DISPLAY", "Ada"] }));
        if (replayOnOpen) ws.send(JSON.stringify(question(2, { is_snapshot: true })));
      });
      const send = data => socket.send(JSON.stringify(data));
      try {
        await page.goto("http://localhost:5173");
        await expect(page.getByRole("heading", { name: `PIN: ${pin}` })).toBeVisible();
        const clockStart = new Date();
        await page.clock.install({ time: clockStart });
        await page.clock.pauseAt(new Date(clockStart.valueOf() + 1000));
        const badge = page.getByRole("note", { name: "Soru ilerlemesi" });
        const notice = page.getByRole("status", { name: "Yeni soru", exact: true });
        await expect(badge).toHaveCount(0);
        send(question(0));
        await expect(badge).toHaveText("Soru 1 / 3");
        if (who === "DISPLAY") {
          const choices = page.getByRole("region", { name: "Cevap seçenekleri" });
          await expect(choices).toBeVisible();
          await expect(choices.getByText("D", { exact: true })).toHaveCount(2);
          await expect(choices.getByRole("button")).toHaveCount(0);
        }
        await expect(notice).toContainText("1 / 3");
        await expect(notice).toHaveCSS("pointer-events", "none");
        if (who === "Ada") {
          const answer = page.getByRole("button", { name: "A", exact: true });
          await answer.click();
          await expect.poll(() => commands.length).toBe(1);
          expect(commands[0]).toMatchObject({ type: "answer", answer: 0, index: 0 });
          await expect(page.getByText("Cevabın kaydı doğrulanıyor…")).toBeVisible();
          await expect(page.getByText("✅ Cevabın alındı")).toHaveCount(0);
          await expect(answer).toBeDisabled();
          send({ type: "answer_status", index: 1, status: "accepted" });
          await expect(page.getByText("✅ Cevabın alındı")).toHaveCount(0);
          send({ type: "answer_status", index: 0, status: "retry" });
          await expect(page.getByText("Cevabın kaydedilemedi.", { exact: false })).toBeVisible();
          await expect(answer).toBeEnabled();
          await answer.click();
          await expect.poll(() => commands.length).toBe(2);
          send({ type: "answer_status", index: 0, status: "pending" });
          await expect(page.getByText("Cevabın kaydı doğrulanıyor…")).toBeVisible();
          await expect(page.getByText("✅ Cevabın alındı")).toHaveCount(0);
          send({ type: "answer_status", index: 0, status: "accepted" });
          await expect(page.getByText("✅ Cevabın alındı")).toBeVisible();
          await expect(answer).toBeDisabled();
        } else {
          await page.getByRole("button", { name: "Ekrana sığdır", exact: true }).click();
          await expect(notice).toBeVisible();
          expect((await notice.boundingBox()).width).toBeGreaterThanOrEqual(250);
          expect((await badge.boundingBox()).height).toBeGreaterThanOrEqual(40);
        }
        await page.clock.runFor(1500);
        // Duplicate delivery must not extend the original three-second notice.
        send(question(0, { time: 29 }));
        await expect(page.getByTestId("game-timer")).toHaveText("29");
        await page.clock.runFor(1499);
        await expect(notice).toHaveCount(1);
        await page.clock.runFor(1);
        await expect(notice).toHaveCount(0);
        await expect(badge).toHaveText("Soru 1 / 3");
        send({ type: "question_result", correct: 0, stats: [1, 0, 0, 0] });
        await expect(page.getByText("Doğru Cevap", { exact: true })).toBeVisible();
        await expect(badge).toHaveText("Soru 1 / 3");
        send({ type: "game_stage", phase: "leaderboard" });
        await expect(page.getByText(/Leaderboard|Sıralama/).first()).toBeVisible();
        await expect(badge).toHaveText("Soru 1 / 3");
        send(question(1));
        await expect(notice).toContainText("2 / 3");
        const previousNotice = await notice.elementHandle();
        await page.clock.runFor(500);
        send(question(2));
        await expect(badge).toHaveText("Soru 3 / 3");
        await expect(notice).toContainText("3 / 3");
        expect(await previousNotice.evaluate(element => element.isConnected)).toBe(false);
        await page.clock.runFor(2500);
        await expect(notice).toHaveCount(1);
        await page.clock.runFor(500);
        await expect(notice).toHaveCount(0);
        send(question(2, { is_snapshot: true, paused: true, time: 12 }));
        await expect(page.getByTestId("game-timer")).toHaveText("12");
        await expect(notice).toHaveCount(0);
        send(question(2, { is_snapshot: true, paused: false, time: 12 }));
        await page.clock.runFor(1000);
        await expect(notice).toHaveCount(0);
        // Automatic reconnect and F5 must show the current number quietly.
        replayOnOpen = true;
        await socket.close({ code: 1011, reason: "test reconnect" });
        await expect(page.getByText("Odaya yeniden bağlanılıyor...")).toBeVisible();
        await page.clock.runFor(1100);
        await expect(badge).toHaveText("Soru 3 / 3");
        await expect(notice).toHaveCount(0);
        await page.reload();
        await expect(badge).toHaveText("Soru 3 / 3");
        await page.clock.runFor(3500);
        await expect(notice).toHaveCount(0);
        send({ type: "game_over" });
        await expect(badge).toHaveCount(0);
        await page.emulateMedia({ reducedMotion: "reduce" });
        send(question(0));
        await expect(notice).toBeVisible();
        await expect(notice).toHaveCSS("animation-name", "none");
        await page.clock.runFor(3000);
        await expect(notice).toHaveCount(0);
        expect(commands.map(command => command.type)).toEqual(who === "Ada" ? ["answer", "answer"] : []);
        expect(errors).toEqual([]);
      } finally { await context.close(); }
    });
  }
}


test("R03-D01 server clock separates preparation and answer time", async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem("quizblast_active_session", JSON.stringify({ who: "Ada", pin: "654321", instanceId: "e".repeat(32) })));
  await page.route("**/api/**", route => route.fulfill({ json: { instance_id: "e".repeat(32) } }));
  let socket;
  await page.routeWebSocket("**/ws/**", ws => { socket = ws; ws.send(JSON.stringify({ type: "players", players: ["Ada"] })); });
  await page.goto("http://localhost:5173");
  await expect(page.getByRole("heading", { name: "PIN: 654321" })).toBeVisible();
  await page.clock.install();
  const now = 1000;
  socket.send(JSON.stringify({ type: "question", question: "Clock boundary", options: ["A","B","C","D"], index: 0, question_count: 1, time: 30, question_duration: 30, preparation_remaining: 3, server_time_epoch: now, deadline_epoch: now + 33 }));
  const preparation = page.getByRole("status", { name: "Soru hazırlanıyor" });
  const badge = page.getByRole("note", { name: "Soru ilerlemesi" });
  await expect(preparation).toBeVisible();
  await expect(preparation.getByRole("heading", { name: "Soru 1 / 1" })).toBeVisible();
  await expect(badge).toHaveText("Soru 1 / 1");
  await expect(page.getByTestId("preparation-timer")).toHaveText("3");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.getByTestId("preparation-timer")).toHaveCSS("animation-name", "none");
  await expect(page.getByTestId("game-timer")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "A", exact: true })).toHaveCount(0);
  await page.clock.runFor(2000);
  await expect(page.getByTestId("game-timer")).toHaveCount(0);
  await page.clock.runFor(1150);
  await expect(page.getByTestId("game-timer")).toHaveText("30");
  await expect(preparation).toHaveCount(0);
  await expect(badge).toHaveText("Soru 1 / 1");
  await expect(page.getByRole("status", { name: "Yeni soru", exact: true })).toHaveCount(0);
  await expect(page.getByText("Clock boundary")).toBeVisible();
  await expect(page.getByRole("button", { name: "A", exact: true })).toBeEnabled();
});


for (const who of ["HOST", "DISPLAY", "Ada"]) {
  test(`R03-D03 ${who} preparation pause, snapshot reload and consecutive question`, async ({ page }) => {
    const instanceId = "e".repeat(32);
    await page.addInitScript(({ who, instanceId }) => {
      sessionStorage.setItem("quizblast_active_session", JSON.stringify({ who, pin: "654321", instanceId }));
      if (who === "HOST") {
        const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
        localStorage.setItem("quizblast_user", JSON.stringify({ email: "host@example.com", token: `test.${payload}.test` }));
      }
    }, { who, instanceId });
    await page.route("**/api/**", route => route.fulfill({ json: route.request().url().includes("room-instance") ? { instance_id: instanceId } : [] }));
    let socket, replay = null;
    const message = (index, remaining, paused = false) => ({ type: "question", question: `Clock question ${index + 1}`, options: ["A","B","C","D"], index, question_count: 2, time: Math.min(30, remaining), question_duration: 30, preparation_remaining: Math.max(0, remaining - 30), server_time_epoch: 1000, deadline_epoch: paused ? null : 1000 + remaining, paused, is_snapshot: true });
    await page.routeWebSocket("**/ws/**", ws => {
      socket = ws;
      ws.send(JSON.stringify({ type: "players", players: ["HOST","DISPLAY","Ada"] }));
      if (replay) ws.send(JSON.stringify(replay));
    });
    await page.goto("http://localhost:5173");
    await expect(page.getByRole("heading", { name: "PIN: 654321" })).toBeVisible();
    await page.clock.install();
    const send = data => socket.send(JSON.stringify(data));
    const prep = page.getByTestId("preparation-timer");
    const timer = page.getByTestId("game-timer");
    const badge = page.getByRole("note", { name: "Soru ilerlemesi" });
    send(message(0, 33));
    await expect(prep).toHaveText("3");
    send({ type: "game_paused", remaining: 31.75 });
    await expect(prep).toHaveText("2");
    await expect(page.getByText("Hazırlık duraklatıldı")).toBeVisible();
    await page.clock.runFor(4000);
    await expect(prep).toHaveText("2");
    await expect(timer).toHaveCount(0);
    replay = message(0, 31.75, true);
    await page.reload();
    await expect(prep).toHaveText("2");
    await expect(badge).toHaveText("Soru 1 / 2");
    send(message(0, 31.75));
    await expect(page.getByText("Hazırlanın", { exact: true })).toBeVisible();
    await page.clock.runFor(1900);
    await expect(timer).toHaveText("30");
    await expect(prep).toHaveCount(0);
    replay = message(0, 24);
    await page.reload();
    await expect(timer).toHaveText("24");
    await expect(prep).toHaveCount(0);
    send({ type: "question_result", correct: 0, stats: [1,0,0,0] });
    send(message(1, 33));
    await expect(badge).toHaveText("Soru 2 / 2");
    await expect(prep).toHaveText("3");
    await expect(timer).toHaveCount(0);
    await page.clock.runFor(3150);
    await expect(timer).toHaveText("30");
    await expect(prep).toHaveCount(0);
    await expect(page.getByText("Clock question 2")).toBeVisible();
  });
}


for (const who of ["HOST", "DISPLAY", "Ada"]) {
  test(`R03-E03 ${who} final report authorization and refresh`, async ({ page }) => {
    const instanceId = "e".repeat(32);
    const reportId = "a".repeat(32);
    const olderId = "b".repeat(32);
    const pin = "654321";
    const ranking = Array.from({length:12}, (_,i)=>({name:"Player "+(i+1),score:1200-i*100}));
    const summary = {id:reportId,instance_id:instanceId,pin,quiz_id:7,quiz_title:"Latest quiz",completed_at:"2026-12-08T00:00:00Z",expires_at:"2026-12-23T00:00:00Z",participant_count:12};
    const requests = [];
    await page.addInitScript(({who, pin, instanceId})=>{
      sessionStorage.setItem("quizblast_active_session", JSON.stringify({who,pin,instanceId}));
      if(who==="HOST"){
        const payload=btoa(JSON.stringify({exp:Math.floor(Date.now()/1000)+3600}));
        localStorage.setItem("quizblast_user",JSON.stringify({email:"host@example.com",token:`test.${payload}.test`}));
      }
    },{who,pin,instanceId});
    await page.route("**/api/**", route=>{
      const url=new URL(route.request().url());
      if(url.pathname.includes("room-instance")) return route.fulfill({json:{instance_id:instanceId}});
      if(url.pathname.endsWith("/host/quiz-reports")){
        requests.push(url.searchParams.get("instance_id"));
        expect(route.request().headers().authorization).toMatch(/^Bearer /);
        return route.fulfill({json:{items:[summary,{...summary,id:olderId,quiz_title:"Older quiz",participant_count:1}],next_offset:null}});
      }
      if(url.pathname.endsWith("/host/quiz-reports/"+reportId)){
        requests.push(reportId);
        return route.fulfill({json:{...summary,ranking}});
      }
      if(url.pathname.endsWith("/host/quiz-reports/"+olderId)){
        requests.push(olderId);
        return route.fulfill({json:{...summary,id:olderId,quiz_title:"Older quiz",participant_count:1,ranking:[{name:"Earlier player",score:5}]}});
      }
      return route.fulfill({json:[]});
    });
    await page.routeWebSocket("**/ws/**",ws=>{
      ws.send(JSON.stringify({type:"players",players:["HOST","DISPLAY","Ada"]}));
      ws.send(JSON.stringify({type:"leaderboard",scores:ranking.map(row=>[row.name,row.score])}));
      ws.send(JSON.stringify({type:"game_over"}));
    });
    await page.goto("http://localhost:5173");
    await expect(page.getByRole("heading",{name:`PIN: ${pin}`})).toBeVisible();
    const open=page.getByRole("button",{name:"Sonuç Raporu",exact:true});
    if(who!=="HOST"){
      await expect(who==="DISPLAY" ? page.locator(".qb-final") : page.getByRole("region", {name:"Oyun sonucu", exact:true})).toBeVisible();
      await expect(open).toHaveCount(0);
      expect(requests).toEqual([]);
      return;
    }
    await expect(open).toBeVisible();
    await open.click();
    const detail=page.getByRole("region",{name:"Tam sonuç raporu"});
    await expect(detail.getByRole("heading",{name:"Latest quiz"})).toBeVisible();
    await expect(detail.locator("tbody tr")).toHaveCount(12);
    expect(requests.slice(0,2)).toEqual([instanceId,reportId]);
    await page.getByRole("button",{name:"Raporu Aç"}).nth(1).click();
    await expect(detail.getByRole("cell",{name:"Earlier player"})).toBeVisible();
    await page.getByRole("button",{name:"Geri Dön"}).click();
    await expect(open).toBeVisible();
    await page.reload();
    await expect(open).toBeVisible();
    await open.click();
    await expect(detail.locator("tbody tr")).toHaveCount(12);
    expect(requests.slice(-2)).toEqual([instanceId,reportId]);
  });
}
