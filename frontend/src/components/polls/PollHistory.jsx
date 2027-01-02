import React, { useEffect, useRef, useState } from 'react';
import { API } from '../../services/api';
import PollResultSummary from './PollResultSummary';

const PAGE_SIZE = 20;
const SESSION_ID = /^[a-f0-9]{32}$/;

// State is bound to both request and credential, so a response from the
// previous selection cannot render even before React executes effect cleanup.
function useScopedGet(token, path) {
  const [state, setState] = useState(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!token || !path) return;
    const controller = new AbortController();
    let cancelled = false;
    async function fetchData() {
      try {
        const response = await fetch(API + path, {
          headers: { Authorization: 'Bearer ' + token },
          cache: 'no-store', signal: controller.signal,
        });
        if (!response.ok) throw new Error('request_failed');
        const data = await response.json();
        if (!cancelled) setState({ token, path, revision, data });
      } catch {
        if (!cancelled && !controller.signal.aborted)
          setState({ token, path, revision, error: 'Sonuçlar alınamadı. Tekrar deneyin.' });
      }
    }
    fetchData();
    return () => { cancelled = true; controller.abort(); };
  }, [token, path, revision]);
  const current = path && state?.path === path && state.token === token && state.revision === revision ? state : null;
  return { data: current?.data, error: current?.error, loading: Boolean(path && !current),
    retry: () => setRevision(value => value + 1) };
}

function Pager({ offset, hasMore, onChange, label }) {
  return <div className="qb-poll-host__actions" role="group" aria-label={label}>
    <button type="button" disabled={offset === 0} onClick={() => onChange(offset - PAGE_SIZE)}>Önceki</button>
    <button type="button" disabled={!hasMore} onClick={() => onChange(offset + PAGE_SIZE)}>Sonraki</button>
  </div>;
}

function RequestStatus({ request }) {
  if (request.loading) return <p role="status">Yükleniyor…</p>;
  if (request.error) return <>
    <p role="alert">{request.error}</p>
    <button type="button" onClick={request.retry}>Tekrar dene</button>
  </>;
  return null;
}

function dateLabel(value) {
  const date = new Date(value);
  return value && !Number.isNaN(date.getTime())
    ? new Intl.DateTimeFormat('tr-TR', { dateStyle: 'short', timeStyle: 'short' }).format(date)
    : 'Tarih bilgisi yok';
}

const numberLabel = new Intl.NumberFormat('tr-TR', { maximumFractionDigits: 2 });
// Exact ratios with half-away-from-zero rounding, matching comparison reports.
function roundedPercent(numerator, denominator) {
  if (denominator === 0n) return null;
  const magnitude = numerator < 0n ? -numerator : numerator;
  const rounded = (magnitude * 20000n + denominator) / (2n * denominator);
  return Number(numerator < 0n ? -rounded : rounded) / 100;
}
const rate = (part, total) => roundedPercent(BigInt(part), BigInt(total));
function rateDifference(aPart, aTotal, bPart, bTotal) {
  const aDen = BigInt(aTotal), bDen = BigInt(bTotal);
  return roundedPercent(BigInt(bPart) * aDen - BigInt(aPart) * bDen, aDen * bDen);
}
const percentLabel = value => value === null ? '—' : '%' + numberLabel.format(value);
function signedLabel(value, suffix = '') {
  if (value === null) return '—';
  const rounded = Math.abs(value);
  return (rounded === 0 ? '' : value > 0 ? '+' : '−') + numberLabel.format(rounded) + suffix;
}

// Do not compare inconsistent counts, mismatched definitions or open sessions.
function comparableAggregate(result) {
  return result?.status === 'closed' && Number.isInteger(result.definition_revision)
    && typeof result.question === 'string'
    && Number.isSafeInteger(result.total_votes) && result.total_votes >= 0
    && Number.isSafeInteger(result.registered_participants)
    && result.registered_participants >= result.total_votes
    && Array.isArray(result.options) && result.options.length >= 2 && result.options.length <= 6
    && result.options.every((option, index) => option.index === index && typeof option.label === 'string'
      && Number.isSafeInteger(option.votes) && option.votes >= 0 && option.votes <= result.total_votes)
    && result.options.reduce((sum, option) => sum + option.votes, 0) === result.total_votes;
}
function sameDefinition(a, b) {
  return a.definition_revision === b.definition_revision && a.question === b.question
    && a.options.length === b.options.length
    && a.options.every((option, index) => option.index === b.options[index].index && option.label === b.options[index].label);
}
function sessionLabel(session) {
  return dateLabel(session.created_at) + ' · ' + session.session_id.slice(-8);
}

