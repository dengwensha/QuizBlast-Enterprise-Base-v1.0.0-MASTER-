import React, { useEffect, useState } from 'react';
import { getEventAgenda, getEventGame, saveEventAgenda, uploadEventDeck } from '../../services/eventService';

import SlideImage from './SlideImage';
import './event-agenda.css';

const labels = { presentation: 'Sunum', quiz: 'Quiz', break: 'Ara' };

export default function EventAgenda({ token, eventId, onBack }) {
  const [agenda, setAgenda] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  const [preview, setPreview] = useState(null);
  const [page, setPage] = useState(0);
  const [count, setCount] = useState(0);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let active = true;
    getEventAgenda(token, eventId).then(result => {
      if (active) setAgenda(result);
    }).catch(e => {
      if (active) setError(e.message);
    }).finally(() => {
      if (active) setBusy(false);
    });
    return () => { active = false; };
  }, [token, eventId, reload]);

  const steps = agenda?.steps || [];
  const quizSteps = steps.filter(step => step.kind === 'quiz');
  const plannedQuizzes = quizSteps.length > 1 || quizSteps.some(step => step.quiz_id);
  const [quizzes, setQuizzes] = useState(null);
  const [catalogError, setCatalogError] = useState('');
  useEffect(() => {
    if (!plannedQuizzes) return;
    let active = true;
    setQuizzes(null);
    setCatalogError('');
    getEventGame(token, eventId).then(result => {
      if (active) setQuizzes(result.quizzes);
    }).catch(e => {
      if (active) setCatalogError(e.message);
    });
    return () => { active = false; };
  }, [token, eventId, plannedQuizzes, reload]);
  const edit = next => { setAgenda({ ...agenda, steps: next }); setSaved(false); };
  const move = (index, direction) => {
    const next = [...steps];
    [next[index], next[index + direction]] = [next[index + direction], next[index]];
    edit(next);
  };
  const upload = async (index, file) => {
    if (!file || busy) return;
    setBusy(true); setError('');
    try {
      const deck = await uploadEventDeck(token, eventId, file);
      setAgenda(current => ({ ...current,
        steps: current.steps.map((item, i) => i === index ? { ...item, deck_id: deck.id } : item),
        deck_names: { ...current.deck_names, [deck.id.replace(/-/g, '')]: deck.name },
      }));
      setSaved(false);
      // Upload updates the selected file name; preview remains an explicit action.
      setPreview(null); setPage(0); setCount(0);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  };
  const submit = async event => {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError(''); setSaved(false);
    try {
      setAgenda(await saveEventAgenda(token, eventId, { revision: agenda.revision, steps, retention: agenda.retention ?? null }));
      setSaved(true);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  };

  return <main className="qb-events qb-agenda">
    <header className="qb-agenda__header"><div><p className="qb-events__eyebrow qb-agenda__eyebrow">QUIZBLAST EVENT STUDIO</p><h1>Etkinlik Programı</h1><p>Sunum, quiz ve araları etkinlik sırasına göre düzenle.</p></div><button disabled={busy} onClick={onBack}>Etkinliklere Dön</button></header>
    {error && <p role="alert">{error}</p>}
    {error && <button disabled={busy} onClick={() => {
      setBusy(true); setError(''); setSaved(false); setReload(value => value + 1);
    }}>Güncel Programı Yükle</button>}
    {saved && <p role="status">Program kaydedildi.</p>}
    {busy && !agenda && <p role="status">Program yükleniyor…</p>}
    {agenda && <form className="qb-events__panel" onSubmit={submit}>
      <div className="qb-agenda__intro"><p className="qb-agenda__eyebrow">PROGRAM AYARLARI</p><h2>{agenda.title}</h2></div>
      <label>Etkinlik bittikten sonra sunumları saklamak istiyor musunuz?
        <select value={agenda.retention ?? ''} disabled={busy}
          onChange={e => { setAgenda({ ...agenda, retention: e.target.value || null }); setSaved(false); }}>
          <option value="">Henüz karar vermedim</option>
          <option value="keep">Evet, ben silene kadar sakla</option>
          <option value="delete_after_7_days">Hayır, program tamamlandıktan 7 gün sonra sil</option>
        </select>
      </label>
      <p>Tercihiniz programla birlikte kaydedilir. Otomatik silme henüz etkin değil.</p>
      {plannedQuizzes && <p>Canlı başlatmadan önce her quiz adımı için bir quiz seç.</p>}
      {plannedQuizzes && catalogError && <p role="alert">{catalogError}</p>}
      <div className="qb-agenda__section-heading"><h2>Program akışı</h2><span>{steps.length} / 50 adım</span></div>
      {!steps.length && <p className="qb-agenda__empty">Programa bir adım ekle.</p>}
      <ol className="qb-agenda__steps">{steps.map((step, index) => <li key={index} className="qb-agenda__step" data-kind={step.kind}>
        <h3><span className="qb-agenda__number">{index + 1}.</span>{" "}<span className="qb-agenda__kind">{labels[step.kind]}</span></h3>
        <label>{labels[step.kind]} başlığı
          <input required maxLength={160} disabled={busy} value={step.title}
            onChange={e => edit(steps.map((item, i) => i === index ? { ...item, title: e.target.value } : item))} />
        </label>
        {step.kind === 'quiz' && plannedQuizzes && <label>Bu adımın quizi
          <select value={step.quiz_id ?? ''} disabled={busy || !quizzes}
            onChange={e => edit(steps.map((item, i) => i === index
              ? { ...item, quiz_id: e.target.value ? Number(e.target.value) : null } : item))}>
            <option value="">Henüz seçilmedi</option>
            {step.quiz_id && !quizzes?.some(quiz => quiz.id === step.quiz_id) &&
              <option value={step.quiz_id} disabled>{quizzes ? 'Quiz artık erişilebilir değil' : 'Quizler yükleniyor…'}</option>}
            {quizzes?.map(quiz => <option key={quiz.id} value={quiz.id} disabled={!quiz.question_count}>
              {quiz.title} ({quiz.question_count} soru)
            </option>)}
          </select>
        </label>}
        {step.kind === 'break' && <label>Mola süresi
          <select disabled={busy} value={step.break_seconds ?? ''}
            onChange={e => edit(steps.map((item, i) => i === index
              ? { ...item, break_seconds: e.target.value ? Number(e.target.value) : null } : item))}>
            <option value="">Süresiz / manuel</option>
            {[1, 5, 10, 15, 20, 30, 45, 60].map(minutes =>
              <option key={minutes} value={minutes * 60}>{minutes} dakika</option>)}
            {step.break_seconds && ![60, 300, 600, 900, 1200, 1800, 2700, 3600].includes(step.break_seconds) &&
              <option value={step.break_seconds}>{step.break_seconds} saniye</option>}
          </select>
        </label>}
        {step.kind === 'presentation' && <div className="qb-agenda__pdf">
          {step.deck_id && <label>Slayt geçişi
            <select disabled={busy} value={step.slide_seconds ?? ''}
              onChange={e => edit(steps.map((item, i) => i === index
                ? { ...item, slide_seconds: e.target.value ? Number(e.target.value) : null } : item))}>
              <option value="">Elle ilerlet</option>
              {[5, 10, 15, 30, 60].map(seconds => <option key={seconds} value={seconds}>Her {seconds} saniyede</option>)}
            </select>
          </label>}
          {step.deck_id && <p>Seçili sunum: <strong>{agenda.deck_names?.[step.deck_id.replace(/-/g, '')] || 'Dosya adı bulunamadı'}</strong></p>}
          <label>{step.deck_id ? "Sunumu değiştir" : "Sunum yükle (PDF veya PPTX)"}<input type="file" accept="application/pdf,.pdf,.pptx,application/vnd.openxmlformats-officedocument.presentationml.presentation" disabled={busy}
            onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; upload(index, file); }} /></label>
          {step.deck_id && <button type="button" disabled={busy} onClick={() => {
            setPreview(step.deck_id); setPage(0); setCount(0);
          }}>Sunumu Önizle</button>}
        </div>}
        <div className="qb-events__actions qb-agenda__tools">
          <button type="button" aria-label={`${index + 1}. adımı yukarı taşı`} disabled={busy || !index} onClick={() => move(index, -1)}>Yukarı</button>
          <button type="button" aria-label={`${index + 1}. adımı aşağı taşı`} disabled={busy || index === steps.length - 1} onClick={() => move(index, 1)}>Aşağı</button>
          <button type="button" className="qb-agenda__remove" aria-label={`${index + 1}. adımı kaldır`} disabled={busy} onClick={() => edit(steps.filter((_, i) => i !== index))}>Kaldır</button>
        </div>
      </li>)}</ol>
      <div className="qb-events__actions qb-agenda__footer">
        {Object.entries(labels).map(([kind, title]) => <button key={kind} type="button"
          disabled={busy || steps.length >= 50}
          onClick={() => edit([...steps, { kind, title }])}>{title} Ekle</button>)}
        <button type="submit" disabled={busy || steps.some(step => !step.title.trim())}>Programı Kaydet</button>
      </div>
    </form>}
    {preview && <section className="qb-events__panel qb-agenda__preview">
      <h2>Sunum Önizleme</h2>
      <SlideImage key={`${preview}:${page}`} token={token} path={`/${eventId}/decks/${preview}/${page}`} onCount={setCount} />
      <div className="qb-events__actions qb-agenda__tools"><button disabled={!page} onClick={() => setPage(page - 1)}>Önceki Slayt</button>
      <button disabled={page + 1 >= count} onClick={() => setPage(page + 1)}>Sonraki Slayt</button>
      <button onClick={() => setPreview(null)}>Önizlemeyi Kapat</button></div>
    </section>}
  </main>;
}
