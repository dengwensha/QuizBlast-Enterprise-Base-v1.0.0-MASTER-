import { test, expect } from '@playwright/test';

const base = 'http://localhost:5173';

async function mockHome(page) {
  await page.addInitScript(() => {
    const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem('quizblast_user', JSON.stringify({
      email: 'long-home-acceptance-address@example.test', token: 'test.' + payload + '.test',
    }));
  });
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== 'GET') return route.fulfill({ status: 405, json: {} });
    if (path === '/api/release-features') return route.fulfill({ json: { poll_enabled: true } });
    if (path === '/api/events' || path === '/api/polls') return route.fulfill({ json: { items: [], has_more: false } });
    return route.fulfill({ json: [] });
  });
}

for (const width of [320, 390, 768, 1440]) {
  test('home fidelity: no horizontal overflow at ' + width + 'px', async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await mockHome(page);
    await page.goto(base);
    const home = page.locator('main.qb-home');
    await expect(home).toBeVisible();
    await expect(home.getByRole('heading', { name: 'QuizBlast Enterprise' })).toBeVisible();
    const menu = home.getByRole('navigation', { name: 'QuizBlast ana menü' });
    await expect(menu.getByRole('button')).toHaveCount(7);
    await expect(menu.locator('svg')).toHaveCount(7);
    await expect(home.locator('.qb-home__benefits > div')).toHaveCount(4);
    const layout = await home.evaluate(el => {
      const viewport = document.documentElement.clientWidth;
      const controls = [...el.querySelectorAll('button')];
      return {
        pageWidth: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth),
        viewport,
        controlsFit: controls.every(control => {
          const box = control.getBoundingClientRect();
          return box.left >= -1 && box.right <= viewport + 1 && box.height >= 44;
        }),
      };
    });
    expect(layout.pageWidth).toBeLessThanOrEqual(layout.viewport + 1);
    expect(layout.controlsFit).toBe(true);
  });
}

const destinations = [
  ['Host Game', /Host Dashboard/],
  ['Poll Studio', /Canlı anket yönetimi/],
  ['Etkinliklerim', /Etkinliklerim/],
  ['Join Game', /^Join Game$/],
  ['Display Screen', /Display Screen/],
  ['Admin Panel', /Admin Quiz Builder/],
  ['Hazır Soru Setleri', /Hazır Quizler/],
];

for (const [name, heading] of destinations) {
  test('home fidelity: module navigation ' + name, async ({ page }) => {
    await mockHome(page);
    await page.goto(base);
    await page.getByRole('navigation', { name: 'QuizBlast ana menü' })
      .getByRole('button', { name }).click();
    await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible();
    await expect(page.locator('main.qb-home')).toHaveCount(0);
    if (name === 'Poll Studio') await page.getByRole('link', { name: /^Ana menü$/i }).click();
    else await page.getByRole('button', { name: /Ana Menü/i }).click();
    await expect(page.getByRole('navigation', { name: 'QuizBlast ana menü' })).toBeVisible();
  });
}

for (const [name, heading] of [['Hemen Başlat', /Host Dashboard/], ['Etkinlik Oluştur', /Etkinliklerim/]]) {
  test('home fidelity: hero shortcut ' + name, async ({ page }) => {
    await mockHome(page);
    await page.goto(base);
    await page.locator('.qb-home__hero-actions').getByRole('button', { name }).click();
    await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible();
    await expect(page.locator('main.qb-home')).toHaveCount(0);
  });
}

for (const width of [320, 390, 768]) {
  test('player entry fidelity: guest form at ' + width + 'px', async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(base);
    await page.getByRole('button', { name: '🎮 PIN ile Üyeliksiz Katıl' }).click();
    await expect(page.getByRole('heading', { name: 'Join Game' })).toBeVisible();
    const pin = page.getByPlaceholder('Room PIN');
    const name = page.getByPlaceholder('Name');
    const join = page.getByRole('button', { name: 'Join', exact: true });
    await expect(join).toBeDisabled();
    await pin.fill('123456');
    await expect(join).toBeDisabled();
    await name.fill('Test Player');
    await expect(join).toBeEnabled();
    await name.fill('   ');
    await expect(join).toBeDisabled();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1)).toBe(true);
    expect(await page.evaluate(() => localStorage.getItem('quizblast_user'))).toBeNull();
    await page.getByRole('button', { name: 'Ana Menü' }).click();
    await expect(page.getByPlaceholder('E-posta')).toBeVisible();
  });
}


