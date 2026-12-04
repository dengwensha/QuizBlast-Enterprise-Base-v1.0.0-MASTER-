import QuestionImage from "../common/QuestionImage";
import React from "react";
import { questionProgressPercent } from "../../utils/gameClock";

import HostLiveStage from "./HostLiveStage";
import PlayerQuestionStage from "./PlayerQuestionStage";
import ResultReveal from "./ResultReveal";
import LeaderboardBoard from "./LeaderboardBoard";

export default function QuestionGame({ question, questionImage, questionImageAlt, timeLeft, questionDuration, answerCount, totalPlayers, mode, playerName, options, sendAnswer, answered, answerStatus, paused, questionResult, gameStage, optionColors, visibleLeaderboard, nextQuestion, revealLeaderboard, currentQuestionIndex, totalQuestions, styles }) {
  const safeOptions = Array.isArray(options) ? options : [];

  if (gameStage === "leaderboard" && mode !== "host" && playerName === "DISPLAY") return <LeaderboardBoard visibleLeaderboard={visibleLeaderboard} styles={styles} />;

  if (mode === "host") return <HostLiveStage {...{ question, questionImage, questionImageAlt, timeLeft, questionDuration, answerCount, totalPlayers, options: safeOptions, optionColors, questionResult, gameStage, visibleLeaderboard, nextQuestion, revealLeaderboard, currentQuestionIndex, totalQuestions, styles }} />;

  if (mode === "player" && playerName !== "DISPLAY") return <PlayerQuestionStage {...{ question, questionImage, questionImageAlt, timeLeft, questionDuration, answerCount, totalPlayers, options: safeOptions, sendAnswer, answered, answerStatus, paused, questionResult, gameStage, optionColors, visibleLeaderboard, currentQuestionIndex, totalQuestions, styles }} />;

  return <>
    {paused && <p role="status">Host bekleniyor; oyun duraklatıldı.</p>}
    <div className="qb-display-question" style={styles.questionCard}>
      <h1>{question}</h1>
      <QuestionImage src={questionImage} alt={questionImageAlt} style={styles.questionImage} />
      <div className="qb-display-question__timer" data-testid="game-timer" style={styles.timerCircle}>{timeLeft}</div>
      <div className="qb-display-question__progress" style={styles.progressOuter}><div className="qb-display-question__progress-value" style={{ ...styles.progressInner, width: `${questionProgressPercent(timeLeft, questionDuration)}%` }} /></div>
      <h3>Cevaplayan: {answerCount} / {totalPlayers}</h3>
    </div>
    {gameStage === "question" && !questionResult && (
      <section className="qb-display-options" aria-label="Cevap seçenekleri" style={styles.liveOptionsGrid}>
        {safeOptions.map((option, index) => (
          <div key={index} className="qb-display-option" style={{ ...styles.liveOptionCard,
            background: optionColors[index] || "var(--qb-primary-600)" }}>
            <div className="qb-display-option__letter" style={styles.liveOptionLetter}>{String.fromCharCode(65 + index)}</div>
            <div className="qb-display-option__text" style={styles.liveOptionText}>{option}</div>
          </div>
        ))}
      </section>
    )}
    {gameStage === "result" && questionResult && <ResultReveal questionResult={questionResult} options={safeOptions} optionColors={optionColors} styles={styles} />}
    {gameStage === "leaderboard" && <LeaderboardBoard visibleLeaderboard={visibleLeaderboard} styles={styles} />}
  </>;
}
