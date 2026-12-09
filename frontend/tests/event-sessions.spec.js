import { test, expect } from '@playwright/test';

for (const role of ['Host', 'Display']) for (const width of [1366, 390]) {
  test(`EVENT-02 select quiz, one lobby, refresh, QR and ${role} ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.addInitScript(() => {
      const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
      localStorage.setItem('quizblast_user', JSON.stringify({ email: 'owner@test', token: `test.${payload}.test` }));
    });
    const event = { id: 'a'.repeat(32), title: 'Company event', revision: 1, status: 'draft' };
    let quizId = null;
    let session = null;
    const commands = [];
    await page.route('**/api/**', async route => {
      const req = route.request();
      const path = new URL(req.url()).pathname;
      if (req.method() !== 'GET') commands.push(path);
      if (path.endsWith('/quiz') && req.method() === 'PUT') {
        quizId = req.postDataJSON().quiz_id;
        event.revision += 1;
        return route.fulfill({ json: { event, quiz_id: quizId, session } });
      }
      if (path.endsWith('/session') && req.method() === 'POST') {
        expect(req.postDataJSON().revision).toBe(2);
        await new Promise(resolve => setTimeout(resolve, 150));
        session = { pin: '654321', instance_id: 'f'.repeat(32), quiz_id: 7, phase: 'lobby', can_open: true };
        event.revision += 1;
        return route.fulfill({ json: { event, quiz_id: quizId, session } });
      }
      if (path.endsWith('/game')) return route.fulfill({ json: {
        event, quiz_id: quizId, session, quizzes: [{ id: 7, title: 'Team quiz', question_count: 5 }, { id: 8, title: 'Empty', question_count: 0 }],
      } });
      if (path === '/api/events') return route.fulfill({ json: { items: [event], has_more: false } });
      if (path.includes('/room-instance/')) return route.fulfill({ json: { instance_id: 'f'.repeat(32) } });
      return route.fulfill({ json: [] });
    });
    await page.routeWebSocket('**/ws/**', ws => {
      ws.send(JSON.stringify({ type: 'players', players: ['HOST', 'DISPLAY', 'Ada'] }));
      ws.onMessage(message => commands.push(message));
    });
    const openSetup = async () => {
      await page.getByRole('button', { name: 'Etkinliklerim', exact: true }).click();
      await page.getByRole('button', { name: 'Quiz ve Oturum: Company event', exact: true }).click();
    };
    await page.goto('http://localhost:5173');
    await openSetup();
    await expect(page.getByRole('button', { name: 'Oturum Oluştur', exact: true })).toBeDisabled();
    await page.getByLabel('Etkinlik quizi').selectOption('7');
    await page.getByRole('button', { name: 'Quiz Seçimini Kaydet' }).click();
    const create = page.getByRole('button', { name: 'Oturum Oluştur', exact: true });
    await expect(create).toBeEnabled();
    await create.click();
    await expect(create).toBeDisabled();
    await expect(page.getByText('Oyuncular bekleniyor', { exact: true })).toBeVisible();
    await expect(page.getByLabel('Etkinlik quizi')).toHaveCount(0);
    await page.getByRole('button', { name: 'QR kodunu büyüt' }).click();
    await expect(page.getByRole('dialog', { name: 'Yarışmaya katıl' })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Katılım bağlantısı', exact: true })).toHaveAttribute('href', /pin=654321/);
    await page.getByRole('button', { name: 'Kapat', exact: true }).click();
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Etkinliklerim', exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Quiz ve Oturum: Company event', exact: true }).click();
    await expect(page.getByText('Oyuncular bekleniyor', { exact: true })).toBeVisible();
    await page.getByRole('button', { name: `${role} Ekranını Aç` }).click();
    if (role === 'Host') await expect(page.getByRole('button', { name: 'Oyunu Başlat' })).toBeVisible();
    else {
      await expect(page.getByRole('heading', { name: 'Oyuncular Bekleniyor...' })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Oyunu Başlat' })).toHaveCount(0);
    }
    expect(commands).toEqual([`/api/events/${event.id}/quiz`, `/api/events/${event.id}/session`]);
  });
}

test('EVENT-02 closed session cannot create another room', async ({ page }) => {
  await page.addInitScript(() => {
    const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({ email: 'owner@test', token: `test.${payload}.test` }));
  });
  const event = { id: 'a'.repeat(32), title: 'Closed event', revision: 3 };
  await page.route('**/api/**', route => route.fulfill({ json: route.request().url().includes('/game')
    ? { event, quiz_id: 7, quizzes: [], session: { phase: 'closed', can_open: false, quiz_id: 7 } }
    : { items: [event], has_more: false } }));
  await page.goto('http://localhost:5173');
  await page.getByRole('button', { name: 'Etkinliklerim', exact: true }).click();
  await page.getByRole('button', { name: 'Quiz ve Oturum: Closed event', exact: true }).click();
  await expect(page.getByText('Oda kapalı', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Oturum Oluştur', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Host Ekranını Aç' })).toHaveCount(0);
});

test('EVENT-06 program Display follows slides, quiz and closing on one URL', async ({ page }) => {
  const instance = 'f'.repeat(32);
  const key = 'k'.repeat(43);
  const original = { who: 'HOST', pin: '123456', instanceId: 'b'.repeat(32) };
  await page.addInitScript(value => {
    if (!localStorage.getItem('quizblast_active_session')) {
      localStorage.setItem('quizblast_active_session', JSON.stringify(value));
    }
  }, original);
  const live = {
    title: 'Company program',
    steps: [{ title: 'Opening', kind: 'presentation' }, { title: 'Team quiz', kind: 'quiz' },
      { title: 'Closing', kind: 'presentation' }],
    cursor: 0, view: 'step', revision: 2, page: 0, page_count: 2, quiz_display: null,
  };
  await page.route('**/api/events/display/program/state', route => {
    expect(route.request().headers().authorization).toBe(`Bearer ${key}`);
    return route.fulfill({ json: live });
  });
  await page.route('**/api/events/display/program/page/*', route => {
    expect(route.request().headers().authorization).toBe(`Bearer ${key}`);
    return route.fulfill({
      contentType: 'image/png',
      body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j5ZkAAAAASUVORK5CYII=', 'base64'),
    });
  });
  await page.route('**/api/room-instance/654321', route =>
    route.fulfill({ json: { instance_id: instance } }));
  let quizConnections = 0;
  await page.routeWebSocket('**/ws/**', ws => {
    expect(new URL(ws.url()).pathname).toBe('/ws/654321/DISPLAY');
    expect(new URL(ws.url()).searchParams.get('instance')).toBe(instance);
    quizConnections += 1;
    ws.send(JSON.stringify({ type: 'players', players: ['HOST', 'DISPLAY', 'Ada'] }));
  });
  const displayUrl = `http://localhost:5173/#event-display=${key}`;
  await page.goto(displayUrl);
  await expect(page.getByRole('heading', { name: 'Opening' })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Sunum slaytı' })).toBeVisible();
  const controls = page.getByRole('group', { name: 'Ekran görünümü' });
  await controls.getByRole('button', { name: 'Ekrana sığdır', exact: true }).click();
  await controls.getByRole('button', { name: 'Tam ekran', exact: true }).click();
  const originalStage = await page.locator('.qb-stage').elementHandle();
  async function expectContinuousStage() {
    await expect(controls).toHaveCount(1);
    await expect(controls.getByRole('button', { name: 'Normal görünüm' })).toHaveAttribute('aria-pressed', 'true');
    await expect(controls.getByRole('button', { name: 'Tam ekrandan çık' })).toHaveAttribute('aria-pressed', 'true');
    expect(await originalStage.evaluate(node => node.isConnected && document.fullscreenElement === node)).toBe(true);
  }
  await expectContinuousStage();
  Object.assign(live, { page: 1, revision: 3 });
  await expect(page.getByText('Slayt 2 / 2')).toBeVisible();
  await expectContinuousStage();
  Object.assign(live, { cursor: 1, revision: 4, page_count: 0, quiz_display: { pin: '654321', instance_id: instance } });
  await expect(page.getByRole('heading', { name: 'Oyuncular Bekleniyor...' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Oyunu Başlat' })).toHaveCount(0);
  await expectContinuousStage();
  // Return from quiz, then reopen it without changing the viewport or its modes.
  Object.assign(live, { cursor: 2, view: 'agenda', revision: 5, quiz_display: null });
  await expect(page.getByRole('heading', { name: /^(Sırada: )?Closing$/ })).toBeVisible();
  await expectContinuousStage();
  Object.assign(live, { cursor: 1, view: 'step', revision: 6, quiz_display: { pin: '654321', instance_id: instance } });
  await expect(page.getByRole('heading', { name: 'Oyuncular Bekleniyor...' })).toBeVisible();
  await expectContinuousStage();
  await controls.getByRole('button', { name: 'Tam ekrandan çık' }).click();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Oyuncular Bekleniyor...' })).toBeVisible();
  await expect(controls.getByRole('button', { name: 'Normal görünüm' })).toHaveAttribute('aria-pressed', 'true');
  await expect(controls.getByRole('button', { name: 'Tam ekran', exact: true })).toBeVisible();
  expect(quizConnections).toBe(3);
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('quizblast_active_session')))).toEqual(original);
  expect(await page.evaluate(() => sessionStorage.getItem('quizblast_active_session'))).toBeNull();
  Object.assign(live, { cursor: 2, view: 'agenda', revision: 7, quiz_display: null });
  await expect(page.getByRole('heading', { name: /^(Sırada: )?Closing$/ })).toBeVisible();
  await expect(page.getByRole('listitem').filter({ hasText: 'Closing' })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Sunum slaytı' })).toHaveCount(0);
  Object.assign(live, { view: 'step', revision: 8, page: 0, page_count: 1 });
  await expect(page.getByRole('heading', { name: 'Closing', exact: true })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Sunum slaytı' })).toBeVisible();
  await expect(page).toHaveURL(displayUrl);
});


for (const [width, height] of [[1920, 1080], [1280, 720], [390, 844]]) {
  test(`R03-C02 presentation uses available display ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const live = { title: 'Presentation event', steps: [{ title: 'Slide show', kind: 'presentation' }], cursor: 0, view: 'step', revision: 1, page: 0, page_count: 2, quiz_display: null };
    await page.route('**/api/events/display/program/state', route => route.fulfill({ json: live }));
    await page.route('**/api/events/display/program/page/*', route => route.fulfill({
      contentType: 'image/svg+xml',
      body: live.page === 0 ? '<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="900"><rect width="1600" height="900" fill="blue"/></svg>' : '<svg xmlns="http://www.w3.org/2000/svg" width="900" height="1200"><rect width="900" height="1200" fill="blue"/></svg>',
    }));
    await page.goto('http://localhost:5173/#event-display=' + 'k'.repeat(43));
    const image = page.getByRole('img', { name: 'Sunum slaytı' });
    async function expectContained() {
      await expect(image).toBeVisible();
      await expect.poll(() => image.evaluate(node => {
        const r = node.getBoundingClientRect();
        const stage = node.closest('.qb-stage__viewport').getBoundingClientRect();
        const ratio = Math.min(r.width / node.naturalWidth, r.height / node.naturalHeight);
        return node.naturalWidth > 0 && getComputedStyle(node).objectFit === 'contain' &&
          r.left >= stage.left - 1 && r.right <= stage.right + 1 && r.top >= stage.top - 1 && r.bottom <= stage.bottom + 1 &&
          r.width >= stage.width * .9 && r.height >= stage.height * .65 && ratio > 0;
      })).toBe(true);
    }
    await expectContained();
    await page.getByRole('button', { name: 'Ekrana sığdır', exact: true }).click();
    await expectContained();
    Object.assign(live, { page: 1, revision: 2 });
    await expect(page.getByText('Slayt 2 / 2')).toBeVisible();
    await expect.poll(() => image.evaluate(node => node.naturalWidth)).toBe(900);
    await expectContained();
    await page.reload();
    await expect(page.getByText('Slayt 2 / 2')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Normal görünüm' })).toHaveAttribute('aria-pressed', 'true');
    await expectContained();
    await page.getByRole('button', { name: 'Normal görünüm' }).click();
    await page.reload();
    await expect(page.getByRole('button', { name: 'Ekrana sığdır', exact: true })).toHaveAttribute('aria-pressed', 'false');
    await expectContained();
  });
}


test('R03-E02 completed event general report links individual quiz results', async ({page})=>{
  const id='a'.repeat(32), step='b'.repeat(32);
  await page.addInitScript(()=>{const payload=btoa(JSON.stringify({exp:Math.floor(Date.now()/1000)+3600}));localStorage.setItem('quizblast_user',JSON.stringify({email:'owner@test',token:'test.'+payload+'.test'}));});
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/api/events')return route.fulfill({json:{items:[{id,title:'Company event',status:'completed'}],has_more:false}});
    if(path.endsWith('/program-report'))return route.fulfill({json:{event_id:id,event_title:'Company event',status:'completed',completed_steps:3,total_steps:3,steps:[{index:0,kind:'presentation',title:'Opening',status:'completed'},{index:1,kind:'quiz',title:'Team quiz',status:'completed',quiz_report:{status:'available',step_id:step,quiz_title:'Team quiz',participant_count:2}},{index:2,kind:'quiz',title:'Expired quiz',status:'completed',quiz_report:{status:'expired'}}]}});
    if(path.endsWith('/steps/'+step+'/report'))return route.fulfill({json:{event_title:'Company event',quiz_title:'Team quiz',completed_at:'2026-12-08T00:00:00Z',expires_at:'2026-12-23T00:00:00Z',ranking:[{name:'Ada',score:100},{name:'Bora',score:50}]}});
    return route.fulfill({json:[]});
  });
  await page.goto('http://localhost:5173');
  await page.getByRole('button',{name:'Etkinliklerim',exact:true}).click();
  await page.getByRole('button',{name:'Genel Etkinlik Raporu: Company event'}).click();
  await expect(page.getByRole('heading',{name:'Genel Etkinlik Raporu'})).toBeVisible();
  await expect(page.getByText('3 / 3 adım tamamlandı')).toBeVisible();
  await expect(page.getByText('Raporun erişim süresi doldu.')).toBeVisible();
  await page.getByRole('button',{name:'Quiz Raporu',exact:true}).click();
  await expect(page.getByRole('cell',{name:'Ada'})).toBeVisible();
  await page.getByRole('button',{name:'Oturuma Dön'}).click();
  await expect(page.getByRole('heading',{name:'Genel Etkinlik Raporu'})).toBeVisible();
  await page.getByRole('button',{name:'Geri Dön'}).click();
  await expect(page.getByRole('heading',{name:'Etkinliklerim',exact:true})).toBeVisible();
});

test('G09-F04 Host presentation shows title and page count without fetching slide images', async ({ page }) => {
  const id = 'a'.repeat(32);
  const title = 'UzunSunumBaşlığı'.repeat(8);
  await page.addInitScript(() => {
    const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({ email: 'owner@test', token: `test.${payload}.test` }));
  });
  await page.setViewportSize({ width: 390, height: 844 });
  const live = { title: 'Presentation event', steps: [{ title, kind: 'presentation' }], cursor: 0, view: 'step', revision: 1, page: 0, page_count: 2 };
  let pageRequests = 0;
  await page.route('**/api/**', route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (path === '/api/events') return route.fulfill({ json: { items: [{ id, title: live.title, status: 'running' }], has_more: false } });
    if (path.includes('/display/program/page/')) pageRequests++;
    if (path.endsWith('/live')) {
      if (req.method() !== 'GET') {
        expect(req.postDataJSON().action).toBe('next_page');
        Object.assign(live, { page: 1, revision: 2 });
      }
      return route.fulfill({ json: { live, display_key: 'k'.repeat(43) } });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto('http://localhost:5173');
  await page.getByRole('button', { name: 'Etkinliklerim', exact: true }).click();
  await page.getByRole('button', { name: 'Canlı Etkinlik: Presentation event' }).click();
  await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible();
  await expect(page.getByText('Slayt 1 / 2', { exact: true })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Sunum slaytı' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Sonraki Slayt', exact: true }).click();
  await expect(page.getByText('Slayt 2 / 2', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Sonraki Slayt', exact: true })).toBeDisabled();
  expect(pageRequests).toBe(0);
});

test('G09-F04 uploaded presentation does not automatically open preview', async ({ page }) => {
  const id = 'a'.repeat(32), deck = 'b'.repeat(32);
  await page.addInitScript(() => {
    const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({ email: 'owner@test', token: `test.${payload}.test` }));
  });
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/events') return route.fulfill({ json: { items: [{ id, title: 'Presentation event', status: 'draft' }], has_more: false } });
    if (path.endsWith('/agenda')) return route.fulfill({ json: { title: 'Presentation event', revision: 1, steps: [{ kind: 'presentation', title: 'Opening' }], deck_names: {} } });
    if (path.endsWith('/decks')) return route.fulfill({ json: { id: deck, name: 'Opening.pdf', page_count: 2 } });
    return route.fulfill({ json: [] });
  });
  await page.goto('http://localhost:5173');
  await page.getByRole('button', { name: 'Etkinliklerim', exact: true }).click();
  await page.getByRole('button', { name: 'Program: Presentation event' }).click();
  await page.locator('input[type=file]').setInputFiles({ name: 'Opening.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-test') });
  await expect(page.getByText('Opening.pdf', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Sunum Önizleme' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Sunumu Önizle' }).click();
  await expect(page.getByRole('heading', { name: 'Sunum Önizleme' })).toBeVisible();
  await page.getByRole('button', { name: 'Önizlemeyi Kapat' }).click();
  await expect(page.getByRole('heading', { name: 'Sunum Önizleme' })).toHaveCount(0);
});

test('G09-F05 timed break follows server snapshots on Host and Display, including reload and zero', async ({ browser }) => {
  const id = 'a'.repeat(32), key = 'k'.repeat(43);
  const host = await browser.newPage(), display = await browser.newPage();
  const live = { title: 'Break event', steps: [{ kind: 'break', title: 'Coffee', break_seconds: 600 }, {kind:'presentation',title:'Next presentation'}],
    cursor: 0, view: 'step', revision: 2, page: 0, page_count: 0, break_clock: {duration_seconds:600,remaining_seconds:599} };
  await host.addInitScript(() => {
    const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({ email: 'owner@test', token: `test.${payload}.test` }));
  });
  let commands = 0;
  try {
    await host.route('**/api/**', route => {
      const req = route.request(), path = new URL(req.url()).pathname;
      if (path === '/api/events') return route.fulfill({json:{items:[{id,title:live.title,status:'running'}],has_more:false}});
      if (path.endsWith('/live')) {
        if (req.method() === 'PUT') {
          expect(req.postDataJSON()).toEqual({action:'complete',revision:2});
          commands++;
          Object.assign(live,{cursor:1,view:'agenda',revision:3,break_clock:null});
        }
        return route.fulfill({json:{live,display_key:key}});
      }
      return route.fulfill({json:[]});
    });
    await display.route('**/api/events/display/program/state', route => route.fulfill({json:live}));
    await host.goto('http://localhost:5173');
    await host.getByRole('button',{name:'Etkinliklerim',exact:true}).click();
    await host.getByRole('button',{name:'Canlı Etkinlik: Break event'}).click();
    await display.goto('http://localhost:5173/#event-display='+key);
    for (const page of [host,display]) {
      await expect(page.getByRole('timer')).toHaveText('09:59');
      await expect(page.getByText('Sıradaki etkinlik:',{exact:false})).toContainText('Next presentation');
    }
    live.break_clock.remaining_seconds=120;
    await host.reload();
    await display.reload();
    for (const page of [host,display]) await expect(page.getByRole('timer')).toHaveText('02:00');
    live.break_clock.remaining_seconds=0;
    for (const page of [host,display]) await expect(page.getByRole('timer')).toHaveText('00:00');
    expect(commands).toBe(0);
    await host.getByRole('button',{name:'Adımı Bitir ve Programa Dön'}).click();
    await expect(host.getByRole('timer')).toHaveCount(0);
    await expect(display.getByRole('timer')).toHaveCount(0);
    expect(commands).toBe(1);
  } finally { await host.close(); await display.close(); }
});