function ComparisonBar({ series, value }) {
  const label = series === 'a' ? 'Referans A' : 'Seçili B';
  // The aggregate validator excludes inconsistent numerators; clamp only
  // possible floating-point boundary noise before drawing the 0–100 scale.
  const bounded = value === null ? null : Math.min(100, Math.max(0, value));
  return <div className="qb-poll-history__chart-line" role="group" aria-label={label}>
    <span className="qb-poll-history__chart-series">{label}</span>
    {bounded === null
      ? <div className="qb-poll-history__chart-track qb-poll-history__chart-track--missing" aria-hidden="true" />
      : <div className="qb-poll-history__chart-track" role="meter" aria-label={label}
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={bounded} aria-valuetext={percentLabel(bounded)}>
        <div className={'qb-poll-history__chart-fill qb-poll-history__chart-fill--' + series}
          style={{ width: bounded + '%' }} />
      </div>}
    <strong>{percentLabel(bounded)}</strong>
  </div>;
}
function ComparisonPair({ label, groupLabel, a, b }) {
  return <div className="qb-poll-history__chart-pair" role="group" aria-label={groupLabel}>
    <h5>{label}</h5>
    <ComparisonBar series="a" value={a} />
    <ComparisonBar series="b" value={b} />
  </div>;
}
function ComparisonChart({ a, b, responseA, responseB }) {
  return <section className="qb-poll-history__chart" aria-label="Karşılaştırma grafikleri">
    <h4>Karşılaştırma grafikleri</h4>
    <div className="qb-poll-history__chart-scale" aria-hidden="true"><span>%0</span><span>%50</span><span>%100</span></div>
    <ComparisonPair label="Yanıt oranı" groupLabel="Yanıt oranı" a={responseA} b={responseB} />
    <h4>Seçenek dağılımı</h4>
    {a.options.map((option, index) => <ComparisonPair key={option.index} label={option.label}
      groupLabel={'Seçenek: ' + option.label} a={rate(option.votes, a.total_votes)}
      b={rate(b.options[index].votes, b.total_votes)} />)}
  </section>;
}