test('R03-E01C host report history shows complete persisted ranking', async ({page})=>{
  await mockHome(page);
  const report={id:'a'.repeat(32),instance_id:'b'.repeat(32),pin:'123456',quiz_id:7,quiz_title:'Archived Quiz',completed_at:'2026-12-08T00:00:00Z',expires_at:'2026-12-23T00:00:00Z',participant_count:12};
  const ranking=Array.from({length:12},(_,i)=>({name:'Contestant '+(i+1),score:1200-i*100}));
  await page.route('**/api/host/quiz-reports?*',route=>route.fulfill({json:{items:[report],next_offset:null}}));
  await page.route('**/api/host/quiz-reports/'+report.id,route=>route.fulfill({json:{...report,ranking}}));
  await page.goto(base);
  await page.getByRole('button',{name:'Host Game'}).click();
  await page.getByRole('button',{name:'Raporları Gör'}).click();
  await expect(page.getByRole('heading',{name:'Geçmiş Yarışma Raporları'})).toBeVisible();
  await page.getByRole('button',{name:'Raporu Aç'}).click();
  await expect(page.getByRole('region',{name:'Tam sonuç raporu'}).locator('tbody tr')).toHaveCount(12);
  await expect(page.getByRole('cell',{name:'Contestant 12',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Geri Dön'}).click();
  await expect(page.getByRole('heading',{name:/Host Dashboard/})).toBeVisible();
});


for (const sameOwner of [false, true]) {
  test('R03-F01 expired Host session login '+(sameOwner?'same owner':'different owner'), async ({page})=>{
    const pin='654321', instanceId='e'.repeat(32);
    const email=sameOwner?'old@example.test':'new@example.test';
    await page.addInitScript(({pin,instanceId})=>{
      const expired=btoa(JSON.stringify({exp:Math.floor(Date.now()/1000)-60}));
      localStorage.setItem('quizblast_user',JSON.stringify({email:'old@example.test',token:'test.'+expired+'.test'}));
      const saved=JSON.stringify({who:'HOST',pin,instanceId});
      sessionStorage.setItem('quizblast_active_session',saved);
      localStorage.setItem('quizblast_active_session',saved);
    },{pin,instanceId});
    const requests=[], dialogs=[];
    page.on('dialog',async dialog=>{dialogs.push(dialog.message());await dialog.dismiss();});
    await page.route('**/api/**',route=>{
      const path=new URL(route.request().url()).pathname;
      requests.push({path,method:route.request().method()});
      if(path.endsWith('/auth/login')){
        return route.fulfill({json:{email,access_token:'test.'+btoa(JSON.stringify({exp:Math.floor(Date.now()/1000)+3600}))+'.test'}});
      }
      if(path.includes('/room-instance/')) return route.fulfill({json:{instance_id:instanceId}});
      return route.fulfill({json:[]});
    });
    await page.routeWebSocket('**/ws/**',ws=>{
      ws.send(JSON.stringify({type:'players',players:['HOST','Ada']}));
    });
    await page.goto(base);
    await page.getByPlaceholder('E-posta').fill(email);
    await page.getByPlaceholder('Şifre').fill('test-password');
    await page.getByRole('button',{name:'Giriş Yap',exact:true}).click();
    if(sameOwner){
      await expect(page.getByRole('heading',{name:'PIN: '+pin})).toBeVisible();
      expect(requests.some(r=>r.path.includes('/room-instance/'))).toBe(true);
    }else{
      await expect(page.getByRole('heading',{name:/Host Dashboard|QuizBlast Enterprise/}).first()).toBeVisible();
      expect(await page.evaluate(()=>[sessionStorage.getItem('quizblast_active_session'),localStorage.getItem('quizblast_active_session')])).toEqual([null,null]);
      expect(requests.some(r=>r.path.includes('/room-instance/'))).toBe(false);
    }
    expect(dialogs).toEqual([]);
    expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('quizblast_user')).email)).toBe(email);
    expect(requests.filter(r=>r.method!=='GET').map(r=>r.path)).toEqual(['/api/auth/login']);
  });
}

 test('G09-F06 disabled profile hides Poll and blocks every direct entry', async ({ page }) => {
  await mockHome(page);
  await page.route('**/api/release-features', route => route.fulfill({json:{poll_enabled:false}}));
  await page.goto(base);
  await expect(page.getByRole('navigation', {name:'QuizBlast ana menü'}).getByRole('button')).toHaveCount(6);
  await expect(page.getByRole('button', {name:'Poll Studio'})).toHaveCount(0);
  await expect(page.getByRole('button', {name:'Anketler',exact:true})).toHaveCount(0);
  await expect(page.getByRole('button', {name:'Host Game'})).toBeVisible();
  await expect(page.getByRole('button', {name:'Etkinliklerim'})).toBeVisible();
  for (const suffix of ['/?poll-host=1','/?poll='+'a'.repeat(43),'/#poll-display='+'b'.repeat(32)+'&key='+'c'.repeat(43)]) {
    await page.goto(base+suffix);
    await page.reload();
    await expect(page.getByRole('alert')).toHaveText('Anket modülü bu sürümde kullanılamıyor.');
  }
});
