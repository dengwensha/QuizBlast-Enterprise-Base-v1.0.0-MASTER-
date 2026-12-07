import React from "react";
import "./question-progress.css";

// Visual projection only: the server-clock hook owns the preparation boundary.
export default function QuestionPreparation({ index, total, remaining, paused }) {
  const number = index + 1;
  const position = Number.isInteger(total) && total >= number ? `${number} / ${total}` : String(number);
  const progress = Math.max(0, Math.min(1, remaining / 3));
  return (
    <section className="qb-question-preparation" role="status" aria-label="Soru hazırlanıyor" aria-live="polite" data-paused={paused}>
      <span className="qb-question-preparation__brand">QuizBlast · Enterprise</span>
      <h1>Soru {position}</h1>
      <p>{paused ? "Hazırlık duraklatıldı" : "Hazırlanın"}</p>
      <div className="qb-question-preparation__clock">
        <svg viewBox="0 0 120 120" aria-hidden="true">
          <circle cx="60" cy="60" r="51" className="qb-question-preparation__track" />
          <circle cx="60" cy="60" r="51" pathLength="100" strokeDasharray={`${progress * 100} 100`}
            transform="rotate(-90 60 60)" className="qb-question-preparation__ring" />
        </svg>
        <strong key={remaining} data-testid="preparation-timer">{remaining}</strong>
      </div>
      <p className="qb-question-preparation__hint">Cevaplama süresi hazırlık tamamlandığında başlayacak.</p>
    </section>
  );
}
