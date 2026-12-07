import React, { useEffect, useRef, useState } from 'react';
import { copyEvent, deleteEvent, getEvent, listEvents, saveEvent } from '../../services/eventService';
import EventLive from './EventLive';
import EventSummaryReport from './EventSummaryReport';
import EventAgenda from './EventAgenda';
import EventGameSetup from './EventGameSetup';
import './event-studio.css';

const statusLabels = { running: 'Etkinlik sürüyor', draft: 'Taslak', ready: 'Hazır', lobby: 'Oyuncular bekleniyor', question: 'Oyun sürüyor', result: 'Soru sonucu', leaderboard: 'Sıralama', completed: 'Tamamlandı', closed: 'Oda kapalı' };
const blank = () => ({ title: '', organization: '', scheduled_at: '' });
const localInput = value => {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

export default function EventStudio({ user, initialLiveEvent, onBack, onOpenHost, onOpenDisplay }) {
  const [liveEvent, setLiveEvent] = useState(() => {
    if (initialLiveEvent) return initialLiveEvent;
    const saved = window.history.state?.quizblastLiveEvent;
    return saved?.owner === user.email && /^[a-f0-9]{32}$/i.test(saved.id || '') ? saved.id : null;
  });
  useEffect(() => {
    const state = { ...(window.history.state || {}) };
    if (liveEvent) state.quizblastLiveEvent = { owner: user.email, id: liveEvent };
    else delete state.quizblastLiveEvent;
    window.history.replaceState(state, '', window.location.href);
  }, [liveEvent, user.email]);
  const [agendaEvent, setAgendaEvent] = useState(() => {
    const saved = window.history.state?.quizblastAgendaEvent;
    return !liveEvent && saved?.owner === user.email && /^[a-f0-9]{32}$/i.test(saved.id || '') ? saved.id : null;
  });
  useEffect(() => {
    const state = { ...(window.history.state || {}) };
    if (agendaEvent) state.quizblastAgendaEvent = { owner: user.email, id: agendaEvent };
    else delete state.quizblastAgendaEvent;
    window.history.replaceState(state, '', window.location.href);
  }, [agendaEvent, user.email]);
  const [gameEvent, setGameEvent] = useState(null);
  const [summaryEvent, setSummaryEvent] = useState(null);
  const [gameStep, setGameStep] = useState(null);
  const [items, setItems] = useState([]);
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');
  const [editor, setEditor] = useState(null);
  const [form, setForm] = useState(blank);
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const requestRef = useRef(0);

  const load = async () => {
    const current = ++requestRef.current;
    setLoading(true); setError('');
    try {
      const result = await listEvents(user.token, offset);
      if (current !== requestRef.current) return;
      setItems(result.items); setHasMore(result.has_more);
    } catch (e) { if (current === requestRef.current) setError(e.message); }
    finally { if (current === requestRef.current) setLoading(false); }
  };
  useEffect(() => { load(); return () => { requestRef.current += 1; }; }, [user.token, offset]);

  const open = async id => {
    setFeedback(''); setError('');
    if (!id) { setEditor({}); setForm(blank()); return; }
    setLoading(true);
    try {
      const row = await getEvent(user.token, id);
      setEditor(row);
      setForm({ title: row.title, organization: row.organization || '', scheduled_at: localInput(row.scheduled_at) });
    } catch (e) { setError(e.message); }
    finally { setLoading(false); }
  };
  const submit = async e => {
    e.preventDefault();
    if (savingRef.current) return;
    savingRef.current = true; setSaving(true); setError(''); setFeedback('');
    try {
      const data = { title: form.title.trim(), organization: form.organization.trim() || null,
        scheduled_at: form.scheduled_at ? new Date(form.scheduled_at).toISOString() : null };
      if (editor.id) data.revision = editor.revision;
      await saveEvent(user.token, editor.id, data);
      setEditor(null); setFeedback('Etkinlik taslağı kaydedildi.');
      if (offset) setOffset(0); else await load();
    } catch (e) { setError(e.message); }
    finally { savingRef.current = false; setSaving(false); }
  };
  const duplicate = async id => {
    if (savingRef.current) return;
    savingRef.current = true; setSaving(true); setError(''); setFeedback('');
    try {
      const { event } = await copyEvent(user.token, id);
      setFeedback(`“${event.title}” oluşturuldu.`);
      if (offset) setOffset(0); else await load();
    } catch (e) { setError(e.message); }
    finally { savingRef.current = false; setSaving(false); }
  };
  const remove = async row => {
    if (savingRef.current || !window.confirm(
      `“${row.title}” etkinliği, programı ve yüklenen sunumlarıyla birlikte kalıcı olarak silinsin mi?`
    )) return;
    savingRef.current = true; setSaving(true); setError(''); setFeedback('');
    try {
      await deleteEvent(user.token, row.id, row.revision);
      setFeedback('Etkinlik silindi.');
      if (offset && items.length === 1) setOffset(offset - 20); else await load();
    } catch (e) { setError(e.message); }
    finally { savingRef.current = false; setSaving(false); }
  };
  if (summaryEvent) return <EventSummaryReport token={user.token} eventId={summaryEvent} onBack={()=>{setSummaryEvent(null);load();}} />;
  if (agendaEvent) return <EventAgenda token={user.token} eventId={agendaEvent} onBack={() => { setAgendaEvent(null); load(); }} />;
  if (gameEvent) return <EventGameSetup user={user} eventId={gameEvent} step={gameStep} onBack={() => { setGameEvent(null); setGameStep(null); load(); }} onOpenHost={session => onOpenHost(session, liveEvent)} onOpenDisplay={onOpenDisplay} />;
  if (liveEvent) return <EventLive token={user.token} eventId={liveEvent}
    onBack={() => { setLiveEvent(null); load(); }} onQuiz={step => { setGameStep(step?.quiz_id ? step : null); setGameEvent(liveEvent); }} />;
  return <main className="qb-events qb-events--studio">
    <header className="qb-events__hero"><div><p className="qb-events__eyebrow">QUIZBLAST EVENT STUDIO</p><h1>Etkinliklerim</h1><p>Programını hazırla, sunumlarını ekle ve etkinliğini yönet.</p></div>
      <button onClick={onBack} disabled={saving}>Ana Menü</button></header>
    {error && <p className="qb-events__notice qb-events__notice--error" role="alert">{error}</p>}
    {feedback && <p className="qb-events__notice qb-events__notice--success" role="status">{feedback}</p>}
    {editor ? <form onSubmit={submit} className="qb-events__panel qb-events__editor" aria-busy={saving}>
      <div className="qb-events__editor-header">
        <p className="qb-events__eyebrow">ETKİNLİK BİLGİLERİ</p>
        <h2>{editor.id ? 'Etkinliği Düzenle' : 'Yeni Etkinlik'}</h2>
        <p>Etkinliğinin temel bilgilerini belirle.</p>
      </div>
      <label>Etkinlik başlığı<input required maxLength={160} placeholder="Örn. Kurumsal etkinlik" value={form.title} onChange={e => setForm({ ...form, title: e.target.value })} disabled={saving} /></label>
      <label>Kurum adı (isteğe bağlı)<input maxLength={160} placeholder="Kurum veya ekip adı" value={form.organization} onChange={e => setForm({ ...form, organization: e.target.value })} disabled={saving} /></label>
      <label>Planlanan tarih (isteğe bağlı)<input type="datetime-local" value={form.scheduled_at} onChange={e => setForm({ ...form, scheduled_at: e.target.value })} disabled={saving} /></label>
      <small className="qb-events__editor-note">Tarih, bu cihazın saat dilimine göre gösterilir.</small>
      <div className="qb-events__actions qb-events__editor-actions"><button className="qb-events__save" type="submit" disabled={saving || !form.title.trim()}>{saving ? 'Kaydediliyor…' : 'Kaydet'}</button>
        <button type="button" disabled={saving} onClick={() => { setEditor(null); setError(''); }}>Vazgeç</button>
        {editor.id && <button type="button" disabled={saving} onClick={() => open(editor.id)}>Güncel Kaydı Aç</button>}</div>
    </form> : <>
      <div className="qb-events__toolbar"><div><h2>Etkinlik listesi</h2><p className="qb-events__list-hint">Etkinliklerini planla ve canlı oturumlarını yönet.</p></div><button className="qb-events__create" onClick={() => open()} disabled={loading}><span aria-hidden="true">＋</span>{" "}Etkinlik Oluştur</button></div>
      {loading ? <p role="status">Etkinlikler yükleniyor…</p> : error ? <button onClick={load}>Tekrar Dene</button> : <>
        {!items.length && <div className="qb-events__empty"><span aria-hidden="true" className="qb-events__empty-icon">▦</span><p>Henüz etkinlik taslağı yok.</p><small>Başlamak için Etkinlik Oluştur düğmesini kullan.</small></div>}
        <div className="qb-events__grid">{items.map(row => <article key={row.id} className="qb-events__panel qb-events__card">
          <div className="qb-events__card-top"><span className="qb-events__card-icon" aria-hidden="true">▦</span><span className="qb-events__badge" data-event-status={row.status}>{statusLabels[row.status] || row.status}</span></div><h2>{row.title}</h2><div className="qb-events__metadata">{row.organization && <div><small>Kurum</small><p>{row.organization}</p></div>}
          <div><small>Planlanan tarih</small><p>{row.scheduled_at ? new Date(row.scheduled_at).toLocaleString('tr-TR') : 'Tarih belirlenmedi'}</p></div></div>
          <div className="qb-events__card-actions"><button aria-label={`Quiz ve Oturum: ${row.title}`} onClick={() => setGameEvent(row.id)}>Quiz ve Oturum</button>
          <button className="qb-events__launch" disabled={saving} aria-label={`Canlı Etkinlik: ${row.title}`} onClick={() => setLiveEvent(row.id)}>Canlı Etkinlik</button>
          {['running','completed'].includes(row.status) && <button disabled={saving} aria-label={`Genel Etkinlik Raporu: ${row.title}`} onClick={()=>setSummaryEvent(row.id)}>Genel Etkinlik Raporu</button>}
          <button disabled={saving} aria-label={`Program: ${row.title}`} onClick={() => setAgendaEvent(row.id)}>Program</button>
          <button disabled={saving} aria-label={`Kopyala: ${row.title}`} onClick={() => duplicate(row.id)}>Kopyala</button>
          <button aria-label={`Düzenle: ${row.title}`} onClick={() => open(row.id)}>Düzenle</button>
          {row.can_delete && <button className="qb-events__delete" disabled={saving} onClick={() => remove(row)}
            aria-label={`Etkinliği sil: ${row.title}`}>Sil</button>}</div>
        </article>)}</div>
        <nav aria-label="Etkinlik sayfaları" className="qb-events__actions"><button disabled={!offset} onClick={() => setOffset(offset - 20)}>Önceki</button><button disabled={!hasMore} onClick={() => setOffset(offset + 20)}>Sonraki</button></nav>
      </>}
    </>}
  </main>;
}
