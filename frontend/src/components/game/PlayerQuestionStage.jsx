import QuestionImage from "../common/QuestionImage";
import React from "react";
import { questionProgressPercent } from "../../utils/gameClock";

import { Alert, Button, Card } from "../ui";
import PlayerResultReveal from "./PlayerResultReveal";
import PlayerLeaderboard from "./PlayerLeaderboard";
import "./player-question-stage.css";

export default function PlayerQuestionStage({ question, questionImage, questionImageAlt, timeLeft, questionDuration, answerCount, totalPlayers, options, sendAnswer, answered, answerStatus, paused, questionResult, gameStage, optionColors, visibleLeaderboard, currentQuestionIndex, totalQuestions, styles }) {
  const disabled = answered || answerStatus === "pending" || paused || timeLeft <= 0 || !!questionResult;
  const progress = questionProgressPercent(timeLeft, questionDuration);

  if (gameStage === "leaderboard") return <PlayerLeaderboard visibleLeaderboard={visibleLeaderboard} />;

  return <section className="qb-player-question" aria-label="Quiz question">
    {paused && <div role="status" className="qb-player-question__pause-status">Host bekleniyor; oyun duraklatıldı.</div>}
    <Card className="qb-player-question__card">
      <div className="qb-player-question__meta"><span className="qb-player-question__brand">QuizBlast <small>Enterprise</small></span><span>Cevaplayan: {answerCount} / {totalPlayers}</span></div>
      <h1 className="qb-player-question__title">{question}</h1>
      <QuestionImage className="qb-player-question__image" src={questionImage} alt={questionImageAlt} />
      <div className="qb-player-question__clock">
        <span className="qb-player-question__clock-label">Kalan süre</span>
        <div className="qb-player-question__timer" data-testid="game-timer" aria-label={`Kalan süre ${timeLeft} saniye`}>{timeLeft}</div>
        <span className="qb-player-question__clock-label" aria-hidden="true">saniye</span>
      </div>
      <div className="qb-player-question__progress" aria-hidden="true"><div className="qb-player-question__progress-value" style={{ width: `${progress}%` }} /></div>
    </Card>
    <div className="qb-player-question__answers" aria-label="Cevap seçenekleri">
      {options.map((option, index) => <Button key={index} type="button" className={`qb-answer qb-answer--${index + 1}`} disabled={disabled} onClick={() => sendAnswer(index)} style={{ "--qb-answer-fallback": optionColors[index] }}><span className="qb-answer__letter" aria-hidden="true">{String.fromCharCode(65 + index)}</span><span className="qb-answer__text">{option}</span></Button>)}
    </div>
    {answerStatus === "pending" && !questionResult && <p role="status" className="qb-player-question__feedback qb-player-question__feedback--pending">Cevabın kaydı doğrulanıyor…</p>}
    {(answerStatus === "retry" || answerStatus === "rejected") && !questionResult && <p role="alert" className="qb-player-question__feedback qb-player-question__feedback--retry">Cevabın kaydedilemedi. Süre varsa tekrar deneyebilirsin.</p>}
    {answered && !questionResult && <Alert variant="success" role="note" title="✅ Cevabın alındı">Diğer oyuncular bekleniyor.</Alert>}
    {questionResult && <PlayerResultReveal questionResult={questionResult} options={options} optionColors={optionColors} />}

  </section>;
}
