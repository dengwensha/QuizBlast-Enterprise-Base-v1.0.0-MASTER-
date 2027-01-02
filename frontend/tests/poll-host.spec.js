import { test, expect } from '@playwright/test';

test('POLL-01C-02 host creates poll, sees owner aggregates, reloads and closes', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1365, height: 900 } });
  await context.addInitScript(() => {
    const jwt = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({
      email: 'poll-host@example.test', token: 'test.' + jwt + '.sig',
    }));
  });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('dialog', d => d.accept());
  const pollId = 'a'.repeat(32), sessionId = 'b'.repeat(32), invite = 'c'.repeat(43);
  let createdPoll = null, currentStatus = 'open', voteTotal = 0, resultsReads = 0;
  await page.route('**/api/**', async route => {
    if (new URL(route.request().url()).pathname === '/api/release-features') return route.fulfill({json:{poll_enabled:true}});
    const req = route.request(), url = new URL(req.url()), path = url.pathname;
    const data = req.postData() ? req.postDataJSON() : null;
    const respond = (status, json) => route.fulfill({ status, json });
    if (!req.headers().authorization?.startsWith('Bearer test.'))
      return respond(401, { detail: 'invalid_authentication_credentials' });
    if (path === '/api/polls' && req.method() === 'GET')
      return respond(200, { items: createdPoll ? [createdPoll] : [], has_more: false });
    if (path === '/api/polls' && req.method() === 'POST') {
      createdPoll = { id: pollId, question: data.question, options: data.options, revision: 1 };
      return respond(201, createdPoll);
    }
    if (path === '/api/polls/' + pollId + '/sessions' && req.method() === 'POST')
      return respond(201, { session_id: sessionId, invite, status: 'open', definition_revision: 1 });
    if (path === '/api/poll-sessions/' + sessionId + '/results' && req.method() === 'GET') {
      resultsReads += 1;
      return respond(200, {
        session_id: sessionId, status: currentStatus, definition_revision: 1,
        question: 'Do you prefer CAD or CAM?', total_votes: voteTotal,
        registered_participants: 2,
        response_rate_percent: voteTotal === 0 ? 0 : voteTotal === 1 ? 50 : 100,
        options: [
          { index: 0, label: 'CAD', votes: voteTotal === 0 ? 0 : 1, percent: voteTotal === 0 ? 0 : voteTotal === 1 ? 100 : 50 },
          { index: 1, label: 'CAM', votes: voteTotal === 2 ? 1 : 0, percent: voteTotal === 2 ? 50 : 0 },
        ],
      });
    }
    if (path === '/api/poll-sessions/' + sessionId + '/close' && req.method() === 'POST') {
      currentStatus = 'closed';
      return respond(200, { session_id: sessionId, status: 'closed' });
    }
    return respond(404, { detail: 'not_found' });
  });
  try {
    await page.goto('http://localhost:5173/?poll-host=1');
    await expect(page.getByRole('heading', { name: 'Canlı anket yönetimi' })).toBeVisible();
    const questionField = page.getByLabel('Soru', { exact: true });
    await expect(questionField).toBeVisible();
    await questionField.fill('Do you prefer CAD or CAM?');
    await expect(questionField).toHaveValue('Do you prefer CAD or CAM?');
    const option = index => page.getByLabel('Seçenek ' + index, { exact: true });
    await expect(option(1)).toHaveValue('Evet');
    await expect(option(2)).toHaveValue('Hayır');
    const add = page.getByRole('button', { name: 'Seçenek ekle' });
    const save = page.getByRole('button', { name: 'Anketi kaydet' });
    await expect(page.getByRole('button', { name: 'Seçenek 1 sil' })).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Seçenek 1 yukarı taşı' })).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Seçenek 2 aşağı taşı' })).toBeDisabled();
    await option(1).fill('CAD');
    await option(2).fill('');
    await expect(save).toBeDisabled();
    await expect(page.getByText('Her seçenek alanı doldurulmalıdır.')).toBeVisible();
    await option(2).fill('cad');
    await expect(save).toBeDisabled();
    await expect(page.getByText('Seçenekler birbirinden farklı olmalıdır.')).toBeVisible();
    await option(2).fill('X'.repeat(161));
    await expect(save).toBeDisabled();
    await expect(page.getByText('Her seçenek en fazla 160 karakter olmalıdır.', { exact: true })).toBeVisible();
    for (let index = 3; index <= 6; index++) {
      await add.click();
      await expect(option(index)).toBeVisible();
    }
    await expect(add).toBeDisabled();
    await expect(option(7)).toHaveCount(0);
    await expect(save).toBeDisabled();
    expect(createdPoll).toBeNull();
    for (let index = 6; index >= 3; index--) {
      await page.getByRole('button', { name: 'Seçenek ' + index + ' sil' }).click();
      await expect(option(index)).toHaveCount(0);
    }
    await option(1).fill(' CAD ');
    await option(2).fill('CAM ');
    const draft = page.getByRole('region', { name: 'Taslak önizleme' });
    await page.getByRole('button', { name: 'Seçenek 2 yukarı taşı' }).click();
    await expect(draft.getByRole('listitem')).toHaveText(['CAM', 'CAD']);
    await page.getByRole('button', { name: 'Seçenek 1 aşağı taşı' }).click();
    await expect(draft.getByRole('listitem')).toHaveText(['CAD', 'CAM']);
    await expect(draft.getByText('Do you prefer CAD or CAM?')).toBeVisible();
    await expect(save).toBeEnabled();
    await save.click();
    await expect(page.getByRole('region', { name: 'Yayın öncesi önizleme' }).getByRole('listitem')).toHaveText(['CAD', 'CAM']);
    await expect(page.getByRole('combobox', { name: 'Hazır anket' })).toHaveValue(pollId);
    await page.getByRole('button', { name: 'Yeni anket oturumu aç' }).click();
    await expect(page.getByTestId('poll-total-votes')).toHaveText('0');
    await expect(page.getByTestId('poll-registered')).toHaveText('2');
    await expect(page.getByLabel('Katılım bağlantısı')).toHaveValue(/\?poll=/);
    await expect(page.getByRole('img', { name: 'Ankete katılım QR kodu' })).toBeVisible();
    await expect(page.getByText('Bağlantı localhost kullanıyor.', { exact: false })).toBeVisible();
    voteTotal = 2;
    await expect(page.getByTestId('poll-total-votes')).toHaveText('2', { timeout: 7000 });
    await expect(page.getByRole('progressbar', { name: 'CAD' })).toHaveAttribute('aria-valuenow', '50');
    await page.reload();
    await expect(page.getByTestId('poll-total-votes')).toHaveText('2');
    await page.getByRole('button', { name: 'Anketi kapat' }).click();
    await expect(page.getByText('Kapalı', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Yeni oturuma geç' })).toBeVisible();
    expect(resultsReads).toBeGreaterThanOrEqual(3);
    expect(errors).toEqual([]);
  } finally { await context.close(); }
});

