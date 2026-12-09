import SlideRemote from './components/events/SlideRemote';
import PollJoin from './components/polls/PollJoin';
import PollDisplay from './components/polls/PollDisplay';
import PollHost from './components/polls/PollHost';
import { EventLiveDisplay } from './components/events/EventLive';
import React, { useEffect, useMemo, useRef, useState } from "react";
import JoinQrPopup from "./components/game/JoinQrPopup";
import StageViewport from "./components/game/StageViewport";
import QuestionProgress from "./components/game/QuestionProgress";
import QuestionPreparation from "./components/game/QuestionPreparation";
import confetti from "canvas-confetti";

import EventStudio from "./components/events/EventStudio";
import AdminView from "./components/admin/AdminView.jsx";
import GameOver from "./components/game/GameOver";
import PlayerGameOver from "./components/game/PlayerGameOver";
import DisplayConnect from "./components/game/DisplayConnect";
import JoinScreen from "./components/game/JoinScreen";
import HostSetup from "./components/game/HostSetup";
import QuizReports from "./components/game/QuizReports";
import ContentLibrary from "./components/content/ContentLibrary";
import { copyContentSet } from "./services/contentService";
import QuestionGame from "./components/game/QuestionGame";
import PlayerLobbyStage from "./components/game/PlayerLobbyStage";
import "./components/layout/home-screen.css";

import { API, APP_URL } from "./services/api";

import { useQuizState } from "./hooks/useQuizState";
import { useGameSession } from "./hooks/useGameSession";

import {
  createRoomRequest,
  startGameRequest,
  nextQuestionRequest,
  revealLeaderboardRequest,
  pauseGameRequest,
  resumeGameRequest,
  endGameRequest,
  closeRoomRequest,
  listHostRoomsRequest,
} from "./services/gameService";

import { useAuth } from "./hooks/useAuth";

import { useAdminState } from "./hooks/useAdminState";

import { useImportState } from "./hooks/useImportState";

const isMobile = window.innerWidth < 700;

export default function App() {
  // Standalone Poll routes are gated before mounting any Poll component.
  const query = new URLSearchParams(window.location.search);
  const pollInvite = query.get('poll');
  const params = new URLSearchParams(window.location.hash.slice(1));
  if (pollInvite !== null) return <PollGate><PollJoin invite={pollInvite} /></PollGate>;
  if (query.get('poll-host') === '1') return <PollGate><PollHost /></PollGate>;
  if (params.has('poll-display')) return <PollGate><PollDisplay sessionId={params.get('poll-display')} accessKey={params.get('key')} /></PollGate>;
  if (params.has('slide-remote')) return <SlideRemote id={params.get('slide-remote')} accessKeyValue={params.get('key')} />;
  const displayKey = new URLSearchParams(window.location.hash.slice(1)).get('event-display');
  return displayKey ? <EventLiveDisplay displayKey={displayKey} renderQuiz={room => <QuizBlastApp key={room.instance_id} programRoom={room} programDisplayKey={displayKey} />} /> : <QuizBlastApp />;
}

// Fail closed on missing, malformed or unavailable feature configuration.
function usePollAvailability(active = true) {
  const [enabled, setEnabled] = useState(null);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    fetch(API + '/release-features', { cache: 'no-store', signal: controller.signal })
      .then(response => response.ok ? response.json() : null)
      .then(value => { if (!controller.signal.aborted) setEnabled(value?.poll_enabled === true); })
      .catch(() => { if (!controller.signal.aborted) setEnabled(false); });
    return () => controller.abort();
  }, [active]);
  return enabled;
}

function PollGate({ children }) {
  const enabled = usePollAvailability();
  if (enabled === null) return <main><p role="status">Modül durumu kontrol ediliyor…</p></main>;
  if (!enabled) return <main><h1>Poll Studio</h1><p role="alert">Anket modülü bu sürümde kullanılamıyor.</p><a href="/">Ana menü</a></main>;
  return children;
}

// An explicit invitation targets a player room, not a previously saved role or PIN.
function readInvitationCompatibleSession() {
  const pin = new URLSearchParams(window.location.search).get('pin');
  const saved = JSON.parse(sessionStorage.getItem('quizblast_active_session') || localStorage.getItem('quizblast_active_session'));
  if (pin && (String(saved?.pin) !== pin || !saved?.who || ['HOST', 'DISPLAY'].includes(saved.who))) return null;
  return saved;
}

