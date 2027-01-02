import React, { useCallback, useEffect, useRef, useState } from 'react';
import { QRCodeCanvas } from 'qrcode.react';
import { API, APP_URL } from '../../services/api';
import { useAuth } from '../../hooks/useAuth';
import PollExcelImport from './PollExcelImport';
import PollHistory from './PollHistory';
import PollResultSummary from './PollResultSummary';
import './poll-host.css';

async function request(path, token, method = 'GET', body, signal) {
  const response = await fetch(API + path, {
    method, signal,
    headers: { Authorization: 'Bearer ' + token, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === 'string' ? data.detail : 'request_failed');
    error.status = response.status;
    throw error;
  }
  return data;
}
const describe = error => ({
  invalid_authentication_credentials: 'Oturum geçersiz. Yeniden giriş yapın.',
  poll_session_not_found: 'Anket oturumu bulunamadı veya erişim yetkiniz yok.',
  poll_session_closed: 'Anket daha önce kapatılmış.',
}[error?.message] || 'İşlem başarısız oldu. Bağlantınızı kontrol edip tekrar deneyin.');

// Advisory client checks; PollCreate remains the authoritative validator.
function validateDraft(question, optionText) {
  const normalizedQuestion = question.trim();
  const options = optionText.split('\n').map(value => value.trim()).filter(Boolean);
  let error = '';
  if (!normalizedQuestion || Array.from(normalizedQuestion).length > 500)
    error = 'Soru 1–500 karakter olmalıdır.';
  else if (options.length < 2 || options.length > 6)
    error = '2–6 seçenek girin.';
  else if (options.some(value => Array.from(value).length > 160))
    error = 'Her seçenek en fazla 160 karakter olmalıdır.';
  else if (new Set(options.map(value => value.toLowerCase())).size !== options.length)
    error = 'Seçenekler birbirinden farklı olmalıdır.';
  return { question: normalizedQuestion, options, error };
}

function PollPreview({ title, question, options }) {
  return <section className="qb-poll-host__preview" aria-label={title}>
    <h4>{title}</h4>
    <p>{question}</p>
    <ol>{options.map((option, index) => <li key={index}>{option}</li>)}</ol>
  </section>;
}

function CopyLink({ value, label, buttonLabel }) {
  const field = useRef(null);
  const [feedback, setFeedback] = useState('');
  useEffect(() => { setFeedback(''); }, [value]);
  async function copy() {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(value);
      setFeedback('Bağlantı kopyalandı.');
    } catch {
      field.current?.focus();
      field.current?.select();
      setFeedback('Otomatik kopyalanamadı. Seçili bağlantıyı elle kopyalayın.');
    }
  }
  return <>
    <label>{label} <input ref={field} value={value} readOnly aria-label={label}
      onFocus={event => event.target.select()} /></label>
    <button type="button" onClick={copy}>{buttonLabel}</button>
    <p role="status" aria-live="polite">{feedback}</p>
  </>;
}