function SessionComparison({ baseline, current, onClear, token }) {
  const a = baseline.result;
  const b = current?.result;
  const sameSession = b?.session_id === a.session_id;
  const compatible = b && !sameSession && comparableAggregate(b) && sameDefinition(a, b);
  const responseA = rate(a.total_votes, a.registered_participants);
  const responseB = compatible ? rate(b.total_votes, b.registered_participants) : null;
  return <section className="qb-poll-history__comparison" aria-label="Oturum karşılaştırması">
    <h3>Oturum karşılaştırması</h3>
    <p>Referans A: {sessionLabel(baseline.session)} · Sürüm {a.definition_revision}</p>
    <button type="button" onClick={onClear}>Referansı temizle</button>
    {!b || sameSession ? <p>Karşılaştırmak için aynı anketin başka bir tamamlanmış oturumunu seçin.</p>
      : !compatible ? <p role="alert">Oturumların sürümü, soru/seçenek içeriği veya oy verileri uyuşmuyor; karşılaştırma yapılmadı.</p>
      : <>
        <p>Seçili B: {sessionLabel(current.session)} · Sürüm {b.definition_revision}</p>
        <p className="qb-poll-host__hint">Fark = B − A. yp: yüzde puan. Seçenek yüzdeleri geçerli oylar üzerinden, yanıt oranı kayıtlı katılımcılar üzerinden hesaplanır. Payda sıfırsa oran gösterilmez.</p>
        <PollExport key={a.session_id + ':' + b.session_id} token={token} sessionId={a.session_id} compareTo={b.session_id} />
        <ComparisonChart a={a} b={b} responseA={responseA} responseB={responseB} />
        <div className="qb-poll-history__table-wrap">
          <table>
            <caption>İki tamamlanmış oturumun sonuçları</caption>
            <thead><tr><th scope="col">Ölçüm</th><th scope="col">Referans A</th><th scope="col">Seçili B</th><th scope="col">Fark (B − A)</th></tr></thead>
            <tbody>
              <tr><th scope="row">Geçerli oy</th><td>{a.total_votes}</td><td>{b.total_votes}</td><td>{signedLabel(b.total_votes - a.total_votes)}</td></tr>
              <tr><th scope="row">Kayıtlı katılımcı</th><td>{a.registered_participants}</td><td>{b.registered_participants}</td><td>{signedLabel(b.registered_participants - a.registered_participants)}</td></tr>
              <tr><th scope="row">Yanıt oranı</th><td>{percentLabel(responseA)}</td><td>{percentLabel(responseB)}</td><td>{signedLabel(rateDifference(a.total_votes, a.registered_participants, b.total_votes, b.registered_participants), ' yp')}</td></tr>
              {a.options.map((option, index) => {
                const other = b.options[index];
                const shareA = rate(option.votes, a.total_votes);
                const shareB = rate(other.votes, b.total_votes);
                return <tr key={option.index}><th scope="row">{option.label}</th>
                  <td>{option.votes} oy · {percentLabel(shareA)}</td>
                  <td>{other.votes} oy · {percentLabel(shareB)}</td>
                  <td>{signedLabel(rateDifference(option.votes, a.total_votes, other.votes, b.total_votes), ' yp')}</td></tr>;
              })}
            </tbody>
          </table>
        </div>
      </>}
  </section>;
}

