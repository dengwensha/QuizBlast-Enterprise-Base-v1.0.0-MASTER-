import React from "react";

import { Card } from "../ui";
import "./player-lobby-stage.css";

export default function PlayerLobbyStage({ roomPin, playerName, players = [] }) {
  return (
    <section className="qb-player-lobby" aria-label="Oyun lobisi">
      <Card className="qb-player-lobby__card">
        <p className="qb-player-lobby__eyebrow">Oyuna katıldın</p>
        <div className="qb-player-lobby__art" aria-hidden="true">
          <svg viewBox="0 0 220 104" fill="none" focusable="false">
            <ellipse cx="110" cy="52" rx="91" ry="46" fill="#dbeafe"/>
            <circle cx="110" cy="42" r="17" fill="#2563eb"/>
            <path d="M79 86v-8a31 31 0 0 1 62 0v8" fill="#2563eb"/>
            <circle cx="56" cy="49" r="12" fill="#60a5fa"/>
            <path d="M35 85v-6a21 21 0 0 1 42 0v6" fill="#60a5fa"/>
            <circle cx="164" cy="49" r="12" fill="#60a5fa"/>
            <path d="M143 85v-6a21 21 0 0 1 42 0v6" fill="#60a5fa"/>
            <circle cx="145" cy="21" r="15" fill="#16a34a" stroke="#fff" strokeWidth="3"/>
            <path d="m138 21 5 5 9-10" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"/>
          </svg>
        </div>
        <h1 className="qb-player-lobby__title">Oyuncular Bekleniyor...</h1>
        <p className="qb-player-lobby__message">Host oyunu başlattığında ilk soru burada görünecek.</p>
        <div className="qb-player-lobby__waiting" aria-hidden="true"><i/><i/><i/></div>
        <div className="qb-player-lobby__identity">
          <span>PIN <strong>{roomPin}</strong></span>
          {playerName && <span>Oyuncu <strong>{playerName}</strong></span>}
        </div>
      </Card>
      <Card className="qb-player-lobby__players">
        <div className="qb-player-lobby__players-heading">
          <h2>Oyuncular</h2>
          <span>{players.length}</span>
        </div>
        <div className="qb-player-lobby__roster">
          {players.map((player, index) => <div key={`${player}-${index}`} className="qb-player-lobby__player"><span className="qb-player-lobby__avatar" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" focusable="false"><circle cx="12" cy="8" r="4" fill="currentColor"/><path d="M4 21v-2a8 8 0 0 1 16 0v2" fill="currentColor"/></svg></span><span className="qb-player-lobby__player-name">{player}</span></div>)}
        </div>
      </Card>
    </section>
  );
}
