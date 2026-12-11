import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { randomBytes } from 'node:crypto';
import { test, expect } from '@playwright/test';

const origin = 'http://localhost:5173';
const root = fileURLToPath(new URL('../../', import.meta.url));
function profile(enabled) {
  execFileSync('docker', ['compose', 'up', '-d', '--no-deps', '--no-build', '--force-recreate', 'backend'],
    { cwd: root, env: { ...process.env, QB_POLL_ENABLED: enabled ? '1' : '0' }, timeout: 60000 });
}
async function ready(request, enabled) {
  await expect.poll(async () => {
    try {
      const response = await request.get(origin + '/api/release-features', { timeout: 3000 });
      return response.ok() ? (await response.json()).poll_enabled : null;
    } catch { return null; }
  }, { timeout: 30000 }).toBe(enabled);
}
async function call(request, method, path, data, token, status = 200) {
  const response = await request.fetch(origin + '/api' + path, {
    method, ...(data === undefined ? {} : {data}),
    headers: token ? {Authorization: 'Bearer ' + token} : {},
  });
  expect(response.status(), method + ' ' + path.split('/').slice(0,2).join('/')).toBe(status);
  return response.json();
}

test('SR07-FIX02 real production proxy, closed Poll, Quiz/Event and retained vote', async ({browser, request}) => {
  test.setTimeout(180000);
  const email = 'release-profile-' + randomBytes(8).toString('hex') + '@example.com';
  const password = 'integration-password';
  let hostContext, guestContext;
  try {
    await ready(request, true);
    await call(request,'POST','/auth/register',{email,password},undefined,200);
    const {access_token: token} = await call(request,'POST','/auth/login',{email,password});
    const poll = await call(request,'POST','/polls',{question:'Retained vote?',options:['A','B']},token,201);
    const session = await call(request,'POST','/polls/'+poll.id+'/sessions',undefined,token,201);
    const participant = await call(request,'POST','/poll-invites/'+session.invite+'/join',{join_key:randomBytes(32).toString('base64url')});
    const pollPath = '/poll-sessions/'+session.session_id;
    const vote = await call(request,'POST',pollPath+'/votes',{option_index:1},participant.participant_token);
    await call(request,'POST',pollPath+'/close',undefined,token);
    const before = await call(request,'GET',pollPath+'/me',undefined,participant.participant_token);

    profile(false);
    await ready(request,false);
    for (const [method,path,credential,data] of [
      ['GET','/polls',token], ['POST','/polls',token,{question:'Blocked?',options:['A','B']}],
      ['POST','/polls/import/preview',token,{}], ['POST','/polls/import/commit',token,{}],
      ['GET','/polls/'+poll.id,token], ['POST','/polls/'+poll.id+'/sessions',token],
      ['GET','/poll-invites/'+session.invite], ['POST','/poll-invites/'+session.invite+'/join',undefined,{join_key:randomBytes(32).toString('base64url')}],
      ['GET',pollPath+'/me',participant.participant_token], ['POST',pollPath+'/votes',participant.participant_token,{option_index:0}],
      ['POST',pollPath+'/close',token], ['GET',pollPath+'/results',token], ['GET',pollPath+'/display-results'],
    ]) await call(request,method,path,data,credential,404);

    hostContext = await browser.newContext();
    await hostContext.addInitScript(account => localStorage.setItem('quizblast_user',JSON.stringify(account)),{email,token});
    const host = await hostContext.newPage();
    await host.goto(origin);
    await expect(host.getByRole('navigation',{name:'QuizBlast ana menü'}).getByRole('button')).toHaveCount(6);
    await expect(host.getByRole('button',{name:'Poll Studio'})).toHaveCount(0);
    await expect(host.getByRole('button',{name:'Anketler',exact:true})).toHaveCount(0);
    for (const suffix of ['/?poll-host=1','/?poll='+session.invite,'/#poll-display='+session.session_id+'&key='+'c'.repeat(43)]) {
      await host.goto(origin+suffix);
      await host.reload();
      await expect(host.getByRole('alert')).toHaveText('Anket modülü bu sürümde kullanılamıyor.');
    }
    await host.goto(origin);
    await host.getByRole('button',{name:'Etkinliklerim',exact:true}).click();
    await expect(host.getByRole('heading',{name:'Etkinliklerim',exact:true})).toBeVisible();
    const event = await call(request,'POST','/events',{title:'Release profile event'},token,201);
    await call(request,'PUT','/events/'+event.id+'/agenda',{revision:event.revision,steps:[{kind:'break',title:'Break',break_seconds:60}]},token);
    const run = await call(request,'POST','/events/'+event.id+'/live',undefined,token);
    const opened = await call(request,'PUT','/events/'+event.id+'/live',{action:'open',revision:run.live.revision},token);
    expect(opened.live.break_clock.duration_seconds).toBe(60);
    const display = await hostContext.newPage();
    await display.goto(origin+'/#event-display='+run.display_key);
    await expect(display.getByRole('timer')).toBeVisible();
    await call(request,'PUT','/events/'+event.id+'/live',{action:'complete',revision:opened.live.revision},token);
    await expect(display.getByRole('timer')).toHaveCount(0);

    const quiz = await call(request,'POST','/quizzes',{title:'Release profile quiz'},token);
    await call(request,'POST','/quizzes/'+quiz.id+'/questions',{question:'Release profile question?',options:['Yes','No','Maybe','Later'],correct:0,time:30},token);
    const {room_pin:pin} = await call(request,'POST','/create-room/'+quiz.id,{},token);
    const {instance_id:instanceId} = await call(request,'GET','/room-instance/'+pin);
    await hostContext.close();
    hostContext = await browser.newContext();
    await hostContext.addInitScript(({account,active})=>{
      localStorage.setItem('quizblast_user',JSON.stringify(account));
      localStorage.setItem('quizblast_active_session',JSON.stringify(active));
    },{account:{email,token},active:{pin,who:'HOST',instanceId}});
    const game = await hostContext.newPage();
    await game.goto(origin);
    await expect(game.getByRole('button',{name:'▶ Oyunu Başlat'})).toBeVisible();
    guestContext = await browser.newContext();
    const guest = await guestContext.newPage();
    await guest.goto(origin+'/?pin='+pin);
    await guest.getByPlaceholder('Name').fill('Ada');
    await guest.getByRole('button',{name:'Join',exact:true}).click();
    await expect(game.getByText('👤 Ada',{exact:true})).toBeVisible();
    await game.getByRole('button',{name:'▶ Oyunu Başlat'}).click();
    await expect(guest.getByText('Release profile question?')).toBeVisible();
    await guest.getByRole('button',{name:'Yes'}).click();
    await expect(guest.getByText('✅ Cevabın alındı')).toBeVisible();
    await call(request,'POST','/end-game/'+pin,{},token);
    // Room closure deliberately raises an alert in both active clients.
    // Register listeners before the request, and await dismissal before
    // destroying either browser context (avoids a CDP dialog/close race).
    const dismissRoomClosed = async (page) => {
      const dialog = await page.waitForEvent('dialog', {timeout: 10000});
      const type = dialog.type();
      const message = dialog.message();
      await dialog.dismiss();
      expect(type).toBe('alert');
      expect(message).toBe('Oda kapatıldı.');
    };
    await Promise.all([
      dismissRoomClosed(game),
      dismissRoomClosed(guest),
      call(request,'POST','/close-room/'+pin,{},token),
    ]);
    await guestContext.close(); guestContext = null;
    await hostContext.close(); hostContext = null;

    profile(true);
    await ready(request,true);
    const after = await call(request,'GET',pollPath+'/me',undefined,participant.participant_token);
    expect(after.participant_id).toBe(before.participant_id);
    expect(after.vote).toEqual(vote);
    expect(after.vote).toEqual(before.vote);
    expect(await call(request,'GET','/polls/'+poll.id,undefined,token)).toEqual(poll);
  } finally {
    if (guestContext) await guestContext.close();
    if (hostContext) await hostContext.close();
    // Only the disposable CI stack is recreated; no volumes are removed here.
    profile(true);
    await ready(request,true);
  }
});
