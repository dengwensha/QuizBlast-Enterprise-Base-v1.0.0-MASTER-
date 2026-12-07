import React from "react";

import { Card } from "../ui";
import "./player-game-over.css";

export default function PlayerGameOver({ podium = [], visibleLeaderboard = [], finalLimit }) {
  const finalists = visibleLeaderboard.slice(0, finalLimit);

  return (
    <section className="qb-player-game-over" aria-label="Oyun sonucu">
      <p className="qb-player-game-over__eyebrow">QuizBlast · Final</p>
      <h1 className="qb-player-game-over__title">GAME OVER 🎉</h1>
      <p className="qb-player-game-over__message">Katıldığın için teşekkürler!</p>
      <div className="qb-player-game-over__podium" aria-label="Podyum">
        {podium[0] && <Card className="qb-player-game-over__winner"><span aria-hidden="true">👑</span><small className="qb-player-game-over__place">1. sıra</small><strong>{podium[0][0]}</strong><span className="qb-player-game-over__podium-score">{podium[0][1]}</span><small className="qb-player-game-over__unit">puan</small></Card>}
        <div className="qb-player-game-over__runner-ups">
          {podium[1] && <Card className="qb-player-game-over__silver"><span aria-hidden="true">🥈</span><small className="qb-player-game-over__place">2. sıra</small><strong>{podium[1][0]}</strong><span className="qb-player-game-over__podium-score">{podium[1][1]}</span><small className="qb-player-game-over__unit">puan</small></Card>}
          {podium[2] && <Card className="qb-player-game-over__bronze"><span aria-hidden="true">🥉</span><small className="qb-player-game-over__place">3. sıra</small><strong>{podium[2][0]}</strong><span className="qb-player-game-over__podium-score">{podium[2][1]}</span><small className="qb-player-game-over__unit">puan</small></Card>}
        </div>
      </div>
      <Card className="qb-player-game-over__board">
        <h2>Final Sıralaması</h2>
        <div className="qb-player-game-over__rows">
          {finalists.map((player, index) => (
            <div className="qb-player-game-over__row" key={`${player[0]}-${index}`}>
              <span className="qb-player-game-over__player"><span className="qb-player-game-over__rank">#{index + 1}</span>{" "}<span className="qb-player-game-over__name">{player[0]}</span></span>
              <span>{player[1]}</span>
            </div>
          ))}
        </div>
      </Card>
    </section>
  );
}