function QuizBlastApp({ programRoom, programDisplayKey } = {}) {
  const [returnEvent, setReturnEvent] = useState(null);
  const {
    user,
    authMode,
    setAuthMode,
    authEmail,
    setAuthEmail,
    authPassword,
    setAuthPassword,
    register,
    login,
    clearAuth,
    tokenExpired,
  } = useAuth();
  const playTone=(f=600,d=120,t='sine')=>{try{const A=window.AudioContext||window.webkitAudioContext; const c=new A(); const o=c.createOscillator(); const g=c.createGain(); o.type=t; o.frequency.value=f; o.connect(g); g.connect(c.destination); g.gain.setValueAtTime(.08,c.currentTime); g.gain.exponentialRampToValueAtTime(.001,c.currentTime+d/1000); o.start(); o.stop(c.currentTime+d/1000);}catch(e){}};
  const fireSmallConfetti=()=>confetti({particleCount:60,spread:70,origin:{y:.7}}); const fireBigConfetti=()=>{const end=Date.now()+3000; const i=setInterval(()=>{if(Date.now()>end){clearInterval(i);return;} confetti({particleCount:40,spread:120,startVelocity:40,origin:{x:Math.random(),y:Math.random()*.5}})},250)};
  const [mode,setMode]=useState(() => {
    if (programRoom) return 'display';
    try {
      const saved=readInvitationCompatibleSession();
      if (saved?.instanceId) return saved.who==='HOST'?'host':saved.who==='DISPLAY'?'display':saved.who?'player':null;
      // Restore both the event list and its live subpage. EventStudio separately
      // validates the saved live event against the signed-in account.
      if (new URLSearchParams(window.location.search).get('pin')) return 'player';
      if (user && window.history.state?.quizblastMode === 'events') return 'events';
      // QR room links open Player join directly without an account; Host/Admin still require authentication.
      return new URLSearchParams(window.location.search).get('pin') ? 'player' : null;
    } catch { return new URLSearchParams(window.location.search).get('pin') ? 'player' : null; }
  });
  const [restoringSession, setRestoringSession] = useState(() => {
    if (programRoom) return false;
    try {
      const saved = readInvitationCompatibleSession();
      return Boolean(saved?.pin && saved?.who && saved?.instanceId);
    } catch { return false; }
  });
  const pollEnabled = usePollAvailability(!mode && Boolean(user));
  const [hostRooms, setHostRooms] = useState([]);
  const [reportView, setReportView] = useState(null);
  const joinedRef = useRef(false);
  const modeRef = useRef(mode);
  const activeHistoryRef = useRef(false);
  const pendingPlayerJoinRef = useRef(false);
  const hasActiveSession = () => {
    try {
      const saved = readInvitationCompatibleSession();
      return Boolean(saved?.pin && saved?.who && saved?.instanceId);
    } catch { return false; }
  };
  const navigateMode = (nextMode) => {
    setReportView(null);
    window.history.pushState({ quizblastMode: nextMode }, '', window.location.href);
    setMode(nextMode);
  };
  const replaceMode = (nextMode) => {
    setReportView(null);
    pendingPlayerJoinRef.current = false;
    window.history.replaceState({ ...(window.history.state || {}), quizblastMode: nextMode, quizblastActiveSession: false }, '', window.location.href);
    activeHistoryRef.current = false;
    setMode(nextMode);
  };
  const [hostRoomsError, setHostRoomsError] = useState(false);
  const {
    roomPin,
    setRoomPin,
    name,
    setName,
    playerName,
    joined,
    reconnecting,
    players,
    question,
    questionImage,
    questionImageAlt,
    options,
    leaderboard,
    currentQuestionIndex,
    totalQuestions,
    questionIsSnapshot,
    questionResult,
    gameStage,
    timeLeft,
    questionDuration,
    preparationSeconds,
    answered,
    answerStatus,
    gameOver,
    paused,
    answerCount,
    totalPlayers,
    connectWebsocket,
    sendAnswer,
    closeSession,
  } = useGameSession({
    persistSession: !programRoom,
    onQuestion: () => playTone(720,140,'triangle'),
    onQuestionResult: () => {
      fireSmallConfetti();
      playTone(950,220,'sine');
    },
    onGameOver: () => {
      fireBigConfetti();
      playTone(600,120,'triangle');
      setTimeout(()=>playTone(760,120,'triangle'),150);
      setTimeout(()=>playTone(920,220,'triangle'),300);
    },
    onCountdown: () => playTone(520,80,'square'),
    onHostUnauthorized: () => clearAuth(true),
    onRoomClosed: () => { if (programRoom) return; replaceMode(null); alert('Oda kapatıldı.'); },
  });
  const {
    quizzes,
    selectedQuizId,
    setSelectedQuizId,
    selectedQuestions,
    loadQuizzes,
    loadSelectedQuestions,
    createQuizRequestState,
    deleteQuizRequestState,
    addQuestionRequestState,
    deleteQuestionRequestState,
    updateQuestionRequestState,
    clearQuizState,
  } = useQuizState(user);
  const {
    importPreview,
    importing,
    importSummary,
    importExcel,
    commitImport,
  } = useImportState({
    user,
    selectedQuizId,
    onImportCommitted: async (quizId) => {
      await loadQuizzes();
      await loadSelectedQuestions(quizId);
    },
  });
  const admin = useAdminState({
    user,
    selectedQuizId,
    createQuizRequestState,
    deleteQuizRequestState,
    addQuestionRequestState,
    deleteQuestionRequestState,
    updateQuestionRequestState,
    loadQuizzes,
    loadSelectedQuestions
  });
  const [finalLimit,setFinalLimit]=useState(3);
  const optionColors=['var(--qb-answer-a)','var(--qb-answer-b)','var(--qb-answer-c)','var(--qb-answer-d)'];
  const visiblePlayers=players.filter(p=>p!=='HOST'&&p!=='DISPLAY'); const visibleLeaderboard=leaderboard.filter(p=>p[0]!=='HOST'&&p[0]!=='DISPLAY'); const podium=useMemo(()=>visibleLeaderboard.slice(0,3),[visibleLeaderboard]);
  joinedRef.current = joined;
  modeRef.current = mode;
  const logout=()=>{setReportView(null);closeSession(); clearAuth(); replaceMode(null); clearQuizState();};
  const leaveGame=()=>{closeSession(); replaceMode(returnEvent ? 'events' : null);};
  useEffect(() => {
    if (programRoom) return;
    window.history.replaceState({ ...(window.history.state || {}), quizblastMode: modeRef.current }, '', window.location.href);
    // A restored session is active even before its asynchronous socket reconnect completes.
    // Arm the guard before the first popstate; otherwise Back can leave the document.
    if (hasActiveSession() && !window.history.state?.quizblastActiveSession) {
      window.history.pushState({ quizblastMode: modeRef.current, quizblastActiveSession: true }, '', window.location.href);
      activeHistoryRef.current = true;
    }
    const handlePopState = (event) => {
      if (joinedRef.current || hasActiveSession()) {
        pendingPlayerJoinRef.current = false;
        // Keep the existing active-session history entry instead of creating
        // another synthetic entry on every Back. Repeated pushState entries
        // can be skipped by browser history intervention on real toolbar Back.
        if (!event.state?.quizblastActiveSession) {
          window.history.forward();
        }
        activeHistoryRef.current = true;
        return;
      }
      activeHistoryRef.current = false;
      // A Back press during the initial Player handshake stays inside QuizBlast.
      // The pending guard is consumed, so a failed join cannot trap navigation.
      if (pendingPlayerJoinRef.current) {
        pendingPlayerJoinRef.current = false;
        setMode('player');
        return;
      }
      const nextMode = event.state?.quizblastMode ?? null;
      setMode(nextMode);
      if (nextMode === 'host' || nextMode === 'admin') loadQuizzes();
    };
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  useEffect(() => {
    if (programRoom || !joined || activeHistoryRef.current) return;
    // Reconnection must not add another browser history entry.
    if (window.history.state?.quizblastActiveSession) {
      activeHistoryRef.current = true;
      return;
    }
    window.history.pushState({ quizblastMode: modeRef.current, quizblastActiveSession: true }, '', window.location.href);
    activeHistoryRef.current = true;
  }, [joined]);
  useEffect(() => {
    if (programRoom) {
      setRoomPin(programRoom.pin);
      connectWebsocket(programRoom.pin, 'DISPLAY', undefined, programRoom.instance_id, programDisplayKey);
      return;
    }
    let saved;
    try { saved=readInvitationCompatibleSession(); }
    catch { setRestoringSession(false); return; }
    if (saved?.pin && saved?.who && !saved?.instanceId) {
      sessionStorage.removeItem('quizblast_active_session');
      localStorage.removeItem('quizblast_active_session');
      setRestoringSession(false);
      return;
    }
    if (saved?.pin && saved?.who && saved?.instanceId && (saved.who !== 'HOST' || (user?.token && !tokenExpired(user.token)))) {
      setRoomPin(saved.pin);
      connectWebsocket(saved.pin,saved.who,(saved.who==='HOST'||saved.who==='DISPLAY')?user?.token:undefined,saved.instanceId);
    } else {
      setRestoringSession(false);
    }
  }, [user?.token, programRoom?.instance_id]);
  useEffect(() => {
    if ((mode === "admin" || mode === "host") && selectedQuizId) {
      loadSelectedQuestions(selectedQuizId);
    }
  }, [mode, selectedQuizId]);
  useEffect(() => {
    if (mode !== 'host' || !user?.token) return;
    let current = true;
    listHostRoomsRequest(user.token)
      .then(rooms => { if (current) { setHostRooms(rooms); setHostRoomsError(false); } })
      .catch(() => { if (current) setHostRoomsError(true); });
    return () => { current = false; };
  }, [mode, user?.token, joined]);

  const createRoom = async () => {
  if (!selectedQuizId) return alert("Quiz seç");

  const d = await createRoomRequest(
    selectedQuizId,
    user.token
  );

  if (d.error) return alert(d.error);

  setRoomPin(d.room_pin);
  connectWebsocket(d.room_pin, "HOST", user.token);
};
  const playPublishedSet = async (set) => {
    if (!user?.token) throw new Error("Oyun başlatmak için giriş yapmalısın.");
    if (!set.play_quiz_id) throw new Error("Setin oynatma bilgisi bulunamadı.");
    const result = await createRoomRequest(set.play_quiz_id, user.token);
    if (!result.room_pin) throw new Error(result.detail || result.error || "Oda oluşturulamadı.");
    setRoomPin(result.room_pin);
    navigateMode("host");
    connectWebsocket(result.room_pin, "HOST", user.token);
  };
  const copyPublishedSet = async (set) => {
    const created = await copyContentSet(user, set.id);
    if (!created.id) throw new Error("Kopya oluşturulamadı.");
    setSelectedQuizId(String(created.id));
    await loadQuizzes();
    await loadSelectedQuestions(String(created.id));
    navigateMode("admin");
  };
  const returnToRoom = (room) => {
    setRoomPin(room.pin);
    connectWebsocket(room.pin, 'HOST', user.token, room.instance_id);
  };
  const joinRoom=()=>{if(!roomPin.trim())return alert('PIN gir'); if(!name.trim())return alert('İsim gir');
    if (['host', 'display'].includes(name.trim().toLowerCase())) return alert('Bu isim ekran rolüne ayrılmış. Başka bir oyuncu adı girin.');
    // Keep an explicitly edited invitation PIN consistent with subsequent reloads.
    const invitation = new URL(window.location.href);
    if (invitation.searchParams.has('pin')) {
      invitation.searchParams.set('pin', roomPin.trim());
      window.history.replaceState(window.history.state, '', invitation);
    }
    // Guard the asynchronous handshake before the server sends its first players event.
    pendingPlayerJoinRef.current = true;
    if (!window.history.state?.quizblastActiveSession) {
      window.history.pushState({ quizblastMode: 'player', quizblastActiveSession: true }, '', window.location.href);
      activeHistoryRef.current = true;
    }
    connectWebsocket(roomPin,name);
  }; const connectDisplay=(key)=>{if(!roomPin.trim())return alert('PIN gir'); connectWebsocket(roomPin,'DISPLAY',key ? undefined : user?.token,undefined,undefined,key);};
  const showDisplayKey=async()=>{
    try {
      const response=await fetch(`${API}/host/rooms/${roomPin}/display-key`,{headers:{Authorization:`Bearer ${user.token}`},cache:'no-store'});
      if(!response.ok) throw new Error('display_key_failed');
      const data=await response.json();
      window.prompt('Display anahtarı — yalnızca projektör operatörüyle paylaşın.',data.display_key);
    } catch { alert('Display anahtarı alınamadı.'); }
  };
  const startGameLockRef = useRef(false);
  const [startingGame, setStartingGame] = useState(false);
  const startGame = async () => {
    if (startGameLockRef.current || mode !== "host" || !joined || question || gameOver) return;
    startGameLockRef.current = true;
    setStartingGame(true);
    try {
      playTone(700, 100, 'triangle');
      const result = await startGameRequest(roomPin, user.token);
      if (result.error || result.detail) {
        alert(result.detail || result.error);
      }
    } catch {
      alert("Oyun başlatma isteği tamamlanamadı; tekrar deneyebilirsiniz.");
    } finally {
      startGameLockRef.current = false;
      setStartingGame(false);
    }
  };
  // Keep a successful action locked until the server broadcasts a new stage.
  // This guards double clicks even before React can rerender the Host controls.
  const transitionLockRef = useRef(null);
  const performHostTransition = async (action, request) => {
    const key = `${roomPin}:${currentQuestionIndex}:${gameStage}:${action}`;
    if (transitionLockRef.current === key) return;
    transitionLockRef.current = key;
    try {
      const result = await request(roomPin, user.token, currentQuestionIndex);
      if (result.error || result.detail) {
        transitionLockRef.current = null;
        alert(result.detail || result.error);
      }
    } catch (error) {
      transitionLockRef.current = null;
      alert("Geçiş isteği tamamlanamadı; tekrar deneyebilirsiniz.");
    }
  };
  const revealLeaderboard = () =>
    performHostTransition("reveal", revealLeaderboardRequest);
  const nextQuestion = () =>
    performHostTransition("next", nextQuestionRequest);
  const pauseGame = async () => {
    const result = await pauseGameRequest(roomPin, user.token);
    if (result.error || result.detail) alert(result.detail || result.error);
  };
  const resumeGame = async () => {
    const result = await resumeGameRequest(roomPin, user.token);
    if (result.error || result.detail) alert(result.detail || result.error);
  };
  const endGame = async () => {
    if (!confirm('Oyun sonlandırılsın mı? Mevcut skorlar final sonuç olarak korunacak.')) return;
    const result = await endGameRequest(roomPin, user.token);
    if (result.error || result.detail) alert(result.detail || result.error);
  };
  const closeRoom = async () => {
    if (!confirm('Oda kapatılsın mı? Oyuncular ayrılacak ve bu PIN ile yeniden oynanamayacak.')) return;
    const result = await closeRoomRequest(roomPin, user.token);
    if (result.status === 'room_closed') {
      closeSession();
      replaceMode(returnEvent ? 'events' : null);
    } else {
      alert(result.detail === 'event_quiz_not_completed'
        ? 'Bu oda etkinlik programına bağlı. Odayı kapatmadan önce quizi tamamlayın.'
        : result.detail || result.error || 'Oda kapatılamadı.');
    }
  };

  // Anonymous Player and read-only Display are allowed; Host/Admin still require authentication.
  if(!user && mode !== 'player' && mode !== 'display') return (
    <main className="qb-welcome">
      <div className="qb-welcome__shell">
        <section className="qb-welcome__intro">
          <div className="qb-home__identity"><h1 className="qb-home__brand">QuizBlast</h1><span className="qb-home__edition">Enterprise</span></div>
          <h2>Bilgiyi eğlenceye,<br />etkinliği deneyime dönüştür.</h2>
          <p>Yarışmalar ve etkileşimli etkinlikler tek platformda.</p>
          <div className="qb-welcome__guest">
            <p>Yarışmaya katılmak için üyelik gerekmiyor.</p>
            <button type="button" className="qb-welcome__button qb-welcome__button--primary" onClick={()=>navigateMode('player')}>🎮 PIN ile Üyeliksiz Katıl</button>
            <button type="button" className="qb-welcome__button" onClick={()=>navigateMode('display')}>📺 Üyeliksiz Display Bağlan</button>
          </div>
        </section>
        <section className="qb-welcome__card" aria-labelledby="qb-welcome-title">
          <h2 id="qb-welcome-title">{authMode==='login'?'Giriş Yap':'Kayıt Ol'}</h2>
          <label htmlFor="qb-auth-email">E-posta</label>
          <input id="qb-auth-email" placeholder="E-posta" value={authEmail} onChange={e=>setAuthEmail(e.target.value)} />
          <label htmlFor="qb-auth-password">Şifre</label>
          <input id="qb-auth-password" placeholder="Şifre" type="password" value={authPassword} onChange={e=>setAuthPassword(e.target.value)} />
          <button className="qb-welcome__button qb-welcome__button--primary" onClick={authMode==='login'?login:register}>{authMode==='login'?'Giriş Yap':'Kayıt Ol'}</button>
          <button className="qb-welcome__button" onClick={()=>setAuthMode(authMode==='login'?'register':'login')}>{authMode==='login'?'Hesap oluştur':'Giriş ekranına dön'}</button>
        </section>
      </div>
    </main>
  );
  if(!mode) return (
    <main className="qb-home">
      <div className="qb-home__shell">
        <header className="qb-home__header">
          <div className="qb-home__identity">
            <h1 className="qb-home__brand">QuizBlast</h1>
            <span className="qb-home__edition">Enterprise</span>
          </div>
          <nav className="qb-home__top-nav" aria-label="Üst navigasyon">
            <button type="button" onClick={()=>{navigateMode('host');loadQuizzes();}}>Yarışmalar</button>
            {pollEnabled === true && <button type="button" onClick={()=>window.location.assign('/?poll-host=1')}>Anketler</button>}
            <button type="button" onClick={()=>navigateMode('events')}>Etkinlikler</button>
          </nav>
          <div className="qb-home__profile">
            <span className="qb-home__account">{user.email}</span>
            <button className="qb-home__logout" onClick={logout}>Çıkış Yap</button>
          </div>
        </header>
        <section className="qb-home__hero" aria-labelledby="qb-home-hero-title">
          <div className="qb-home__hero-copy">
            <p className="qb-home__eyebrow">ETKİLEŞİMLİ ETKİNLİK PLATFORMU</p>
            <h2 id="qb-home-hero-title">QuizBlast <span>Enterprise</span></h2>
            <p className="qb-home__hero-tagline">Bilgiyi eğlenceye, etkinliği deneyime dönüştür.</p>
            <p className="qb-home__subtitle">{pollEnabled === true ? "Yarışmalar, canlı anketler ve etkileşimli etkinlikler tek platformda." : "Yarışmalar ve etkileşimli etkinlikler tek platformda."}</p>
            <div className="qb-home__hero-actions">
              <button type="button" className="qb-home__cta qb-home__cta--primary" onClick={()=>{navigateMode('host');loadQuizzes();}}>Hemen Başlat <span aria-hidden="true">→</span></button>
              <button type="button" className="qb-home__cta" onClick={()=>navigateMode('events')}>Etkinlik Oluştur</button>
            </div>
          </div>
          <div className="qb-home__hero-art" aria-hidden="true">
            <svg className="qb-home__device-art" viewBox="0 0 560 350" fill="none" focusable="false" xmlns="http://www.w3.org/2000/svg">
              <defs>
                <linearGradient id="qb-device-frame" x1="70" y1="30" x2="470" y2="300" gradientUnits="userSpaceOnUse"><stop stopColor="#34598f"/><stop offset="1" stopColor="#0f234a"/></linearGradient>
                <linearGradient id="qb-device-screen" x1="100" y1="70" x2="450" y2="270" gradientUnits="userSpaceOnUse"><stop stopColor="#fff"/><stop offset="1" stopColor="#e4efff"/></linearGradient>
              </defs>
              <circle cx="336" cy="170" r="156" fill="#60a5fa" opacity=".17"/>
              <circle cx="336" cy="170" r="125" stroke="#fff" strokeWidth="2" opacity=".8"/>
              <path d="M25 95l7-17 7 17 17 7-17 7-7 17-7-17-17-7 17-7Z" fill="#2563eb"/>
              <path d="M495 40l5-12 5 12 12 5-12 5-5 12-5-12-12-5 12-5Z" fill="#fff"/>
              <ellipse cx="286" cy="313" rx="245" ry="16" fill="#153c79" opacity=".15"/>
              <g transform="rotate(-5 259 160)">
                <rect x="43" y="28" width="425" height="258" rx="19" fill="url(#qb-device-frame)"/>
                <rect x="55" y="40" width="401" height="234" rx="10" fill="url(#qb-device-screen)"/>
                <rect x="55" y="40" width="401" height="39" rx="10" fill="#2563eb"/>
                <text x="75" y="65" fill="#fff" fontSize="16" fontWeight="800">QuizBlast</text>
                <rect x="343" y="52" width="92" height="17" rx="8.5" fill="#fff" opacity=".23"/>
                <rect x="80" y="92" width="350" height="75" rx="13" fill="#fff" stroke="#c8dcfa"/>
                <text x="255" y="115" fill="#173575" fontSize="11" textAnchor="middle" fontWeight="700">YARIŞMA EKRANI</text>
                <text x="255" y="150" fill="#2563eb" fontSize="32" textAnchor="middle" fontWeight="800">?</text>
                <rect x="80" y="180" width="170" height="32" rx="8" fill="#3478f6"/>
                <rect x="260" y="180" width="170" height="32" rx="8" fill="#805ad5"/>
                <rect x="80" y="222" width="170" height="32" rx="8" fill="#f59e42"/>
                <rect x="260" y="222" width="170" height="32" rx="8" fill="#2fa36b"/>
                <g fontSize="16" fontWeight="800" textAnchor="middle"><text x="165" y="202" fill="#071e3d">A</text><text x="345" y="202" fill="#fff">B</text><text x="165" y="244" fill="#102a43">C</text><text x="345" y="244" fill="#102a43">D</text></g>
                <path d="M19 286h474l-16 14H35Z" fill="#91a7c5"/>
                <path d="M212 286h88l-7 5h-74Z" fill="#d9e3f0"/>
              </g>
              <g transform="rotate(7 450 217)">
                <rect x="392" y="104" width="123" height="226" rx="23" fill="#102a54"/>
                <rect x="400" y="112" width="107" height="210" rx="16" fill="#f4f8ff"/>
                <rect x="432" y="119" width="43" height="7" rx="3.5" fill="#102a54"/>
                <text x="453" y="148" fill="#173575" fontSize="13" fontWeight="800" textAnchor="middle">QuizBlast</text>
                <rect x="410" y="161" width="87" height="48" rx="9" fill="#fff" stroke="#d2e5fb"/>
                <text x="453" y="194" fill="#2563eb" fontSize="25" fontWeight="800" textAnchor="middle">?</text>
                <rect x="410" y="219" width="87" height="17" rx="5" fill="#3478f6"/>
                <rect x="410" y="241" width="87" height="17" rx="5" fill="#805ad5"/>
                <rect x="410" y="263" width="87" height="17" rx="5" fill="#f59e42"/>
                <rect x="410" y="285" width="87" height="17" rx="5" fill="#2fa36b"/>
              </g>
            </svg>
          </div>
        </section>
        <h2 className="qb-home__section-title">Çalışma alanın</h2>
        <nav className="qb-home__grid qb-home__grid--modules" aria-label="QuizBlast ana menü">
          <button className="qb-home__module--quiz qb-home__action" aria-label="🎤 Host Game" onClick={()=>{navigateMode('host');loadQuizzes();}}><span aria-hidden="true" className="qb-home__icon"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" focusable="false"><path d="M17 7h14v15a7 7 0 0 1-14 0ZM17 11H9v5a9 9 0 0 0 9 9M31 11h8v5a9 9 0 0 1-9 9M24 29v10M15 40h18"/><path d="m24 11 2 4 4 .5-3 3 .7 4-3.7-2-3.7 2 .7-4-3-3 4-.5Z" fill="currentColor" stroke="none"/></svg></span><span>Host Game<small>Yarışma yönetimi</small></span><span className="qb-home__module-arrow" aria-hidden="true">→</span></button>
          {pollEnabled === true && <button className="qb-home__module--poll qb-home__action qb-home__action--poll" aria-label="📊 Poll Studio" onClick={()=>window.location.assign('/?poll-host=1')}><span aria-hidden="true" className="qb-home__icon"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" focusable="false"><path d="M7 6v35h35"/><rect x="13" y="23" width="6" height="12" rx="2"/><rect x="24" y="13" width="6" height="22" rx="2"/><rect x="35" y="5" width="6" height="30" rx="2"/></svg></span><span>Poll Studio<small>Canlı anketler</small></span><span className="qb-home__module-arrow" aria-hidden="true">→</span></button>}
          <button className="qb-home__module--event qb-home__action qb-home__action--event" aria-label="Etkinliklerim" onClick={()=>navigateMode('events')}><span aria-hidden="true" className="qb-home__icon"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" focusable="false"><rect x="5" y="7" width="38" height="35" rx="6"/><path d="M5 17h38M15 3v8M33 3v8M13 25h7m8 0h7M13 33h7m8 0h7"/></svg></span><span>Etkinliklerim<small>Event Studio</small></span><span className="qb-home__module-arrow" aria-hidden="true">→</span></button>
          <button className="qb-home__module--join qb-home__action" aria-label="🎮 Join Game" onClick={()=>navigateMode('player')}><span aria-hidden="true" className="qb-home__icon"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" focusable="false"><rect x="5" y="13" width="38" height="26" rx="10"/><path d="M12 26h12m-6-6v12M32 23h.1M37 29h.1"/></svg></span><span>Join Game<small>Yarışmaya katıl</small></span></button>
          <button className="qb-home__module--display qb-home__action" aria-label="📺 Display Screen" onClick={()=>navigateMode('display')}><span aria-hidden="true" className="qb-home__icon"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" focusable="false"><rect x="5" y="6" width="38" height="28" rx="4"/><path d="M24 34v8M15 42h18m-18-23 6 5 10-10"/></svg></span><span>Display Screen<small>Canlı gösterim</small></span></button>
          <button className="qb-home__module--admin qb-home__action" aria-label="🧠 Admin Panel" onClick={()=>{navigateMode('admin');loadQuizzes();}}><span aria-hidden="true" className="qb-home__icon"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" focusable="false"><rect x="6" y="6" width="15" height="15" rx="3"/><rect x="27" y="6" width="15" height="15" rx="3"/><rect x="6" y="27" width="15" height="15" rx="3"/><rect x="27" y="27" width="15" height="15" rx="3"/></svg></span><span>Admin Panel<small>İçerik yönetimi</small></span></button>
          <button className="qb-home__module--content qb-home__action" aria-label="📚 Hazır Soru Setleri" onClick={()=>navigateMode('content')}><span aria-hidden="true" className="qb-home__icon"><svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" focusable="false"><path d="M5 9c8-3 14-2 19 3v30c-5-5-11-6-19-3ZM43 9c-8-3-14-2-19 3v30c5-5 11-6 19-3M11 18l7 2m-7 6 7 2m12-8 7-2m-7 10 7-2"/></svg></span><span>Hazır Soru Setleri<small>Hazır içerikler</small></span></button>
        </nav>
        <footer className="qb-home__benefits" aria-label="Platform özellikleri">
          <div><strong>Canlı yarışmalar</strong><span>PIN ile katılım</span></div>
          {pollEnabled === true && <div><strong>Canlı anketler</strong><span>Anlık sonuçlar</span></div>}
          <div><strong>Etkinlik yönetimi</strong><span>Program ve sunumlar</span></div>
          <div><strong>İçerik yönetimi</strong><span>Quiz ve soru setleri</span></div>
        </footer>
      </div>
    </main>
  );
  if(mode==='events') return <EventStudio key={user.email} user={user} initialLiveEvent={returnEvent} onBack={()=>{setReturnEvent(null);navigateMode(null);}} onOpenHost={(session, eventId)=>{setReturnEvent(eventId || null);navigateMode('host');returnToRoom(session);}} onOpenDisplay={session=>{navigateMode('display');setRoomPin(session.pin);connectWebsocket(session.pin,'DISPLAY',user.token,session.instance_id);}} />;
  if(mode==='content') return <ContentLibrary onBack={()=>navigateMode(null)} onPlay={playPublishedSet} onCopy={copyPublishedSet} />;
  if(mode==='admin') return <AdminView styles={styles} admin={admin} {...{quizzes,selectedQuizId,setSelectedQuizId,selectedQuestions,importExcel,commitImport,importPreview,importing,importSummary,setMode:navigateMode}} />;
  if(restoringSession && !joined && hasActiveSession()) return <div style={styles.splash}><div style={styles.center}><h2>Odaya yeniden bağlanılıyor...</h2><button onClick={leaveGame} style={styles.mainButton}>Oyundan Çık</button></div></div>;
  if(reconnecting) return <div style={styles.splash}><div style={styles.center}><h2>Odaya yeniden bağlanılıyor...</h2><button onClick={leaveGame} style={styles.mainButton}>Oyundan Çık</button></div></div>;
  if(mode==='host' && user?.token && reportView && (!joined || gameOver)) return <QuizReports key={`${user.email}:${reportView.instanceId || 'history'}`} token={user.token} instanceId={reportView.instanceId} onBack={()=>setReportView(null)} />;
  if(mode==='host'&&!joined) return <HostSetup onReports={()=>setReportView({})} {...{quizzes,selectedQuizId,setSelectedQuizId,loadSelectedQuestions,finalLimit,setFinalLimit,createRoom,selectedQuestions,setMode:navigateMode,styles,hostRooms,hostRoomsError,returnToRoom}} />;
  if(mode==='player'&&!joined) return <JoinScreen {...{roomPin,setRoomPin,name,setName,joinRoom,setMode:navigateMode}}styles={styles} />;
  if(programRoom && !joined) return <p role="status">Quiz Display bağlanıyor…</p>;
  if(mode==='display'&&!joined) return <DisplayConnect ownerSignedIn={Boolean(user?.token)} {...{roomPin,setRoomPin,connectDisplay,setMode:navigateMode}} styles={styles}/>;

return (
  <div className={`qb-game-shell${mode === "display" ? " qb-display-shell" : mode === "host" ? " qb-host-shell" : ""}`} style={programRoom ? { ...styles.app, minHeight: 0 } : styles.app}>
  <StageViewport enabled={!programRoom && (mode === "host" || mode === "display")} preferenceScope={mode === "display" ? "quiz-display" : undefined} header={
    <div className="qb-stage__game-header" style={styles.topbar}>
      <h1>{mode === "display" ? "📺 QuizBlast Display" : "QuizBlast 🚀"}</h1>
      <h2>PIN: {roomPin}</h2>
      <QuestionProgress active={Boolean(question) && !gameOver} index={currentQuestionIndex}
        total={totalQuestions || selectedQuestions.length} isSnapshot={questionIsSnapshot} preparationSeconds={preparationSeconds} />

      {roomPin && (mode === "host" || mode === "display") && (
        <JoinQrPopup roomPin={roomPin} joinUrl={`${APP_URL}?pin=${roomPin}`} players={visiblePlayers} dismissOnStart={Boolean(question) || gameOver}
          onStart={mode === "host" && joined && !question && !gameOver ? startGame : undefined}
          starting={startingGame} />
      )}

      {mode === "host" && joined && (
        <button onClick={showDisplayKey} style={styles.hostButton}>Display Anahtarı</button>
      )}

      {mode === "host" && !question && !gameOver && (
        <button onClick={startGame} disabled={startingGame} style={styles.hostButton}>
          ▶ Oyunu Başlat
        </button>
      )}

      {mode === "host" && question && !questionResult && !paused && (
        <button onClick={pauseGame} style={styles.hostButton}>
          ⏸ Oyunu Duraklat
        </button>
      )}

      {mode === "host" && question && !questionResult && paused && (
        <button onClick={resumeGame} style={styles.hostButton}>
          ▶ Devam Et
        </button>
      )}

      {mode === "host" && joined && !gameOver && (question || questionResult) && (
        <button onClick={endGame} style={{...styles.hostButton, background:'var(--qb-danger)', color:'white'}}>
          🏁 Oyunu Sonlandır
        </button>
      )}

      {mode === "host" && joined && (
        <button onClick={closeRoom} style={{...styles.hostButton, background:'var(--qb-danger)', color:'white'}}>
          Odayı Kapat
        </button>
      )}

      {!programRoom && <button
        onClick={leaveGame}
        style={{
          ...styles.hostButton,
          background: "var(--qb-danger)",
          color: "white",
        }}
      >
        {returnEvent ? 'Canlı Programa Dön' : 'Oyundan Çık'}
      </button>}
    </div>
  }>
    <div style={styles.container}>
      {!question && !gameOver && mode === "player" && (
        <PlayerLobbyStage roomPin={roomPin} playerName={playerName} players={visiblePlayers} />
      )}

      {!question && !gameOver && mode !== "player" && (
        <div className={mode === "display" ? "qb-display-lobby" : mode === "host" ? "qb-host-lobby" : undefined} style={styles.waiting}>
          {mode === "display" && <p className="qb-display-lobby__brand">QuizBlast · Enterprise</p>}
          <h1>Oyuncular Bekleniyor...</h1>
          {mode === "display" && <>
            <div className="qb-display-lobby__summary">
              <div className="qb-display-lobby__metric"><span>Katılım PIN'i</span><strong>{roomPin}</strong></div>
              <div className="qb-display-lobby__metric"><span>Katılımcı sayısı</span><strong>{visiblePlayers.length}</strong></div>
            </div>
            <p className="qb-display-lobby__hint">Telefonunuzla yukarıdaki QR kodunu okutun veya PIN ile katılın.</p>
          </>}
          {visiblePlayers.map((p, i) => (
            <div key={i} className={mode === "display" ? "qb-display-lobby__player" : mode === "host" ? "qb-host-lobby__player" : undefined} style={styles.player}>
              👤 {p}
            </div>
          ))}
        </div>
      )}

      {gameOver && mode === "player" && (
        <PlayerGameOver
          podium={podium}
          visibleLeaderboard={visibleLeaderboard}
          finalLimit={finalLimit}
        />
      )}

      {gameOver && mode === "host" && !returnEvent && user?.token && (
        <div style={{textAlign:"center",margin:"20px 0"}}>
          <button className="qb-host-setup__action qb-host-setup__primary" onClick={()=>{
            const session=readInvitationCompatibleSession();
            if(session?.who==="HOST" && session.pin===roomPin && session.instanceId) setReportView({instanceId:session.instanceId});
            else setReportView({});
          }}>Sonuç Raporu</button>
        </div>
      )}
      {gameOver && mode !== "player" && (
        <GameOver
          display={mode === "display"}
          podium={podium}
          visibleLeaderboard={visibleLeaderboard}
          finalLimit={finalLimit}
          styles={styles}
        />
      )}

      {question && gameStage === 'question' && preparationSeconds > 0 && (
        <QuestionPreparation index={currentQuestionIndex} total={totalQuestions || selectedQuestions.length}
          remaining={preparationSeconds} paused={paused} />
      )}
      {question && !(gameStage === 'question' && preparationSeconds > 0) && (
        <QuestionGame
          question={question}
          questionImage={questionImage}
          questionImageAlt={questionImageAlt}
          timeLeft={timeLeft}
          questionDuration={questionDuration}
          answerCount={answerCount}
          totalPlayers={totalPlayers}
          mode={mode}
          playerName={playerName}
          options={options}
          sendAnswer={sendAnswer}
          answered={answered}
          answerStatus={answerStatus}
          paused={paused}
          questionResult={questionResult}
          gameStage={gameStage}
          optionColors={optionColors}
          visibleLeaderboard={visibleLeaderboard}
          nextQuestion={nextQuestion}
          revealLeaderboard={revealLeaderboard}
          currentQuestionIndex={currentQuestionIndex}
          totalQuestions={totalQuestions || selectedQuestions.length}
          styles={styles}
        />
      )}
    </div>
  </StageViewport>
  </div>
);
}


const styles={splash:{minHeight:'100vh',background:'linear-gradient(135deg,var(--qb-primary-700),var(--qb-primary-500))',display:'flex',justifyContent:'center',alignItems:'center',color:'white',fontFamily:'inherit',padding:16},center:{textAlign:'center'},logo:{fontSize:isMobile?42:64,marginBottom:10},subtitle:{fontSize:isMobile?18:22,marginBottom:30},mainButton:{display:'block',width:isMobile?'100%':320,padding:18,margin:'15px auto',fontSize:isMobile?18:22,borderRadius:18,border:'none',cursor:'pointer',fontWeight:'bold'},app:{minHeight:'100vh',background:'var(--qb-background)',fontFamily:'inherit'},topbar:{background:'var(--qb-primary-600)',color:'white',padding:16,textAlign:'center',display:'flex',flexWrap:'wrap',justifyContent:'center',alignItems:'center',gap:12},container:{maxWidth:1200,margin:'0 auto',padding:isMobile?12:20},card:{background:'var(--qb-surface)',color:'var(--qb-text-primary)',padding:isMobile?16:25,borderRadius:18,marginBottom:20,boxShadow:'var(--qb-shadow-2)'},input:{width:'100%',padding:14,marginBottom:12,fontSize:17,boxSizing:'border-box'},purpleButton:{padding:14,background:'var(--qb-primary-600)',color:'white',border:'none',borderRadius:12,fontSize:18,cursor:'pointer'},deleteButton:{padding:'8px 12px',background:'var(--qb-danger)',color:'white',border:'none',borderRadius:8,cursor:'pointer'},questionDetailCard:{display:'flex',flexDirection:isMobile?'column':'row',justifyContent:'space-between',alignItems:'flex-start',padding:16,borderBottom:'1px solid var(--qb-border)',gap:20},joinCard:{background:'var(--qb-surface)',color:'var(--qb-text-primary)',padding:isMobile?24:40,borderRadius:20,width:isMobile?'100%':350,textAlign:'center'},joinButton:{width:'100%',padding:15,background:'var(--qb-primary-600)',color:'white',border:'none',fontSize:18,borderRadius:10},hostButton:{padding:'12px 24px',border:'none',borderRadius:12,background:'var(--qb-surface)',color:'var(--qb-primary-700)',fontWeight:'bold',cursor:'pointer'},qrBox:{background:'var(--qb-surface)',padding:14,borderRadius:16,margin:10},waiting:{textAlign:'center',marginTop:isMobile?40:80},player:{fontSize:isMobile?22:28,margin:10},questionCard:{background:'var(--qb-surface)',borderRadius:20,padding:isMobile?18:30,textAlign:'center',marginBottom:20,boxShadow:'0 4px 12px rgba(0,0,0,0.15)'},questionImage:{maxWidth:'100%',maxHeight:isMobile?220:360,objectFit:'contain',borderRadius:18,margin:'20px auto',display:'block',boxShadow:'0 4px 14px rgba(0,0,0,0.18)'},previewImage:{maxWidth:260,maxHeight:160,objectFit:'contain',borderRadius:12,margin:'10px 0',display:'block',border:'1px solid var(--qb-border)'},timerCircle:{width:isMobile?90:120,height:isMobile?90:120,borderRadius:'50%',background:'var(--qb-primary-600)',color:'white',fontSize:isMobile?36:48,display:'flex',justifyContent:'center',alignItems:'center',margin:'20px auto'},progressOuter:{height:20,background:'var(--qb-border)',borderRadius:20,overflow:'hidden'},progressInner:{height:'100%',background:'var(--qb-primary-600)',transition:'1s linear'},answers:{display:'grid',gridTemplateColumns:isMobile?'1fr':'1fr 1fr',gap:16},answerButton:{color:'white',border:'none',padding:isMobile?24:40,fontSize:isMobile?20:28,borderRadius:20,minHeight:isMobile?110:180,cursor:'pointer',fontWeight:'bold'},answered:{marginTop:20,textAlign:'center',fontSize:24,color:'var(--qb-success)',fontWeight:'bold'},board:{background:'var(--qb-surface)',borderRadius:20,padding:20,marginTop:30},boardRow:{display:'flex',justifyContent:'space-between',padding:10,fontSize:isMobile?18:22,borderBottom:'1px solid var(--qb-border)'},gameOver:{textAlign:'center',marginTop:60},gameOverTitle:{fontSize:isMobile?42:64,color:'var(--qb-primary-700)'},podium:{display:'flex',flexDirection:isMobile?'column':'row',justifyContent:'center',alignItems:'center',gap:20,marginTop:40},podiumItem:{width:isMobile?'100%':220,borderRadius:20,color:'var(--qb-text-primary)',display:'flex',flexDirection:'column',justifyContent:'center',alignItems:'center',fontWeight:'bold',boxShadow:'0 4px 12px rgba(0,0,0,0.2)'},finalBoard:{background:'var(--qb-surface)',borderRadius:20,padding:20,marginTop:40},finalRow:{display:'flex',justifyContent:'space-between',padding:15,fontSize:isMobile?18:24,borderBottom:'1px solid var(--qb-border)'},
  liveStage: {
    width: "100%",
    maxWidth: 1600,
    margin: "0 auto",
    padding: isMobile ? 10 : 20
  },

  liveQuestionCard: {
    background: "white",
    borderRadius: 28,
    padding: isMobile ? 22 : 38,
    textAlign: "center",
    marginBottom: 24,
    boxShadow: "0 8px 24px rgba(0,0,0,0.18)",
    animation: "stagePop 0.55s ease-out"
  },

  liveQuestionText: {
    fontSize: isMobile ? 38 : 72,
    fontWeight: "900",
    lineHeight: 1.18,
    color: "var(--qb-text-primary)",
    marginBottom: 20
  },

  liveQuestionImage: {
    maxWidth: "100%",
    maxHeight: isMobile ? 220 : 420,
    objectFit: "contain",
    borderRadius: 20,
    margin: "10px auto 24px",
    display: "block",
    boxShadow: "0 5px 18px rgba(0,0,0,0.18)"
  },

  liveTimer: {
    width: isMobile ? 110 : 150,
    height: isMobile ? 110 : 150,
    borderRadius: "50%",
    background: "var(--qb-primary-600)",
    color: "white",
    fontSize: isMobile ? 46 : 70,
    display: "flex",
    justifyContent: "center",
    alignItems: "center",
    margin: "18px auto",
    fontWeight: "900",
    boxShadow: "0 6px 16px rgba(70,23,143,0.35)"
  },

  liveProgressOuter: {
    height: 24,
    background: "var(--qb-border)",
    borderRadius: 24,
    overflow: "hidden",
    marginTop: 12
  },

  liveProgressInner: {
    height: "100%",
    background: "var(--qb-primary-600)",
    transition: "1s linear"
  },

  liveAnswerCount: {
    marginTop: 14,
    fontSize: isMobile ? 18 : 24,
    fontWeight: "800"
  },

  liveOptionsGrid: {
    display: "grid",
    gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr",
    gap: isMobile ? 14 : 22,
    marginTop: 22,
    marginBottom: 26
  },

  liveOptionCard: {
    minHeight: isMobile ? 130 : 210,
    borderRadius: 24,
    color: "white",
    display: "flex",
    alignItems: "center",
    gap: 20,
    padding: isMobile ? 18 : 28,
    boxShadow: "0 8px 18px rgba(0,0,0,0.25)",
    animation: "optionEnter 0.7s ease-out both",
    transformOrigin: "center",
    fontWeight: "900"
  },

  liveOptionLetter: {
    width: isMobile ? 48 : 68,
    height: isMobile ? 48 : 68,
    borderRadius: "50%",
    background: "rgba(255,255,255,0.22)",
    display: "flex",
    justifyContent: "center",
    alignItems: "center",
    fontSize: isMobile ? 24 : 36,
    flexShrink: 0
  },

  liveOptionText: {
    fontSize: isMobile ? 28 : 44,
    lineHeight: 1.15,
    textAlign: "left"
  },

  liveResultCard: {
    background: "white",
    borderRadius: 28,
    padding: isMobile ? 22 : 34,
    marginTop: 24,
    marginBottom: 24,
    boxShadow: "0 8px 24px rgba(0,0,0,0.18)",
    animation: "resultReveal 0.65s ease-out"
  },

  liveResultTitle: {
    fontSize: isMobile ? 30 : 46,
    color: "var(--qb-primary-700)",
    textAlign: "center"
  },

  liveCorrectAnswer: {
    color: "white",
    padding: isMobile ? 20 : 30,
    borderRadius: 24,
    fontSize: isMobile ? 28 : 44,
    fontWeight: "900",
    marginBottom: 24,
    textAlign: "center",
    boxShadow: "0 6px 18px rgba(0,0,0,0.22)",
    animation: "correctPulse 0.8s ease-out"
  },

  correctAnswer: {
    color: "white",
    padding: 20,
    borderRadius: 16,
    fontSize: isMobile ? 22 : 28,
    fontWeight: "bold",
    marginBottom: 20,
    textAlign: "center"
  },

  resultRow: {
    marginBottom: 14
  },

  resultLabel: {
    marginBottom: 6,
    fontWeight: "bold"
  },

  liveResultLabel: {
    marginBottom: 8,
    fontWeight: "900",
    fontSize: isMobile ? 17 : 22
  },

  resultBarOuter: {
    width: "100%",
    height: 36,
    background: "var(--qb-surface-subtle)",
    borderRadius: 18,
    overflow: "hidden"
  },

  resultBarInner: {
    height: "100%",
    color: "white",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    fontWeight: "900",
    transition: "width 0.8s ease"
  },

  liveBoard: {
    background: "white",
    borderRadius: 24,
    padding: isMobile ? 18 : 26,
    marginTop: 24,
    boxShadow: "0 5px 18px rgba(0,0,0,0.14)",
    animation: "stagePop 0.55s ease-out"
  },

  liveBoardRow: {
    display: "flex",
    justifyContent: "space-between",
    padding: isMobile ? 12 : 16,
    fontSize: isMobile ? 20 : 28,
    borderBottom: "1px solid var(--qb-border)",
    fontWeight: "800"
  },

  podiumGold:{animation:'podiumRise .9s ease-out'},podiumSilver:{animation:'podiumRise 1.2s ease-out'},podiumBronze:{animation:'podiumRise 1.5s ease-out'}};
if(typeof document!=='undefined'&&!document.getElementById('quizblast-podium-keyframes')){const s=document.createElement('style'); s.id='quizblast-podium-keyframes'; s.innerText=`@keyframes podiumRise{0%{transform:translateY(80px) scale(.8);opacity:0}60%{transform:translateY(-10px) scale(1.05);opacity:1}100%{transform:translateY(0) scale(1);opacity:1}}`; document.head.appendChild(s);}
