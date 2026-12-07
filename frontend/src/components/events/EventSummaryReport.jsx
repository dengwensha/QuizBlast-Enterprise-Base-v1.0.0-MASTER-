import React, { useEffect, useState } from 'react';
import { getEventProgramReportRequest } from '../../services/eventService';
import EventReport from './EventReport';
import './event-studio.css';
import '../game/host-setup.css';

const kinds = { quiz: 'Quiz', presentation: 'Sunum', break: 'Ara' };
const statuses = { completed: 'Tamamlandı', active: 'Aktif', pending: 'Bekliyor' };
const formatDate = value => value ? new Date(value).toLocaleString('tr-TR') : '—';

export default function EventSummaryReport({ token, eventId, onBack }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [detail, setDetail] = useState(null);
  useEffect(()=>{
    let current = true;
    setData(null);
    setError('');
    getEventProgramReportRequest(token,eventId).then(value=>{
      if(current) setData(value);
    }).catch(e=>{if(current)setError(e.message);});
    return ()=>{current=false;};
  },[token,eventId,attempt]);
  if(detail) return <EventReport token={token} eventId={eventId} stepId={detail.step_id}
    onBack={()=>setDetail(null)} />;
  return <main className="qb-events qb-event-report">
    <header className="qb-events__hero"><div><p className="qb-events__eyebrow">QUIZBLAST EVENT STUDIO</p><h1>Genel Etkinlik Raporu</h1></div><button onClick={onBack}>Geri Dön</button></header>
    {error && <p role="alert">{error} <button onClick={()=>setAttempt(n=>n+1)}>Tekrar Dene</button></p>}
    {!data && !error && <p role="status">Rapor yükleniyor…</p>}
    {data && <>
      <section className="qb-events__panel">
        <h2>{data.event_title}</h2>
        <p>Durum: {data.status==='completed'?'Tamamlandı':'Etkinlik sürüyor'}</p>
        <p>Planlanan tarih: {formatDate(data.scheduled_at)}</p>
        <p>Tamamlanma: {formatDate(data.completed_at)}</p>
        <p>{data.completed_steps} / {data.total_steps} adım tamamlandı</p>
        <progress aria-label="Program ilerlemesi" value={data.completed_steps} max={data.total_steps || 1}/>
        <p>Katılımcı sayıları yarışma bazındadır; etkinlik genelinde benzersiz kişi sayısı veya birleşik puan hesaplanmaz.</p>
      </section>
      <section className="qb-events__panel">
        <h2>Program ve yarışma sonuçları</h2>
        {data.steps.map(step=><article className="qb-host-setup__room" key={step.index}>
          <div className="qb-host-setup__room-meta">
            <strong>{step.index+1}. {step.title}</strong>
            <p>{kinds[step.kind]} · {statuses[step.status]}</p>
            {step.quiz_report && <p>{step.quiz_report.status==='available'
              ? `${step.quiz_report.quiz_title} · ${step.quiz_report.participant_count} katılımcı`
              : step.quiz_report.status==='expired'?'Raporun erişim süresi doldu.':'Quiz raporu mevcut değil veya erişim süresi dolmuş.'}</p>}
          </div>
          {step.quiz_report?.status==='available' && <button onClick={()=>setDetail(step.quiz_report)}>Quiz Raporu</button>}
        </article>)}
      </section>
    </>}
  </main>;
}
