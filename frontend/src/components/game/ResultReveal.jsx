import React from "react";
export default function ResultReveal({
  questionResult,
  options,
  optionColors,
  live = false,
  styles,
}) {
  const correctIndex = questionResult.correct;
  const correctText = options[correctIndex];

  return (
    <div className="qb-display-result" style={live ? styles.liveResultCard : styles.card}>
      {!live && <p className="qb-display-result__eyebrow">QuizBlast · Soru sonucu</p>}
      <h2 style={live ? styles.liveResultTitle : undefined}>Doğru Cevap</h2>

      <div
        className="qb-display-result__correct"
        style={{
          ...(live ? styles.liveCorrectAnswer : styles.correctAnswer),
          background: optionColors[correctIndex] || "var(--qb-primary-600)",
        }}
      >
        {!live && <span className="qb-display-result__check" aria-hidden="true">✓</span>}
        {correctText}
      </div>

      <h3>Cevap Dağılımı</h3>

      {questionResult.explanation && <p className={!live ? "qb-display-result__explanation" : undefined} style={{marginTop:16,lineHeight:1.6}}><b>Açıklama:</b> {questionResult.explanation}</p>}
      {questionResult.stats?.map((count, i) => {
        const maxCount = Math.max(...questionResult.stats, 1);
        const width = `${(count / maxCount) * 100}%`;

        return (
          <div key={i} className={`qb-display-result__row${!live && i === correctIndex ? " qb-display-result__row--correct" : ""}`} style={styles.resultRow}>
            <div className={!live ? "qb-display-result__label" : undefined} style={live ? styles.liveResultLabel : styles.resultLabel}>
              <b>{String.fromCharCode(65 + i)})</b> {options[i]} → {count} kişi
              {!live && i === correctIndex && <small className="qb-display-result__tag">Doğru cevap</small>}
            </div>

            <div className="qb-display-result__bar" style={styles.resultBarOuter}>
              <div
                className="qb-display-result__value"
                style={{
                  ...styles.resultBarInner,
                  width,
                  background: optionColors[i] || "var(--qb-primary-600)",
                }}
              >
                {count}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}