export default function PollHost() {
  const { user } = useAuth();
  const [polls, setPolls] = useState([]);
  const [selectedId, setSelectedId] = useState('');
  const [question, setQuestion] = useState('');
  const [optionText, setOptionText] = useState('Evet\nHayır');
  const [session, setSession] = useState(null);
  const [results, setResults] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadedToken, setLoadedToken] = useState(null);
  const [view, setView] = useState('live');
  const pollingRef = useRef(null);
  const scopeRef = useRef(null);
  const ownerRef = useRef(user?.token);
  ownerRef.current = user?.token;
  const busyRef = useRef(false);
  const key = user?.email ? 'qb_poll_host_' + user.email : null;

  const selectSession = useCallback(next => {
    if (ownerRef.current !== user?.token) return;
    pollingRef.current?.abort();
    pollingRef.current = null;
    scopeRef.current = next ? { id: next.session_id, token: user?.token } : null;
    setSession(next); setResults(null);
  }, [user?.token]);

  const refresh = useCallback(async (sessionId, silent = false, force = false) => {
    const scope = scopeRef.current;
    if (!user?.token || !sessionId || ownerRef.current !== user.token || scope?.id !== sessionId || scope.token !== user.token) return;
    if (pollingRef.current && !force) return;
    pollingRef.current?.abort();
    const controller = new AbortController();
    pollingRef.current = controller;
    const isCurrent = () => !controller.signal.aborted && scopeRef.current === scope
      && ownerRef.current === user.token && pollingRef.current === controller;
    try {
      const next = await request('/poll-sessions/' + sessionId + '/results', user.token, 'GET', undefined, controller.signal);
      if (!isCurrent()) return;
      if (next.session_id !== sessionId) throw new Error('request_failed');
      setResults(next);
      setSession(previous => previous?.session_id === sessionId
        ? { ...previous, status: next.status } : previous);
      if (!silent) setError('');
    } catch (reason) {
      if (isCurrent()) setError(describe(reason));
    } finally {
      if (pollingRef.current === controller) pollingRef.current = null;
    }
  }, [user?.token]);

  useEffect(() => {
    selectSession(null); setPolls([]); setSelectedId(''); setError(''); setView('live');
    if (!user?.token) { setLoading(false); return; }
    setLoading(true);
    let cancelled = false;
    async function bootstrap() {
      try {
        const list = await request('/polls?limit=50', user.token);
        if (cancelled) return;
        setPolls(list.items);
        setSelectedId(list.items[0]?.id || '');
        const saved = key ? JSON.parse(localStorage.getItem(key) || 'null') : null;
        if (saved?.session_id && /^[a-f0-9]{32}$/.test(saved.session_id)) {
          selectSession(saved);
          await refresh(saved.session_id);
        }
      } catch (reason) {
        if (!cancelled) setError(describe(reason));
      } finally {
        if (!cancelled && ownerRef.current === user.token) { setLoadedToken(user.token); setLoading(false); }
      }
    }
    bootstrap();
    return () => { cancelled = true; pollingRef.current?.abort(); pollingRef.current = null; scopeRef.current = null; };
  }, [user?.token, key, refresh, selectSession]);

  useEffect(() => {
    if (!session?.session_id || !user?.token || session.status === 'closed') return;
    const timer = window.setInterval(() => {
      if (!document.hidden) refresh(session.session_id, true);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [session?.session_id, session?.status, user?.token, refresh]);

  async function action(work) {
    if (!user?.token || busyRef.current) return;
    busyRef.current = true; setBusy(true); setError('');
    try { await work(); } catch (reason) { if (ownerRef.current === user.token) setError(describe(reason)); }
    finally { busyRef.current = false; setBusy(false); }
  }
  async function createPoll(event) {
    event.preventDefault();
    const draft = validateDraft(question, optionText);
    if (draft.error) return;
    await action(async () => {
      const poll = await request('/polls', user.token, 'POST', { question: draft.question, options: draft.options });
      if (ownerRef.current !== user.token) return;
      setPolls(previous => [poll, ...previous]); setSelectedId(poll.id);
      setQuestion('');
    });
  }
  async function reloadPolls() {
    const listing = await request('/polls?limit=50', user.token);
    if (ownerRef.current !== user.token) return;
    setPolls(listing.items);
    setSelectedId(listing.items[0]?.id || '');
  }
  async function openSession() {
    if (!selectedId) return;
    await action(async () => {
      const created = await request('/polls/' + selectedId + '/sessions', user.token, 'POST');
      if (ownerRef.current !== user.token) return;
      const saved = { ...created, poll_id: selectedId };
      if (key) localStorage.setItem(key, JSON.stringify(saved));
      selectSession(saved);
      await refresh(created.session_id);
    });
  }
  async function closeSession() {
    if (!session?.session_id || !window.confirm('Anket kapatılsın mı? Yeni oylar kabul edilmeyecek.')) return;
    await action(async () => {
      await request('/poll-sessions/' + session.session_id + '/close', user.token, 'POST');
      if (ownerRef.current !== user.token || scopeRef.current?.id !== session.session_id) return;
      setSession(previous => previous?.session_id === session.session_id ? { ...previous, status: 'closed' } : previous);
      await refresh(session.session_id, false, true);
    });
  }
  function clearSession() {
    if (key) localStorage.removeItem(key);
    selectSession(null); setError('');
  }
  const draft = validateDraft(question, optionText);
  const selectedPoll = polls.find(poll => poll.id === selectedId);
  const link = session?.invite ? APP_URL + '/?poll=' + encodeURIComponent(session.invite) : '';
  const displayLink = session?.display_key ? APP_URL + '/#poll-display=' + encodeURIComponent(session.session_id) + '&key=' + encodeURIComponent(session.display_key) : '';
  if (!user) return <main className="qb-poll-host"><section className="qb-poll-host__panel">
    <h1>Poll Studio</h1><p>Host işlemleri için hesabınızla giriş yapmalısınız.</p>
    <a href="/">Giriş ekranına dön</a>
  </section></main>;

  return <main className="qb-poll-host"><div className="qb-poll-host__layout">
    <header className="qb-poll-host__header">
      <div><small>QuizBlast · Poll Studio</small><h1>Canlı anket yönetimi</h1></div>
      <a href="/">Ana menü</a>
    </header>
    <nav className="qb-poll-host__views" aria-label="Poll Studio aşamaları">
      <button type="button" aria-pressed={view === 'live'} onClick={() => setView('live')}>Anket oluşturma ve yayın</button>
      <button type="button" aria-pressed={view === 'history'} onClick={() => setView('history')}>Sonuç değerlendirme</button>
    </nav>
    {view === 'history' ? <PollHistory key={user.token} token={user.token} /> : <>
    {error && <p role="alert" className="qb-poll-host__error">{error}</p>}
    {loading || loadedToken !== user.token ? <p role="status">Anketler yükleniyor…</p> : <div className="qb-poll-host__columns">
      <section className="qb-poll-host__panel">
        <h2>Anket başlat</h2>
        <label>Hazır anket
          <select value={selectedId} onChange={e => setSelectedId(e.target.value)}>
            <option value="">Anket seçin</option>
            {polls.map(p => <option key={p.id} value={p.id}>{p.question}</option>)}
          </select>
        </label>
        {selectedPoll && Array.isArray(selectedPoll.options) && <PollPreview title="Yayın öncesi önizleme"
          question={selectedPoll.question} options={selectedPoll.options} />}
        <button type="button" disabled={!selectedId || busy || session?.status === 'open'}
          onClick={openSession}>Yeni anket oturumu aç</button>
        <form onSubmit={createPoll}>
          <h3>Yeni anket oluştur</h3>
          <label>Soru
            <input value={question} maxLength={500} onChange={e => setQuestion(e.target.value)} required />
          </label>
          <label>Seçenekler (her satıra bir seçenek, 2–6)
            <textarea rows={5} value={optionText} onChange={e => setOptionText(e.target.value)} required />
          </label>
          <p className="qb-poll-host__hint" aria-live="polite">
            {draft.options.length} seçenek · Her seçenek en fazla 160 karakter
          </p>
          {question.trim() && draft.error && <p className="qb-poll-host__error" role="status">{draft.error}</p>}
          {!draft.error && <PollPreview title="Taslak önizleme" question={draft.question} options={draft.options} />}
          <button disabled={busy || Boolean(draft.error)} type="submit">Anketi kaydet</button>
        </form>
        <PollExcelImport token={user.token} onImported={reloadPolls} />
      </section>
      <section className="qb-poll-host__panel" aria-label="Canlı anket sonuçları">
        <div className="qb-poll-host__row">
          <h2>Canlı sonuçlar</h2>
          <span className="qb-poll-host__state">{results?.status === 'closed' ? 'Kapalı' : session ? 'Açık' : 'Oturum yok'}</span>
        </div>
        {!session ? <p>Başlamak için bir anket oturumu açın.</p> : <>
          {link && <div className="qb-poll-host__invite">
            <div className="qb-poll-host__qr">
              <QRCodeCanvas value={link} size={220} includeMargin
                role="img" aria-label="Ankete katılım QR kodu" />
              <p>Telefon kameranızla QR kodunu okutun.</p>
            </div>
            {(new URL(link).hostname === 'localhost' || new URL(link).hostname === '127.0.0.1')
              && <p role="status" className="qb-poll-host__hint">
                Bağlantı localhost kullanıyor. Telefonlar için erişilebilir bir ağ adresi
                üzerinden Host ekranını açın veya VITE_PUBLIC_APP_URL yapılandırın.
              </p>}
            <CopyLink key={link} value={link} label="Katılım bağlantısı" buttonLabel="Bağlantıyı kopyala" />
            <a href={link} target="_blank" rel="noopener noreferrer">Katılım bağlantısını aç</a>
            {displayLink && <div className="qb-poll-host__display-link">
              <CopyLink key={displayLink} value={displayLink} label="Display bağlantısı" buttonLabel="Display bağlantısını kopyala" />
              <a href={displayLink} target="_blank" rel="noreferrer">Display aç</a>
            </div>}
          </div>}
          {results ? <PollResultSummary result={results} /> : <p role="status">Sonuçlar alınıyor…</p>}
          <div className="qb-poll-host__actions">
            <button type="button" onClick={() => refresh(session.session_id)} disabled={busy}>Yenile</button>
            {session.status !== 'closed'
              ? <button type="button" disabled={busy} onClick={closeSession}>Anketi kapat</button>
              : <button type="button" onClick={clearSession}>Yeni oturuma geç</button>}
          </div>
        </>}
      </section>
    </div>}
    </>}
  </div></main>;
}