test('POLL-01C-02 host refuses anonymous management', async ({ page }) => {
  await page.goto('http://localhost:5173/?poll-host=1');
  await expect(page.getByText('Host işlemleri için hesabınızla giriş yapmalısınız.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Yeni anket oturumu aç' })).toHaveCount(0);
});

test('POLL-A01-S01 history recovers prior closed results without changing live controls', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1365, height: 900 } });
  const pollId = 'a'.repeat(32), liveId = 'b'.repeat(32), oldId = 'c'.repeat(32), emptyId = 'd'.repeat(32);
  await context.addInitScript(({ pollId, liveId }) => {
    // Init scripts run on every document, including reload. Seed the fixture
    // exactly once in this tab so deliberately removed state stays removed.
    if (sessionStorage.getItem('qb_poll_history_fixture_seeded')) return;
    const jwt = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({ email: 'history@example.test', token: 'test.' + jwt + '.sig' }));
    localStorage.setItem('qb_poll_host_history@example.test', JSON.stringify({
      poll_id: pollId, session_id: liveId, invite: 'e'.repeat(43), status: 'open', definition_revision: 1,
    }));
    sessionStorage.setItem('qb_poll_history_fixture_seeded', '1');
  }, { pollId, liveId });
  const page = await context.newPage();
  const mutations = [];
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  let unblock, started;
  const gate = new Promise(resolve => { unblock = resolve; });
  const startedRequest = new Promise(resolve => { started = resolve; });
  const makeResult = (id, status, question, votes, registered) => ({
    session_id: id, status, question, definition_revision: 1, total_votes: votes,
    registered_participants: registered, response_rate_percent: registered ? votes * 100 / registered : 0,
    options: [{ index: 0, label: 'Evet\nKatılıyorum', votes, percent: votes ? 100 : 0 },
      { index: 1, label: 'Hayır', votes: 0, percent: 0 }],
  });
  const item = id => ({ session_id: id, status: 'closed', definition_revision: 1, created_at: '2026-12-12T12:00:00Z' });
  await page.route('**/api/**', async route => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname;
    const respond = (status, json) => route.fulfill({ status, json });
    if (req.method() !== 'GET') { mutations.push(path); return respond(500, {}); }
    if (path === '/api/release-features') return respond(200, { poll_enabled: true });
    if (!req.headers().authorization?.startsWith('Bearer test.')) return respond(401, {});
    if (path === '/api/polls') return respond(200, { items: [{ id: pollId, question: 'History poll?' }], has_more: false });
    if (path === '/api/polls/' + pollId + '/sessions') {
      return respond(200, url.searchParams.get('offset') === '20'
        ? { items: [item(oldId)], has_more: false }
        : { items: [item(oldId), item(emptyId)], has_more: true });
    }
    if (path === '/api/poll-sessions/' + liveId + '/results')
      return respond(200, makeResult(liveId, 'open', 'Live question\nDetails', 5, 5));
    if (path === '/api/poll-sessions/' + oldId + '/results') {
      started();
      await gate;
      return respond(200, makeResult(oldId, 'closed', 'Old question\nDetails', 2, 2)).catch(() => {});
    }
    if (path === '/api/poll-sessions/' + emptyId + '/results')
      return respond(200, makeResult(emptyId, 'closed', 'Empty closed question', 0, 0));
    return respond(404, {});
  });
  try {
    await page.goto('http://localhost:5173/?poll-host=1');
    await expect(page.getByTestId('poll-total-votes')).toHaveText('5');
    const liveQuestion = page.locator('.qb-poll-host__result-question');
    await expect(liveQuestion).toHaveCSS('white-space', 'pre-wrap');
    expect(await liveQuestion.textContent()).toBe('Live question\nDetails');
    const liveOption = page.locator('.qb-poll-host__bars .qb-poll-host__row>span').first();
    await expect(liveOption).toHaveCSS('white-space', 'pre-wrap');
    expect(await liveOption.textContent()).toBe('Evet\nKatılıyorum');
    await page.getByRole('button', { name: 'Sonuç değerlendirme' }).click();
    await expect(page.getByRole('heading', { name: 'Geçmiş anket sonuçları' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Anketi kapat' })).toHaveCount(0);
    await expect(page.getByRole('img', { name: 'Ankete katılım QR kodu' })).toHaveCount(0);
    await page.getByLabel('Değerlendirilecek anket').selectOption(pollId);
    await page.getByTestId('poll-history-session-' + oldId).click();
    await startedRequest;
    await page.getByTestId('poll-history-session-' + emptyId).click();
    await expect(page.getByTestId('poll-history-total-votes')).toHaveText('0');
    await expect(page.getByText('Henüz kayıtlı katılımcı yok; yanıt oranı hesaplanamaz.')).toBeVisible();
    unblock();
    await expect(page.getByRole('heading', { name: 'Empty closed question' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Old question' })).toHaveCount(0);
    await page.getByRole('group', { name: 'Oturum sayfaları' }).getByRole('button', { name: 'Sonraki' }).click();
    await page.getByTestId('poll-history-session-' + oldId).click();
    await expect(page.getByTestId('poll-history-total-votes')).toHaveText('2');
    const historyQuestion = page.locator('.qb-poll-host__result-question');
    await expect(historyQuestion).toHaveCSS('white-space', 'pre-wrap');
    expect(await historyQuestion.textContent()).toBe('Old question\nDetails');
    const historyOption = page.locator('.qb-poll-host__bars .qb-poll-host__row>span').first();
    await expect(historyOption).toHaveCSS('white-space', 'pre-wrap');
    expect(await historyOption.textContent()).toBe('Evet\nKatılıyorum');
    await page.getByRole('button', { name: 'Anket oluşturma ve yayın' }).click();
    await expect(page.getByTestId('poll-total-votes')).toHaveText('5');
    await expect(page.getByRole('button', { name: 'Anketi kapat' })).toBeVisible();
    await page.evaluate(() => localStorage.removeItem('qb_poll_host_history@example.test'));
    await page.reload();
    expect(await page.evaluate(() => localStorage.getItem('qb_poll_host_history@example.test'))).toBeNull();
    await expect(page.getByText('Başlamak için bir anket oturumu açın.')).toBeVisible();
    await page.getByRole('button', { name: 'Sonuç değerlendirme' }).click();
    await page.getByLabel('Değerlendirilecek anket').selectOption(pollId);
    await page.getByTestId('poll-history-session-' + oldId).click();
    await expect(page.getByTestId('poll-history-total-votes')).toHaveText('2');
    expect(mutations).toEqual([]);
    expect(errors).toEqual([]);
  } finally { unblock(); await context.close(); }
});

test('POLL-A01-S03 library navigates beyond fifty definitions and recovers after a failed page', async ({ page }) => {
  await page.addInitScript(() => {
    const jwt = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({ email: 'library@example.test', token: 'test.' + jwt + '.sig' }));
  });
  const definitions = Array.from({ length: 51 }, (_, i) => ({
    id: (i + 1).toString(16).padStart(32, '0'), question: 'Anket ' + (i + 1), options: ['Evet', 'Hayır'], revision: 1,
  }));
  const createdId = 'f'.repeat(32);
  let failNext = true;
  const errors = [], offsets = [], mutations = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/api/**', async route => {
    const req = route.request(), url = new URL(req.url());
    const reply = (status, json) => route.fulfill({ status, json });
    if (url.pathname === '/api/release-features') return reply(200, { poll_enabled: true });
    if (!req.headers().authorization?.startsWith('Bearer test.')) return reply(401, {});
    if (url.pathname === '/api/polls' && req.method() === 'GET') {
      const offset = Number(url.searchParams.get('offset'));
      const limit = Number(url.searchParams.get('limit'));
      offsets.push(offset);
      if (offset === 50 && failNext) { failNext = false; return reply(503, {}); }
      const q = (url.searchParams.get('q') || '').toLowerCase();
      const matches = definitions.filter(p => p.question.toLowerCase().includes(q));
      return reply(200, { items: matches.slice(offset, offset + limit), has_more: matches.length > offset + limit });
    }
    if (url.pathname === '/api/polls' && req.method() === 'POST') {
      mutations.push(url.pathname);
      const poll = { ...req.postDataJSON(), id: createdId, revision: 1 };
      definitions.unshift(poll);
      return reply(201, poll);
    }
    return reply(404, {});
  });
  await page.goto('http://localhost:5173/?poll-host=1');
  const select = page.getByRole('combobox', { name: 'Hazır anket' });
  const pages = page.getByRole('group', { name: 'Anket kütüphanesi sayfaları' });
  const next = pages.getByRole('button', { name: 'Sonraki' });
  const previous = pages.getByRole('button', { name: 'Önceki' });
  const preview = page.getByRole('region', { name: 'Yayın öncesi önizleme' });
  await expect(pages.getByRole('status')).toHaveText('Sayfa 1 · 50 anket');
  await expect(previous).toBeDisabled();
  await next.click();
  await expect(page.getByText('Anket listesi alınamadı. Yeniden deneyin.')).toBeVisible();
  await expect(select).toHaveValue(definitions[0].id);
  await next.click();
  await expect(pages.getByRole('status')).toHaveText('Sayfa 2 · 1 anket');
  await expect(select).toHaveValue(definitions[50].id);
  await expect(preview.getByText('Anket 51')).toBeVisible();
  await expect(next).toBeDisabled();
  await previous.click();
  await expect(pages.getByRole('status')).toHaveText('Sayfa 1 · 50 anket');
  await next.click();
  await expect(pages.getByRole('status')).toHaveText('Sayfa 2 · 1 anket');
  await page.getByLabel('Soru', { exact: true }).fill('Yeni anket');
  await page.getByRole('button', { name: 'Anketi kaydet' }).click();
  await expect(pages.getByRole('status')).toHaveText('Sayfa 1 · 50 anket');
  await expect(select).toHaveValue(createdId);
  await expect(preview.getByText('Yeni anket')).toBeVisible();
  // StrictMode may abort and repeat the initial read in development.
  expect(offsets.slice(-5)).toEqual([50, 50, 0, 50, 0]);
  expect(offsets.slice(0, -5).length).toBeGreaterThan(0);
  expect(offsets.slice(0, -5).every(offset => offset === 0)).toBe(true);
  // Search includes definitions beyond the first page, not only visible records.
  const search = page.getByRole('searchbox', { name: 'Anketlerde ara' });
  await search.fill('Anket 51');
  await page.getByRole('button', { name: 'Ara', exact: true }).click();
  await expect(pages.getByRole('status')).toHaveText('Sayfa 1 · 1 anket');
  await expect(preview.getByText('Anket 51')).toBeVisible();
  await expect(next).toBeDisabled();
  await search.fill('Anket');
  await search.press('Enter');
  await expect(pages.getByRole('status')).toHaveText('Sayfa 1 · 50 anket');
  await next.click();
  await expect(pages.getByRole('status')).toHaveText('Sayfa 2 · 2 anket');
  await expect(page.getByText('Uygulanan arama: Anket', { exact: true })).toBeVisible();
  await search.fill('Bulunmayan');
  await search.press('Enter');
  await expect(page.getByText('Aramanıza uygun anket bulunamadı.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Yeni anket oturumu aç' })).toBeDisabled();
  await page.getByRole('button', { name: 'Aramayı temizle' }).click();
  await expect(pages.getByRole('status')).toHaveText('Sayfa 1 · 50 anket');
  await expect(select).toHaveValue(createdId);
  expect(mutations).toEqual(['/api/polls']);
  expect(errors).toEqual([]);
});

test('POLL-A01-S05 copies an existing definition into a draft without changing the original', async ({ page }) => {
  await page.addInitScript(() => {
    const jwt = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({ email: 'copy@example.test', token: 'test.' + jwt + '.sig' }));
  });
  const source = { id: 'a'.repeat(32), question: 'Kaynak anket', options: ['CAD', 'CAM'], revision: 1 };
  const multiline = { id: 'b'.repeat(32), question: 'Çok satırlı\nanket', options: ['Birinci\nseçenek', 'İkinci'], revision: 1 };
  const copyId = 'c'.repeat(32);
  let saved;
  const mutations = [];
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/api/**', async route => {
    const req = route.request(), url = new URL(req.url());
    const reply = (status, json) => route.fulfill({ status, json });
    if (url.pathname === '/api/release-features') return reply(200, { poll_enabled: true });
    if (!req.headers().authorization?.startsWith('Bearer test.')) return reply(401, {});
    if (url.pathname === '/api/polls' && req.method() === 'GET')
      return reply(200, { items: saved ? [saved, source, multiline] : [source, multiline], has_more: false });
    mutations.push({ method: req.method(), path: url.pathname, body: req.postDataJSON() });
    if (url.pathname === '/api/polls' && req.method() === 'POST') {
      saved = { ...req.postDataJSON(), id: copyId, revision: 1 };
      return reply(201, saved);
    }
    return reply(404, {});
  });
  await page.goto('http://localhost:5173/?poll-host=1');
  const selector = page.getByRole('combobox', { name: 'Hazır anket' });
  const copy = page.getByRole('button', { name: 'Yeni taslağa kopyala' });
  const question = page.getByLabel('Soru', { exact: true });
  const option = index => page.getByLabel('Seçenek ' + index, { exact: true });
  await expect(selector).toHaveValue(source.id);
  await copy.click();
  await expect(question).toHaveValue(source.question);
  await expect(option(1)).toHaveValue('CAD');
  await expect(option(2)).toHaveValue('CAM');
  await expect(page.getByRole('region', { name: 'Taslak önizleme' }).getByRole('listitem')).toHaveText(source.options);
  await expect(page.getByText('Anket yeni taslağa aktarıldı. Orijinal anket ve sonuçları değişmez.')).toBeVisible();
  expect(mutations).toEqual([]);
  await question.fill('Kaydedilmemiş değişiklik');
  page.once('dialog', dialog => dialog.dismiss());
  await copy.click();
  await expect(question).toHaveValue('Kaydedilmemiş değişiklik');
  await selector.selectOption(multiline.id);
  page.once('dialog', dialog => dialog.accept());
  await copy.click();
  await expect(question).toHaveValue(multiline.question);
  await expect(option(1)).toHaveValue(multiline.options[0]);
  await expect(option(2)).toHaveValue(multiline.options[1]);
  await expect(option(3)).toHaveCount(0);
  await selector.selectOption(source.id);
  page.once('dialog', dialog => dialog.accept());
  await copy.click();
  await expect(question).toHaveValue(source.question);
  await question.fill('Yeni kopya');
  await option(1).fill('CAD');
  await option(2).fill('CAE\nİleri');
  await page.getByRole('button', { name: 'Anketi kaydet' }).click();
  await expect(selector).toHaveValue(copyId);
  await expect(page.getByRole('region', { name: 'Yayın öncesi önizleme' }).getByRole('listitem')).toHaveText(['CAD', 'CAE İleri']);
  await selector.selectOption(source.id);
  const originalPreview = page.getByRole('region', { name: 'Yayın öncesi önizleme' });
  await expect(originalPreview.getByText('Kaynak anket')).toBeVisible();
  await expect(originalPreview.getByRole('listitem')).toHaveText(['CAD', 'CAM']);
  expect(mutations).toEqual([{ method: 'POST', path: '/api/polls', body: { question: 'Yeni kopya', options: ['CAD', 'CAE\nİleri'] } }]);
  expect(errors).toEqual([]);
});

test('POLL-A02-S08 compares compatible closed sessions across pages without inventing rates', async ({ page }) => {
  await page.addInitScript(() => {
    const jwt = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({ email: 'comparison@example.test', token: 'test.' + jwt + '.sig' }));
  });
  const pollId = 'a'.repeat(32), otherPollId = 'b'.repeat(32);
  const aId = 'c'.repeat(32), bId = 'd'.repeat(32), zeroId = 'e'.repeat(32), mismatchId = 'f'.repeat(32);
  const sameRevisionMismatchId = '1'.repeat(32), zeroChoiceId = '2'.repeat(32);
  const item = (id, revision = 1) => ({ session_id: id, status: 'closed', definition_revision: revision, created_at: '2026-12-12T12:00:00Z' });
  const result = (id, registered, first, second, revision = 1, labels = ['CAD', 'CAM']) => ({
    ...item(id, revision), question: 'Topic?', registered_participants: registered, total_votes: first + second,
    response_rate_percent: registered ? (first + second) * 100 / registered : 0,
    options: [first, second].map((votes, index) => ({
      index, label: labels[index], votes, percent: first + second ? votes * 100 / (first + second) : 0,
    })),
  });
  const fixtures = {
    [aId]: result(aId, 8, 3, 1),
    [bId]: result(bId, 10, 2, 6),
    [zeroId]: result(zeroId, 0, 0, 0),
    [zeroChoiceId]: result(zeroChoiceId, 32, 1, 0),
    [mismatchId]: result(mismatchId, 8, 4, 4, 2),
    [sameRevisionMismatchId]: result(sameRevisionMismatchId, 8, 4, 4, 1, ['CAD', 'Other']),
  };
  const mutations = [], errors = [], exports = [];
  let failExport = true;
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', async route => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname;
    const reply = (status, json) => route.fulfill({ status, json });
    if (req.method() !== 'GET') { mutations.push(path); return reply(500, {}); }
    if (path === '/api/release-features') return reply(200, { poll_enabled: true });
    if (!req.headers().authorization?.startsWith('Bearer test.')) return reply(401, {});
    if (path === '/api/polls') return reply(200, { items: [
      { id: pollId, question: 'Topic?' }, { id: otherPollId, question: 'Other poll?' },
    ], has_more: false });
    if (path === '/api/polls/' + pollId + '/sessions') return reply(200, url.searchParams.get('offset') === '20'
      ? { items: [item(bId), item(zeroChoiceId), item(zeroId), item(mismatchId, 2), item(sameRevisionMismatchId)], has_more: false }
      : { items: [item(aId)], has_more: true });
    if (path === '/api/polls/' + otherPollId + '/sessions') return reply(200, { items: [], has_more: false });
    const id = path.split('/')[3];
    if (path === '/api/poll-sessions/' + id + '/results' && fixtures[id]) return reply(200, fixtures[id]);
    if (path === '/api/poll-sessions/' + id + '/export' && fixtures[id]) {
      const format = url.searchParams.get('format');
      exports.push({ id, format, compareTo: url.searchParams.get('compare_to') });
      if (failExport) { failExport = false; return reply(503, {}); }
      return route.fulfill({ status: 200, body: 'synthetic report bytes', contentType: format === 'xlsx'
        ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' : 'text/csv; charset=utf-8' });
    }
    return reply(404, {});
  });
  await page.goto('http://localhost:5173/?poll-host=1');
  await page.getByRole('button', { name: 'Sonuç değerlendirme' }).click();
  const pollSelect = page.getByLabel('Değerlendirilecek anket');
  await pollSelect.selectOption(pollId);
  await page.getByTestId('poll-history-session-' + aId).click();
  await expect(page.getByTestId('poll-history-total-votes')).toHaveText('4');
  await page.getByRole('button', { name: 'Referans A olarak seç' }).click();
  const comparison = page.getByRole('region', { name: 'Oturum karşılaştırması' });
  await expect(comparison.getByText(/başka bir tamamlanmış oturumu/)).toBeVisible();
  await page.getByRole('group', { name: 'Oturum sayfaları' }).getByRole('button', { name: 'Sonraki' }).click();
  await page.getByTestId('poll-history-session-' + bId).click();
  const table = comparison.getByRole('table');
  const cells = label => table.getByRole('row').filter({ has: page.getByRole('rowheader', { name: label, exact: true }) }).getByRole('cell');
  await expect(cells('Geçerli oy')).toHaveText(['4', '8', '+4']);
  await expect(cells('Kayıtlı katılımcı')).toHaveText(['8', '10', '+2']);
  await expect(cells('Yanıt oranı')).toHaveText(['%50', '%80', '+30 yp']);
  await expect(cells('CAD')).toHaveText(['3 oy · %75', '2 oy · %25', '−50 yp']);
  await expect(cells('CAM')).toHaveText(['1 oy · %25', '6 oy · %75', '+50 yp']);
  const chart = comparison.getByRole('region', { name: 'Karşılaştırma grafikleri' });
  const pair = label => chart.getByRole('group', { name: label, exact: true });
  const meter = (label, series) => pair(label).getByRole('meter', { name: series, exact: true });
  for (const [label, a, b] of [['Yanıt oranı', 50, 80], ['Seçenek: CAD', 75, 25], ['Seçenek: CAM', 25, 75]]) {
    for (const [series, value] of [['Referans A', a], ['Seçili B', b]]) {
      const bar = meter(label, series);
      await expect(bar).toHaveAttribute('aria-valuenow', String(value));
      await expect(bar).toHaveAttribute('aria-valuemin', '0');
      await expect(bar).toHaveAttribute('aria-valuemax', '100');
      expect(await bar.locator('div').evaluate(el => el.style.width)).toBe(value + '%');
    }
  }
  const report = page.getByRole('region', { name: 'Oturum raporu' });
  await report.getByRole('button', { name: 'CSV indir' }).click();
  await expect(report.getByRole('alert')).toContainText('Rapor indirilemedi');
  for (const [format, button] of [['csv', 'CSV indir'], ['xlsx', 'Excel indir']]) {
    const [download] = await Promise.all([page.waitForEvent('download'), report.getByRole('button', { name: button }).click()]);
    expect(download.suggestedFilename()).toBe('quizblast-poll-' + bId + '.' + format);
    expect(await download.failure()).toBeNull();
    await expect(report.getByRole('status')).toHaveText('İndirme başlatıldı.');
  }
  expect(exports).toEqual([{ id: bId, format: 'csv', compareTo: null },
    { id: bId, format: 'csv', compareTo: null }, { id: bId, format: 'xlsx', compareTo: null }]);
  const comparisonReport = comparison.getByRole('region', { name: 'Karşılaştırma raporu' });
  for (const [format, button] of [['csv', 'CSV indir'], ['xlsx', 'Excel indir']]) {
    const [download] = await Promise.all([page.waitForEvent('download'), comparisonReport.getByRole('button', { name: button }).click()]);
    expect(download.suggestedFilename()).toBe('quizblast-poll-comparison-' + aId + '-' + bId + '.' + format);
    expect(await download.failure()).toBeNull();
  }
  expect(exports.slice(-2)).toEqual([{ id: aId, format: 'csv', compareTo: bId },
    { id: aId, format: 'xlsx', compareTo: bId }]);
  await page.getByTestId('poll-history-session-' + zeroChoiceId).click();
  await expect(cells('Yanıt oranı')).toHaveText(['%50', '%3,13', '−46,88 yp']);
  await expect(meter('Yanıt oranı', 'Seçili B')).toHaveAttribute('aria-valuenow', '3.13');
  await expect(meter('Seçenek: CAD', 'Seçili B')).toHaveAttribute('aria-valuenow', '100');
  await expect(meter('Seçenek: CAM', 'Seçili B')).toHaveAttribute('aria-valuenow', '0');
  expect(await meter('Seçenek: CAM', 'Seçili B').locator('div').evaluate(el => el.style.width)).toBe('0%');
  await page.getByTestId('poll-history-session-' + zeroId).click();
  await expect(cells('Yanıt oranı')).toHaveText(['%50', '—', '—']);
  await expect(cells('CAD')).toHaveText(['3 oy · %75', '0 oy · —', '—']);
  await expect(meter('Yanıt oranı', 'Seçili B')).toHaveCount(0);
  await expect(meter('Seçenek: CAD', 'Seçili B')).toHaveCount(0);
  await expect(pair('Seçenek: CAD').getByRole('group', { name: 'Seçili B', exact: true })).toContainText('—');
  await page.getByTestId('poll-history-session-' + mismatchId).click();
  await expect(comparison.getByRole('alert')).toContainText('karşılaştırma yapılmadı');
  await expect(table).toHaveCount(0);
  await expect(chart).toHaveCount(0);
  await expect(comparisonReport).toHaveCount(0);
  await page.getByTestId('poll-history-session-' + sameRevisionMismatchId).click();
  await expect(page.getByRole('progressbar', { name: 'Other', exact: true })).toBeVisible();
  await expect(comparison.getByRole('alert')).toContainText('karşılaştırma yapılmadı');
  await expect(table).toHaveCount(0);
  await pollSelect.selectOption(otherPollId);
  await expect(comparison).toHaveCount(0);
  await expect(page.getByText('Bu anketin tamamlanmış oturumu yok.')).toBeVisible();
  expect(mutations).toEqual([]);
  expect(errors).toEqual([]);
});
