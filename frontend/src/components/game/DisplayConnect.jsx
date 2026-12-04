import React, { useState } from "react";

export default function DisplayConnect({ roomPin, setRoomPin, connectDisplay, setMode, styles, ownerSignedIn }) {
  const [displayKey, setDisplayKey] = useState('');
  return (
    <div className="qb-display-connect" style={styles.splash}>
      <div className="qb-display-connect__card" style={styles.joinCard}>
        <h1>📺 Display Screen</h1>

        <input
          placeholder="Room PIN"
          value={roomPin}
          onChange={(e) => setRoomPin(e.target.value)}
          style={styles.input}
        />

        <input
          type="password"
          placeholder="Display anahtarı"
          aria-label="Display anahtarı"
          autoComplete="off"
          value={displayKey}
          onChange={(e) => setDisplayKey(e.target.value)}
          style={styles.input}
        />
        <p>{ownerSignedIn ? "Oda sahibi olarak bağlanabilir veya Display anahtarı kullanabilirsiniz." : "Host tarafından verilen Display anahtarını girin."}</p>
        <button onClick={() => connectDisplay(displayKey.trim())} style={styles.joinButton}>
          Connect Display
        </button>

        <button
          onClick={() => setMode(null)}
          style={{
            ...styles.joinButton,
            marginTop: 10,
            background: "var(--qb-navy-900)",
          }}
        >
          Ana Menü
        </button>
      </div>
    </div>
  );
}