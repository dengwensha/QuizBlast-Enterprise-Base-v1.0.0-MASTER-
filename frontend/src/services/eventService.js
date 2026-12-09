import { API } from './api';

async function request(token, path = '', options = {}) {
  const response = await fetch(`${API}/events${path}`, {
    ...options,
    headers: { Authorization: `Bearer ${token}`, ...(typeof options.body === 'string' ? { 'Content-Type': 'application/json' } : {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const messages = {
      401: 'Oturumunuz sona erdi. Yeniden giriş yapın.',
      404: 'Etkinlik bulunamadı veya erişiminiz yok.',
      413: 'Sunum dosyası yükleme sınırını aşıyor.',
      409: 'Etkinlik başka bir yerde güncellendi. Güncel kaydı yeniden açın.',
      422: 'Başlık ve tarih bilgilerini kontrol edin.',
    };
    const details = {
      slide_remote_inactive: 'Kumanda bağlantısı artık geçerli değil.',
      event_delete_started: 'Programı başlatılmış veya oyun oturumu oluşturulmuş etkinlikler silinemez.',
      event_step_sessions_unavailable: 'Adıma özel quiz oturumunu Canlı Etkinlik ekranından aç.',
      event_step_quiz_required: 'Programı başlatmadan önce her quiz adımı için quiz seç.',
      event_quiz_step_inactive: 'Oturum yalnızca etkin olan quiz adımı için açılabilir.',
      event_program_running: 'Çoklu quiz programı çalışırken program düzenlenemez.',
      event_quiz_step_invalid: 'Quiz adımı bu programa ait değil. Güncel programı yeniden aç.',
      event_converter_unavailable: 'PPTX dönüştürücüye ulaşılamadı. Tekrar deneyin veya PDF yükleyin.',
      event_pptx_invalid: 'PPTX dönüştürülemedi. Statik sunum kullanın (en fazla 10 MB ve 30 slayt).',
      event_pdf_invalid: 'PDF açılamadı veya dosya 10 MB, 30 sayfa ya da görsel boyutu sınırını aşıyor.',
      event_deck_limit: 'Etkinlik başına en fazla 12 sunum yüklenebilir.',
      event_break_duration_invalid: 'Mola süresi yalnızca mola adımlarında kullanılabilir.',
      event_deck_invalid: 'Seçilen dosya bu sunum adımına bağlanamadı.',
      event_agenda_required: 'Önce etkinlik programını kaydet.',
      event_quiz_not_completed: 'Sonraki adıma geçmeden quizi tamamla.',
      event_run_transition_invalid: 'Bu işlem programın mevcut adımında kullanılamıyor.',
      event_program_report_unavailable: 'Bu etkinlik için henüz program başlatılmadı.',
      event_report_unavailable: 'Bu oturum için final raporu bulunamadı.',
      event_report_expired: 'Raporun erişim süresi doldu.',
      event_session_locked: 'Oturum oluşturulduktan sonra quiz değiştirilemez.',
      event_quiz_required: 'Önce bir quiz seçip kaydedin.',
      no_questions: 'Seçilen quizde soru bulunmuyor.',
      quiz_not_found: 'Quiz bulunamadı veya erişiminiz yok.',
    };
    throw new Error(details[data.detail] || messages[response.status] || 'Etkinlik işlemi tamamlanamadı. Tekrar deneyin.');
  }
  return data;
}

export const listEvents = (token, offset = 0) => request(token, `?limit=20&offset=${offset}`);
export const getEvent = (token, id) => request(token, `/${id}`);
export const saveEvent = (token, id, data) => request(token, id ? `/${id}` : '', {
  method: id ? 'PATCH' : 'POST', body: JSON.stringify(data),
});

export const getEventGame = (token, id) => request(token, `/${id}/game`);
export const selectEventQuiz = (token, id, quiz_id, revision) => request(token, `/${id}/quiz`, {
  method: 'PUT', body: JSON.stringify({ quiz_id, revision }),
});
export const createEventSession = (token, id, revision) => request(token, `/${id}/session`, {
  method: 'POST', body: JSON.stringify({ revision }),
});

export const getEventReport = (token, id, stepId) =>
  request(token, stepId ? `/${id}/steps/${stepId}/report` : `/${id}/report`);
export const getEventStepSession = (token, id, stepId) => request(token, `/${id}/steps/${stepId}/session`);
export const createEventStepSession = (token, id, stepId, revision) =>
  request(token, `/${id}/steps/${stepId}/session`, { method: 'POST', body: JSON.stringify({ revision }) });

export const deleteEvent = (token, id, revision) =>
  request(token, `/${id}?revision=${revision}`, { method: 'DELETE' });

export const copyEvent = (token, id) => request(token, `/${id}/copy`, { method: 'POST' });

export const getEventAgenda = (token, id) => request(token, `/${id}/agenda`);
export const saveEventAgenda = (token, id, data) => request(token, `/${id}/agenda`, {
  method: 'PUT', body: JSON.stringify(data),
});

export const getEventLive = (token, id) => request(token, `/${id}/live`);
export const startEventLive = (token, id) => request(token, `/${id}/live`, { method: 'POST' });
export const advanceEventLive = (token, id, data) => request(token, `/${id}/live`, {
  method: 'PUT', body: JSON.stringify(data),
});
export const getEventDisplay = token => request(token, '/display/program/state', { cache: 'no-store' });

export const uploadEventDeck = (token, id, file) => {
  const body = new FormData();
  body.append('file', file);
  return request(token, `/${id}/decks`, { method: 'POST', body });
};

export async function getSlideImage(token, path) {
  const response = await fetch(`${API}/events${path}`, {
    headers: { Authorization: `Bearer ${token}` }, cache: 'no-store',
  });
  if (!response.ok) throw new Error('Slayt yüklenemedi.');
  return { blob: await response.blob(), count: Number(response.headers.get('X-Page-Count')) };
}

export const enableSlideRemote = (token, id, revision) => request(token, `/${id}/slide-remote`, {
  method: 'POST', body: JSON.stringify({ revision }),
});
export const slideRemoteState = (key, id) => request(key, `/${id}/slide-remote/state`, { cache: 'no-store' });
export const moveRemoteSlide = (key, id, action, revision) => request(key, `/${id}/slide-remote/page`, {
  method: 'PUT', body: JSON.stringify({ action, revision }),
});

export const getEventProgramReportRequest = (token, id) => request(token, `/${id}/program-report`, { cache: 'no-store' });
