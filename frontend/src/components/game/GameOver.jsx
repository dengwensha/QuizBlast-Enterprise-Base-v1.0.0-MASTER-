import React from "react";
export default function GameOver({
  display = false,
  podium,
  visibleLeaderboard,
  finalLimit,
  styles,
}) {
  return (
    <div className="qb-final" style={styles.gameOver}>
      {display && <p className="qb-final__eyebrow">QuizBlast · Final</p>}
      <h1 style={styles.gameOverTitle}>GAME OVER 🎉</h1>
      {display && <p className="qb-final__message">Tüm katılımcılarımıza teşekkürler!</p>}

      <div className="qb-final__podium" style={styles.podium}>
        {podium[1] && (
          <div
            className="qb-final__medal qb-final__medal--silver"
            style={{
              ...styles.podiumItem,
              ...styles.podiumSilver,
              height: 180,
              background: "#c0c0c0",
            }}
          >
            🥈
            {display && <small className="qb-final__place">2. sıra</small>}
            <h2>{podium[1][0]}</h2>
            <h3>{podium[1][1]}</h3>
          </div>
        )}

        {podium[0] && (
          <div
            className="qb-final__medal qb-final__medal--gold"
            style={{
              ...styles.podiumItem,
              ...styles.podiumGold,
              height: 240,
              background: "#ffd700",
            }}
          >
            👑
            {display && <small className="qb-final__place">1. sıra</small>}
            <h1>{podium[0][0]}</h1>
            <h2>{podium[0][1]}</h2>
          </div>
        )}

        {podium[2] && (
          <div
            className="qb-final__medal qb-final__medal--bronze"
            style={{
              ...styles.podiumItem,
              ...styles.podiumBronze,
              height: 140,
              background: "#cd7f32",
            }}
          >
            🥉
            {display && <small className="qb-final__place">3. sıra</small>}
            <h2>{podium[2][0]}</h2>
            <h3>{podium[2][1]}</h3>
          </div>
        )}
      </div>

      <div className="qb-final__board" style={styles.finalBoard}>
        {display && <h2 className="qb-final__board-title">Final Sıralaması</h2>}
        {visibleLeaderboard.slice(0, finalLimit).map((p, i) => (
          <div key={i} className="qb-final__row" style={styles.finalRow}>
            {display ? <span className="qb-final__player"><span className="qb-final__rank">#{i + 1}</span>{" "}<span className="qb-final__name">{p[0]}</span></span> : <span>
              #{i + 1} {p[0]}
            </span>}
            <span>{p[1]}</span>
          </div>
        ))}
      </div>
    </div>
  );
}