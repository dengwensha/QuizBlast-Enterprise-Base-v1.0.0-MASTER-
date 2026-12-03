import QuestionImage from "../common/QuestionImage";
import React from "react";
import { questionProgressPercent } from "../../utils/gameClock";

import ResultReveal from "./ResultReveal";

import LeaderboardBoard from "./LeaderboardBoard";
import "./host-live-stage.css";

export default function HostLiveStage({
  question,
  questionImage,
  questionImageAlt,
  timeLeft,
  questionDuration,
  answerCount,
  totalPlayers,
  options,
  optionColors,
  questionResult,
  gameStage,
  visibleLeaderboard,
  nextQuestion,
  revealLeaderboard,
  currentQuestionIndex,
  totalQuestions,
  styles,
}) {
  if (gameStage === "leaderboard") return <div className="qb-host-live" style={styles.liveStage}><LeaderboardBoard visibleLeaderboard={visibleLeaderboard} live styles={styles} /><div style={{ textAlign: "center", marginTop: 20 }}><button onClick={nextQuestion} className="qb-host-live__next-action" style={styles.nextQuestionButton}>{currentQuestionIndex + 1 >= totalQuestions ? "🏁 Sonuçları Göster" : "➜ Sonraki Soru"}</button></div></div>;

  return (
    <div className="qb-host-live" style={styles.liveStage}>
      <div className="qb-host-live__question" style={styles.liveQuestionCard}>
        <div className="qb-host-live__question-text" style={styles.liveQuestionText}>{question}</div>

        <QuestionImage src={questionImage} alt={questionImageAlt} style={styles.liveQuestionImage} />

        <div
          className="qb-host-live__timer"
          data-testid="game-timer"
          style={{
            ...styles.liveTimer,
            background: timeLeft <= 5 ? "var(--qb-danger)" : "var(--qb-primary-600)",
            animation:
              timeLeft <= 5 ? "timerUrgent 0.8s infinite" : undefined,
          }}
        >
          {timeLeft}
        </div>

        <div style={styles.liveProgressOuter}>
          <div
            style={{
              ...styles.liveProgressInner,
              width: `${questionProgressPercent(timeLeft, questionDuration)}%`,
            }}
          />
        </div>

        <div className="qb-host-live__count" style={styles.liveAnswerCount}>
          Cevaplayan: {answerCount} / {totalPlayers}
        </div>
      </div>

      {!questionResult && (
        <div className="qb-host-live__options" style={styles.liveOptionsGrid}>
          {options.map((opt, i) => (
            <div
              key={i}
              className="qb-host-live__option"
              style={{
                ...styles.liveOptionCard,
                background: optionColors[i] || "var(--qb-primary-600)",
                animationDelay: `${i * 0.35}s`,
              }}
            >
              <div className="qb-host-live__letter" style={styles.liveOptionLetter}>
                {String.fromCharCode(65 + i)}
              </div>

              <div className="qb-host-live__option-text" style={styles.liveOptionText}>{opt}</div>
            </div>
          ))}
        </div>
      )}

      {questionResult && (
        <>
          <ResultReveal
            questionResult={questionResult}
            options={options}
            optionColors={optionColors}
            live
            styles={styles}
          />

          <div style={{ textAlign: "center", marginTop: 20 }}>
            <button
              onClick={revealLeaderboard}
              className="qb-host-live__next-action"
              style={styles.nextQuestionButton}
            >
              🏆 Sıralamayı Göster
            </button>
          </div>
        </>
      )}


    </div>
  );
}