function PollExport({ token, sessionId, compareTo = '' }) {
  const active = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [feedback, setFeedback] = useState('');
  useEffect(() => () => { active.current?.abort(); active.current = null; }, []);
  async function download(format) {
    if (!token || !SESSION_ID.test(sessionId) || active.current
      || (compareTo && (!SESSION_ID.test(compareTo) || compareTo === sessionId))) return;
    const controller = new AbortController();
    active.current = controller;
    const isCurrent = () => active.current === controller && !controller.signal.aborted;
    setBusy(true); setError(''); setFeedback('');
    try {
      const path = '/poll-sessions/' + sessionId + '/export?format=' + format
        + (compareTo ? '&compare_to=' + encodeURIComponent(compareTo) : '');
      const response = await fetch(API + path, {
        headers: { Authorization: 'Bearer ' + token }, cache: 'no-store', signal: controller.signal,
      });
      const media = format === 'xlsx' ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' : 'text/csv';
      if (!response.ok || response.headers.get('content-type')?.split(';')[0].trim() !== media)
        throw new Error('export_failed');
      const blob = await response.blob();
      if (!isCurrent()) return;
      const url = URL.createObjectURL(blob);
      try {
        const link = document.createElement('a');
        link.href = url;
        link.download = compareTo
          ? 'quizblast-poll-comparison-' + sessionId + '-' + compareTo + '.' + format
          : 'quizblast-poll-' + sessionId + '.' + format;
        document.body.appendChild(link);
        try { link.click(); } finally { link.remove(); }
        setFeedback('İndirme başlatıldı.');
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch {
      if (isCurrent()) setError('Rapor indirilemedi. Yeniden deneyin veya diğer biçimi seçin.');
    } finally {
      if (isCurrent()) { active.current = null; setBusy(false); }
    }
  }
  const title = compareTo ? 'Karşılaştırma raporu' : 'Oturum raporu';
  return <section aria-label={title}>
    <h4>{title}</h4>
    <div className="qb-poll-host__actions">
      <button type="button" disabled={busy} onClick={() => download('csv')}>CSV indir</button>
      <button type="button" disabled={busy} onClick={() => download('xlsx')}>Excel indir</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {feedback && <p role="status">{feedback}</p>}
  </section>;
}

export default function PollHistory({ token }) {
  const [pollOffset, setPollOffset] = useState(0);
  const [pollId, setPollId] = useState('');
  const [sessionOffset, setSessionOffset] = useState(0);
  const [sessionId, setSessionId] = useState('');
  const [baseline, setBaseline] = useState(null);
  const polls = useScopedGet(token, '/polls?limit=' + PAGE_SIZE + '&offset=' + pollOffset);
  const history = useScopedGet(token, SESSION_ID.test(pollId)
    ? '/polls/' + pollId + '/sessions?limit=' + PAGE_SIZE + '&offset=' + sessionOffset : null);
  const result = useScopedGet(token, SESSION_ID.test(sessionId) ? '/poll-sessions/' + sessionId + '/results' : null);

  function selectPoll(id) {
    setPollId(id); setSessionOffset(0); setSessionId(''); setBaseline(null);
  }
  function changePollPage(offset) {
    selectPoll(''); setPollOffset(offset);
  }
  function changeSessionPage(offset) {
    setSessionId(''); setSessionOffset(offset);
  }

  const chosen = history.data?.items?.find(item => item.session_id === sessionId);
  const validResult = chosen?.status === 'closed' && result.data?.session_id === sessionId && result.data?.status === 'closed'
    && result.data.definition_revision === chosen.definition_revision && Array.isArray(result.data.options);
  const current = validResult ? { session: chosen, result: result.data } : null;
  const reference = baseline?.pollId === pollId ? baseline : null;

  return <section className="qb-poll-host__panel qb-poll-history" aria-label="Sonuç değerlendirme">
    <h2>Geçmiş anket sonuçları</h2>
    <p className="qb-poll-host__hint">Tamamlanmış oturumlar yalnızca okunur; canlı anketiniz değişmez.</p>
    <RequestStatus request={polls} />
    {polls.data && <>
      <label>Değerlendirilecek anket
        <select value={pollId} onChange={event => selectPoll(event.target.value)}>
          <option value="">Anket seçin</option>
          {polls.data.items.map(poll => <option key={poll.id} value={poll.id}>{poll.question}</option>)}
        </select>
      </label>
      {!polls.data.items.length && <p>Henüz kayıtlı anket yok.</p>}
      {(pollOffset > 0 || polls.data.has_more) &&
        <Pager offset={pollOffset} hasMore={polls.data.has_more} onChange={changePollPage} label="Anket sayfaları" />}
    </>}
    {pollId && <>
      <h3>Tamamlanan oturumlar</h3>
      <RequestStatus request={history} />
      {history.data && <>
        {!history.data.items.length && <p>Bu anketin tamamlanmış oturumu yok.</p>}
        <ul className="qb-poll-history__sessions">
          {history.data.items.map(item => <li key={item.session_id}>
            <span>Başlangıç: {dateLabel(item.created_at)} · Sürüm {item.definition_revision}</span>
            <button type="button" disabled={item.status !== 'closed'}
              aria-pressed={sessionId === item.session_id}
              data-testid={'poll-history-session-' + item.session_id}
              onClick={() => setSessionId(item.session_id)}>Sonuçları incele</button>
          </li>)}
        </ul>
        {(sessionOffset > 0 || history.data.has_more) &&
          <Pager offset={sessionOffset} hasMore={history.data.has_more} onChange={changeSessionPage} label="Oturum sayfaları" />}
      </>}
    </>}
    {sessionId && <div aria-label="Geçmiş oturum değerlendirmesi" className="qb-poll-history__result">
      <RequestStatus request={result} />
      {validResult ? <>
        <PollResultSummary result={result.data} prefix="poll-history" />
        {comparableAggregate(result.data) && <PollExport key={sessionId} token={token} sessionId={sessionId} />}
        {comparableAggregate(result.data) && reference?.result.session_id !== sessionId &&
          <button type="button" onClick={() => setBaseline({ pollId, ...current })}>Referans A olarak seç</button>}
      </> : result.data && <p role="alert">Seçilen tamamlanmış oturumun sonucu doğrulanamadı.</p>}
    </div>}
    {reference && <SessionComparison baseline={reference} current={current} token={token} onClear={() => setBaseline(null)} />}
  </section>;
}
