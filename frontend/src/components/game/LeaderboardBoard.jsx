import React from "react";
import "./leaderboard-board.css";

export default function LeaderboardBoard({ visibleLeaderboard, live = false, styles }) {
  return (
    <div className="qb-display-leaderboard" style={live ? styles.liveBoard : styles.board}>
      {!live && <p className="qb-display-leaderboard__eyebrow">QuizBlast · Ara sıralama</p>}
      <h2>🏆 Leaderboard</h2>

      {visibleLeaderboard.map((p, i) => (
        <div
          key={i}
          className="qb-leaderboard-board__row"
          style={live ? styles.liveBoardRow : styles.boardRow}
        >
          {live ? <span>
            #{i + 1} {p[0]}
          </span> : <span className="qb-display-leaderboard__player"><span className="qb-display-leaderboard__rank">#{i + 1}</span>{" "}<span className="qb-display-leaderboard__name">{p[0]}</span></span>}
          <span>{p[1]}</span>
        </div>
      ))}
    </div>
  );
}