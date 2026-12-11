import React, { useEffect, useId, useRef, useState } from "react";
import { QRCodeCanvas } from "qrcode.react";
import JoinArrivals from "./JoinArrivals";
import InvitationShare from "./InvitationShare";
import "./join-qr-popup.css";

export default function JoinQrPopup({ roomPin, joinUrl, players = [], dismissOnStart = false, onStart, starting = false }) {
  const dialogRef = useRef(null);
  const titleId = useId();
  const [open, setOpen] = useState(false);
  const [large, setLarge] = useState(false);
  useEffect(() => {
    if (open) dialogRef.current.showModal();
  }, [open]);
  const close = () => dialogRef.current?.close();
  useEffect(() => {
    if (dismissOnStart && dialogRef.current?.open) dialogRef.current.close();
  }, [dismissOnStart]);

  const keepFocusInDialog = (event) => {
    if (event.key !== "Tab") return;
    const controls = [...event.currentTarget.querySelectorAll("button:not(:disabled), a[href], input")].filter(control => control.getClientRects().length > 0);
    const first = controls[0];
    const last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  const closeOnBackdrop = (event) => {
    if (event.target !== dialogRef.current) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right ||
        event.clientY < bounds.top || event.clientY > bounds.bottom) close();
  };

  return (
    <>
      <button type="button" className="qb-join-qr__trigger"
        aria-haspopup="dialog" aria-label="QR kodunu büyüt"
        onClick={() => setOpen(true)}>
        <QRCodeCanvas value={joinUrl} size={160} includeMargin aria-hidden="true" />
        <span>QR kodunu büyüt</span>
      </button>
      <dialog ref={dialogRef} className={`qb-join-qr__dialog${large ? " qb-join-qr__dialog--large" : ""}`}
        aria-labelledby={titleId} onClick={closeOnBackdrop} onKeyDown={keepFocusInDialog}
        onClose={() => { setOpen(false); setLarge(false); }}>
        {open && <>
        <button type="button" className="qb-join-qr__close" autoFocus onClick={close}>
          Kapat
        </button>
        <button type="button" className="qb-join-qr__large" aria-pressed={large}
          onClick={() => setLarge(value => !value)}>{large ? "Normal QR görünümü" : "QR tam ekran"}</button>
        <h2 id={titleId}>Yarışmaya katıl</h2>
        <InvitationShare roomPin={roomPin} joinUrl={joinUrl} />
        <p className="qb-join-qr__instruction">Telefonunun kamerasıyla QR kodunu okut.</p>
        <div className="qb-join-qr__stage">
          <QRCodeCanvas className="qb-join-qr__code" value={joinUrl} size={large ? 960 : 480}
            includeMargin role="img" aria-label="Yarışmaya katılım QR kodu" />
          <JoinArrivals players={players} />
        </div>
        <p className="qb-join-qr__pin">PIN: <strong>{roomPin}</strong></p>
        <p className="qb-join-qr__address">Katılım adresi</p>
        <a className="qb-join-qr__link" aria-label="Katılım bağlantısı" href={joinUrl} target="_blank" rel="noopener noreferrer">
          {joinUrl}
        </a>
        {onStart && <div className="qb-join-qr__host-controls">
          <span role="status">Katılımcı: {players.length}</span>
          <button type="button" className="qb-join-qr__start" disabled={starting} onClick={onStart}>
            {starting ? "Başlatılıyor…" : "Oyunu Başlat"}
          </button>
        </div>}
        </>}
      </dialog>
    </>
  );
}
