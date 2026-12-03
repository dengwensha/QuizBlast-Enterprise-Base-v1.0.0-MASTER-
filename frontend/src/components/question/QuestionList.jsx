import QuestionImage from "../common/QuestionImage";
import React from "react";

import { normalizeQuestionImage } from "../../utils/questionImage";

export default function QuestionList({
  title,
  questions,
  onDelete,
  onEdit,
  showDelete = false,
  styles,
}) {
  return (
    <div className="qb-question-list" style={styles.card}>
      <h2>{title}</h2>

      {questions.length === 0 && <p>Bu quizde henüz soru yok.</p>}

      {questions.map((q, i) => {
        const questionImage = normalizeQuestionImage(q.image_url);

        return (
          <div key={q.id} className="qb-question-list__item" style={styles.questionDetailCard}>
            <div>
              <h3>
                {i + 1}. {q.question}
              </h3>

              <QuestionImage src={questionImage} alt={q.image_alt_text} style={styles.previewImage} />

              <ol>
                {q.options?.map((opt, index) => (
                  <li
                    key={index}
                    className="qb-question-list__option"
                    data-correct={q.correct === index}
                    style={{
                      fontWeight: q.correct === index ? "bold" : "normal",
                      color: q.correct === index ? "green" : "black",
                      marginBottom: 6,
                    }}
                  >
                    {opt} {q.correct === index ? "✓" : ""}
                  </li>
                ))}
              </ol>

              <p>
                <b>Süre:</b> {q.time} saniye
              </p>
              {q.explanation && <p><b>Açıklama:</b> {q.explanation}</p>}
            </div>

            {showDelete && (
              <div className="qb-question-list__actions" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button
                  onClick={() => onEdit && onEdit(q)}
                  style={{
                    ...styles.purpleButton,
                    padding: "8px 12px",
                    fontSize: 14,
                  }}
                >
                  Düzelt
                </button>

                <button
                  onClick={() => onDelete(q.id)}
                  style={styles.deleteButton}
                >
                  Sil
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
