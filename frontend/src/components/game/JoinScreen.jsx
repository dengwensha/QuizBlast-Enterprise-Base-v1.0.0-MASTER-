import React, { useState } from "react";

import { Button, Card, Input } from "../ui";
import "./join-screen.css";

export default function JoinScreen({
  roomPin,
  setRoomPin,
  name,
  setName,
  joinRoom,
  setMode,
}) {
  const [submitting, setSubmitting] = useState(false);
  const handleJoin = async (event) => {
    event.preventDefault();
    if (submitting || !roomPin.trim() || !name.trim()) return;
    setSubmitting(true);
    try { await joinRoom(); } finally { setSubmitting(false); }
  };
  return (
    <main className="qb-player-join">
      <Card className="qb-player-join__card">
        <div className="qb-player-join__brand">QuizBlast <span>Enterprise</span></div>
        <div className="qb-player-join__art" aria-hidden="true">
          <svg viewBox="0 0 220 110" fill="none" focusable="false">
            <circle cx="110" cy="55" r="49" fill="#dbeafe"/>
            <path d="M35 26l5-10 5 10 10 5-10 5-5 10-5-10-10-5Z" fill="#60a5fa"/>
            <path d="M171 70l4-9 4 9 9 4-9 4-4 9-4-9-9-4Z" fill="#2563eb"/>
            <rect x="77" y="8" width="66" height="94" rx="13" fill="#173575"/>
            <rect x="82" y="14" width="56" height="82" rx="9" fill="#fff"/>
            <rect x="96" y="18" width="28" height="4" rx="2" fill="#173575"/>
            <rect x="89" y="30" width="42" height="23" rx="5" fill="#eff6ff"/>
            <text x="110" y="47" textAnchor="middle" fontSize="18" fontWeight="800" fill="#2563eb">?</text>
            <rect x="89" y="59" width="19" height="12" rx="3" fill="#3478f6"/>
            <rect x="112" y="59" width="19" height="12" rx="3" fill="#805ad5"/>
            <rect x="89" y="76" width="19" height="12" rx="3" fill="#f59e42"/>
            <rect x="112" y="76" width="19" height="12" rx="3" fill="#2fa36b"/>
          </svg>
        </div>
        <h1 className="qb-player-join__title">Join Game</h1>
        <p className="qb-player-join__intro">
          Enter the game PIN and the name you want other players to see.
        </p>

        <p className="qb-player-join__guest-note">Üyelik gerekmez · PIN ile katıl</p>

        <form className="qb-player-join__form" onSubmit={handleJoin}>
          <Input
            id="game-pin"
            label="Game PIN"
            placeholder="Room PIN"
            inputMode="numeric"
            enterKeyHint="next"
            required
            autoComplete="off"
            value={roomPin}
            onChange={(event) => setRoomPin(event.target.value)}
          />

          {roomPin && (
            <p className="qb-player-join__hint" role="status">
              PIN hazır. QR bağlantısı kullandıysan otomatik doldurulmuş olabilir.
            </p>
          )}

          <Input
            id="player-name"
            label="Nickname"
            placeholder="Name"
            autoComplete="nickname"
            enterKeyHint="go"
            required
            value={name}
            onChange={(event) => setName(event.target.value)}
          />

          <Button type="submit" size="lg" fullWidth disabled={submitting || !roomPin.trim() || !name.trim()}>
            Join
          </Button>

          <Button
            type="button"
            variant="ghost"
            fullWidth
            onClick={() => setMode(null)}
          >
            Ana Menü
          </Button>
        </form>
      </Card>
    </main>
  );
}
