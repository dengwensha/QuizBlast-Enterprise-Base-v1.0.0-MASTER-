import React, { useEffect, useState } from "react";
import { listQuizReportsRequest, getQuizReportRequest } from "../../services/gameService";
import "./host-setup.css";
import "./quiz-reports.css";

const formatDate = value => new Date(value).toLocaleString("tr-TR");
const errorText = error => error.message.endsWith("_404") ? "Rapor bulunamadı veya erişim süresi doldu." :
  error.message.endsWith("_401") ? "Raporları görüntülemek için yeniden giriş yapın." : "Rapor yüklenemedi. Tekrar deneyin.";

export default function QuizReports({ token, instanceId, onBack }) {
  const [items, setItems] = useState([]);
  const [nextOffset, setNextOffset] = useState(null);
  const [selected, setSelected] = useState(null);
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    let current = true;
    setLoading(true);
    setError("");
    listQuizReportsRequest(token, { instanceId, offset }).then(data => {
      if (!current) return;
      if (!Array.isArray(data.items)) throw new Error("invalid_report_list");
      setItems(data.items);
      setNextOffset(data.next_offset);
      if (instanceId && offset === 0 && data.items.length) setSelected(data.items[0].id);
    }).catch(e => { if (current) {setItems([]);setNextOffset(null);setError(errorText(e));} })
      .finally(()=>{if(current)setLoading(false);});
    return ()=>{current=false;};
  }, [token, instanceId, offset, attempt]);
  useEffect(() => {
    setReport(null);
    if (!selected) return;
    let current = true;
    setError("");
    getQuizReportRequest(token, selected).then(data => {
      if (current) setReport(data);
    }).catch(e => { if (current) setError(errorText(e)); });
    return ()=>{current=false;};
  }, [token, selected, attempt]);
  return <main className="qb-host-setup qb-quiz-reports">
    <header className="qb-host-setup__header">
      <h1>{instanceId ? "Yarışma Sonuç Raporu" : "Geçmiş Yarışma Raporları"}</h1>
      <button type="button" className="qb-host-setup__action qb-host-setup__back" onClick={onBack}>Geri Dön</button>
    </header>
    <div className="qb-host-setup__content">
      {error && <div role="alert">{error} <button type="button" onClick={()=>setAttempt(n=>n+1)}>Tekrar Dene</button></div>}
      {loading && <p role="status">Raporlar yükleniyor…</p>}
      {!loading && !error && !items.length && <section className="qb-host-setup__panel">Henüz erişilebilir tamamlanmış yarışma raporu yok.</section>}
      {items.length > 0 && <section className="qb-host-setup__panel">
        <h2>Yarışmalar</h2>
        {items.map(item=><div key={item.id} className="qb-host-setup__room">
          <div className="qb-host-setup__room-meta"><strong>{item.quiz_title}</strong><br/>PIN: {item.pin} · {formatDate(item.completed_at)} · {item.participant_count} katılımcı</div>
          <button type="button" aria-pressed={selected===item.id} onClick={()=>setSelected(item.id)} className="qb-host-setup__action qb-host-setup__return">Raporu Aç</button>
        </div>)}
        <nav className="qb-quiz-reports__pages" aria-label="Rapor sayfaları">
          {offset>0 && <button type="button" className="qb-host-setup__return" onClick={()=>{setSelected(null);setOffset(Math.max(0,offset-50));}}>Önceki</button>}
          {nextOffset!=null && <button type="button" className="qb-host-setup__return" onClick={()=>{setSelected(null);setOffset(nextOffset);}}>Sonraki</button>}
        </nav>
      </section>}
      {selected && !report && !error && <p role="status">Sonuç raporu yükleniyor…</p>}
      {report && <section className="qb-host-setup__panel" aria-label="Tam sonuç raporu">
        <h2>{report.quiz_title}</h2>
        <div className="qb-quiz-reports__summary">
          <p><strong>{report.participant_count}</strong> katılımcı</p>
          <p>Tamamlanma: {formatDate(report.completed_at)}</p>
          <p>Erişim bitişi: {formatDate(report.expires_at)}</p>
        </div>
        <div className="qb-quiz-reports__table">
          <table><caption>Final sıralaması — tüm katılımcılar</caption>
            <thead><tr><th scope="col">Sıra</th><th scope="col">Katılımcı</th><th scope="col">Puan</th></tr></thead>
            <tbody>{report.ranking.map((row,index)=><tr key={row.name}><td>{index+1}</td><td>{row.name}</td><td>{row.score}</td></tr>)}</tbody>
          </table>
        </div>
        {!report.ranking.length && <p>Katılımcı kaydı bulunmuyor.</p>}
      </section>}
    </div>
  </main>;
}
