import { useEffect, useRef, useState } from "react";

import { API, WS } from "../services/api";
import { normalizeQuestionImage } from "../utils/questionImage";
import { remainingFromDeadline, localDeadlineFromMessage } from "../utils/gameClock";

export function useGameSession({
  persistSession = true,
  onQuestion,
  onQuestionResult,
  onGameOver,
  onCountdown,
  onHostUnauthorized,
  onRoomClosed,
} = {}) {
  const callbacksRef = useRef({
    onQuestion,
    onQuestionResult,
    onGameOver,
    onCountdown,
    onHostUnauthorized,
    onRoomClosed,
  });

  callbacksRef.current = {
    onQuestion,
    onQuestionResult,
    onGameOver,
    onCountdown,
    onHostUnauthorized,
    onRoomClosed,
  };

  const [roomPin, setRoomPin] = useState(
    () => new URLSearchParams(window.location.search).get("pin") || ""
  );
  const [name, setName] = useState("");
  const [playerName, setPlayerName] = useState("");
  const [joined, setJoined] = useState(false);
  const [socket, setSocket] = useState(null);
  const socketRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const connectionRef = useRef(null);
  const resumeConnectionRef = useRef(null);
  const pageSuspendedRef = useRef(false);
  const [reconnecting, setReconnecting] = useState(false);

  const [players, setPlayers] = useState([]);
  const [question, setQuestion] = useState(null);
  const [questionImage, setQuestionImage] = useState("");
  const [questionImageAlt, setQuestionImageAlt] = useState("");

  const [options, setOptions] = useState([]);
  const [leaderboard, setLeaderboard] = useState([]);
  const [currentQuestionIndex, setCurrentQuestionIndex] = useState(0);
  const [totalQuestions, setTotalQuestions] = useState(0);
  const [questionIsSnapshot, setQuestionIsSnapshot] = useState(false);
  const [questionResult, setQuestionResult] = useState(null);
  const [gameStage, setGameStage] = useState("lobby");
  const [timeLeft, setTimeLeft] = useState(0);
  const [questionDuration, setQuestionDuration] = useState(15);
  const [preparationSeconds, setPreparationSeconds] = useState(null);
  const authoritativeClockRef = useRef(false);
  const durationRef = useRef(15);
  const questionDeadlineRef = useRef(null);
  const countdownPreviousRef = useRef(null);
  const [answered, setAnswered] = useState(false);
  const [answerStatus, setAnswerStatus] = useState(null);
  const answerIndexRef = useRef(0);
  const [gameOver, setGameOver] = useState(false);
  const [paused, setPaused] = useState(false);
  const [answerCount, setAnswerCount] = useState(0);
  const [totalPlayers, setTotalPlayers] = useState(0);

  const resetGame = () => {
    setJoined(false);
    setRoomPin("");
    setName("");
    setPlayerName("");
    setPlayers([]);
    setQuestion(null);
    setQuestionImage("");
    setQuestionImageAlt("");
    setOptions([]);
    setLeaderboard([]);
    setQuestionResult(null);
    setGameStage("lobby");
    setTimeLeft(0);
    setQuestionDuration(15);
    setPreparationSeconds(null);
    authoritativeClockRef.current = false;
    questionDeadlineRef.current = null;
    countdownPreviousRef.current = null;
    setAnswered(false);
    setAnswerStatus(null);
    answerIndexRef.current = 0;
    setGameOver(false);
    setPaused(false);
    setAnswerCount(0);
    setTotalPlayers(0);
    setCurrentQuestionIndex(0);
    setTotalQuestions(0);
    setQuestionIsSnapshot(false);
  };

  const closeSocket = () => {
    connectionRef.current = null;
    resumeConnectionRef.current = null;
    clearTimeout(reconnectTimerRef.current);
    setReconnecting(false);
    const activeSocket = socketRef.current;

    if (activeSocket) {
      try {
        activeSocket.close();
      } catch (error) {
        console.error("WebSocket close error", error);
      }
    }

    socketRef.current = null;
    setSocket(null);
  };

  const closeSession = () => {
    closeSocket();
    if (persistSession) sessionStorage.removeItem("quizblast_active_session");
    if (persistSession) localStorage.removeItem("quizblast_active_session");
    resetGame();
  };

  const connectWebsocket = (pin, who, hostToken, expectedInstanceId, programDisplayKey, roomDisplayKey) => {
    closeSocket();
    const connection = { pin, who, hostToken, expectedInstanceId, instanceId: null, attempt: 0 };
    connectionRef.current = connection;
    setJoined(false);
    setPlayerName(who);

    const open = async () => {
    if (pageSuspendedRef.current || connectionRef.current !== connection) return;
    if (!connection.instanceId) {
      try {
        const response = await fetch(`${API}/room-instance/${pin}`);
        if (!response.ok) {
          if (response.status === 404) {
            if (expectedInstanceId) {
              closeSession();
              callbacksRef.current.onRoomClosed?.();
            } else {
              connectionRef.current = null;
              setReconnecting(false);
              alert("Oda bulunamadı. PIN kontrol et.");
            }
            return;
          }
          throw new Error(`room_instance_http_${response.status}`);
        }
        const data = await response.json();
        if (expectedInstanceId && data.instance_id !== expectedInstanceId) {
          closeSession();
          callbacksRef.current.onRoomClosed?.();
          return;
        }
        connection.instanceId = data.instance_id;
      } catch (error) {
        if (connectionRef.current !== connection) return;
        setReconnecting(true);
        reconnectTimerRef.current = setTimeout(open, 3000);
        return;
      }
    }
    if (pageSuspendedRef.current || connectionRef.current !== connection) return;
    const playerKey = `quizblast_player_${connection.instanceId}_${who}`;
    let playerToken = localStorage.getItem(playerKey);

    let displayProtocol;
    if (who === "DISPLAY") {
      if (programDisplayKey) displayProtocol = ["quizblast-program", programDisplayKey];
      else if (hostToken) displayProtocol = ["quizblast-display-owner", hostToken];
      else {
        const key = `quizblast_display_${connection.instanceId}`;
        const secret = roomDisplayKey || sessionStorage.getItem(key);
        if (secret) {
          sessionStorage.setItem(key, secret);
          displayProtocol = ["quizblast-display", secret];
        }
      }
    }
    const ws = new WebSocket(
      `${WS}/ws/${pin}/${encodeURIComponent(who)}?instance=${connection.instanceId}`,
      who === "HOST" && hostToken
        ? ["quizblast-host", hostToken]
        : displayProtocol ? displayProtocol
        : who !== "DISPLAY" && playerToken
          ? ["quizblast-player", playerToken]
          : undefined
    );

    ws.onopen = () => {
      connection.attempt = 0;
      setReconnecting(false);
    };

    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);

      if (data.type === "join_error") {
        connectionRef.current = null;
        clearTimeout(reconnectTimerRef.current);
        setReconnecting(false);
        if (data.reason !== "host_unauthorized") {
          if (persistSession) sessionStorage.removeItem("quizblast_active_session");
          if (persistSession) localStorage.removeItem("quizblast_active_session");
        }
        if (data.reason === "host_unauthorized") {
          callbacksRef.current.onHostUnauthorized?.();
        } else if (data.reason === "room_closed") {
          callbacksRef.current.onRoomClosed?.();
        } else if (data.reason === "room_instance_mismatch") {
          callbacksRef.current.onRoomClosed?.();
        } else {
        alert(
          data.reason === "invalid_name" ? "Oyuncu adı 1–24 karakter olmalı; görünmez veya kontrol karakterleri ve ayrılmış adlar kullanılamaz."
            : data.reason === "room_full" ? "Oda kapasitesi doldu. Etkinlik yöneticisine danış."
            : data.reason === "display_unauthorized" ? "Display yetkisi geçersiz. Host tarafından verilen Display anahtarı gerekli."
            : data.reason === "display_in_use" ? "Bu odada zaten bir Display bağlı."
            : data.reason === "duplicate_name"
            ? "Bu isim zaten odada. Farklı bir isim gir."
            : data.reason === "room_not_found"
              ? "Oda bulunamadı. PIN kontrol et."
              : data.reason === "player_unauthorized"
                ? "Oyuncu oturumu doğrulanamadı. Önceki oyun anahtarı gerekli."
              : "Geçersiz giriş."
        );
        }

        setJoined(false);
        socketRef.current = null;
        setSocket(null);

        try {
          ws.close();
        } catch (error) {
          console.error("WebSocket close error", error);
        }

        return;
      }

      if (data.type === "player_session") {
        localStorage.setItem(playerKey, data.token);
      }

      if (data.type === "room_closed") {
        closeSession();
        callbacksRef.current.onRoomClosed?.();
        return;
      }

      if (data.type === "players") {
        setJoined(true);
        setPlayers(data.players);
        if (persistSession) sessionStorage.setItem("quizblast_active_session", JSON.stringify({ pin, who, instanceId: connection.instanceId }));
        if (persistSession) localStorage.setItem("quizblast_active_session", JSON.stringify({ pin, who, instanceId: connection.instanceId }));

        setTotalPlayers(
          data.players.filter(
            (player) =>
              player !== "HOST" &&
              player !== "DISPLAY"
          ).length
        );
      }

      if (data.type === "question") {
        callbacksRef.current.onQuestion?.();

        setQuestionResult(null);
        setGameStage("question");
        setQuestion(data.question);
        setQuestionImage(normalizeQuestionImage(data.image_url));
        setQuestionImageAlt(data.image_alt_text || "");
        setOptions(data.options);
        setCurrentQuestionIndex(data.index || 0);
        answerIndexRef.current = data.index || 0;
        setAnswerStatus(data.answer_pending ? "pending" : null);
        setTotalQuestions(data.question_count || 0);
        setQuestionIsSnapshot(data.is_snapshot === true);
        const duration = Number.isFinite(data.question_duration) && data.question_duration > 0
          ? data.question_duration : (data.is_snapshot !== true && Number.isFinite(data.time) && data.time > 0 ? data.time : 15);
        setQuestionDuration(duration);
        durationRef.current = duration;
        authoritativeClockRef.current = Number.isFinite(data.preparation_remaining);
        // A monotonic local deadline anchored to the server's absolute deadline
        // prevents browser timer callbacks from accumulating drift.
        const localDeadline = !data.paused
          ? localDeadlineFromMessage(data.deadline_epoch, data.server_time_epoch, performance.now(), data.time)
          : null;
        questionDeadlineRef.current = localDeadline;
        const initialSeconds = localDeadline !== null
          ? remainingFromDeadline(localDeadline, performance.now())
          : Math.ceil(data.time);
        const preparation = authoritativeClockRef.current ? (data.paused ? Math.ceil(data.preparation_remaining) : Math.max(0, initialSeconds - duration)) : null;
        const answerSeconds = authoritativeClockRef.current ? Math.min(duration, initialSeconds) : initialSeconds;
        setPreparationSeconds(preparation);
        countdownPreviousRef.current = answerSeconds;
        setTimeLeft(answerSeconds);
        setPaused(Boolean(data.paused));
        setAnswered(Boolean(data.answered));
        setGameOver(false);
        setAnswerCount(0);
      }

      if (data.type === "answer_status" && data.index === answerIndexRef.current) {
        setAnswerStatus(data.status === "accepted" ? null : data.status);
        setAnswered(data.status === "accepted");
      }

      if (data.type === "answer_count") {
        setAnswerCount(data.count);
      }

      if (data.type === "game_paused") {
        questionDeadlineRef.current = null;
        countdownPreviousRef.current = null;
        setPaused(true);
        const remaining = Math.ceil(data.remaining);
        setPreparationSeconds(authoritativeClockRef.current ? Math.max(0, remaining - durationRef.current) : null);
        setTimeLeft(authoritativeClockRef.current ? Math.min(durationRef.current, remaining) : remaining);
      }

      if (data.type === "question_result") {
        questionDeadlineRef.current = null;
        countdownPreviousRef.current = null;
        setTimeLeft(0);
        setPreparationSeconds(authoritativeClockRef.current ? 0 : null);
        callbacksRef.current.onQuestionResult?.();
        setQuestionResult(data);
        setGameStage("result");
      }

      if (data.type === "game_stage") setGameStage(data.phase);

      if (data.type === "leaderboard") {
        // Ranking updates do not change the current presentation stage.
        setLeaderboard(data.scores);
      }

      if (data.type === "game_over") {
        callbacksRef.current.onGameOver?.();

        setQuestion(null);
        setQuestionImage("");
    setQuestionImageAlt("");
        setOptions([]);
        setGameOver(true);
        setGameStage("completed");
      }
    };

    ws.onclose = (event) => {
      if (socketRef.current === ws) {
        socketRef.current = null;
        setSocket(null);
        setJoined(false);
        setTimeLeft(0);
        if (event.code === 4001 && who === "DISPLAY") {
          // A verified successor owns the projection. Keep its saved session intact.
          connectionRef.current = null;
          clearTimeout(reconnectTimerRef.current);
          setReconnecting(false);
          return;
        }
        if (connectionRef.current === connection && !pageSuspendedRef.current) {
          setReconnecting(true);
          const delay = Math.min(1000 * 2 ** connection.attempt, 5000);
          connection.attempt += 1;
          reconnectTimerRef.current = setTimeout(open, delay);
        }
      }
    };

    ws.onerror = (error) => {
      console.error("WebSocket error", error);
    };

    socketRef.current = ws;
    setSocket(ws);
    };
    resumeConnectionRef.current = open;
    open();
  };

  const sendAnswer = (answerIndex) => {
    const activeSocket = socketRef.current || socket;

    if (
      !activeSocket ||
      activeSocket.readyState !== WebSocket.OPEN ||
      answered ||
      answerStatus === "pending" ||
      paused ||
      preparationSeconds > 0 ||
      timeLeft <= 0
    ) {
      return;
    }

    activeSocket.send(
      JSON.stringify({
        type: "answer",
        answer: answerIndex,
        index: currentQuestionIndex,
        timeLeft,
      })
    );

    setAnswerStatus("pending");
  };

  useEffect(() => {
    if (!joined || paused || gameStage !== "question") return;
    const tick = () => {
      const deadline = questionDeadlineRef.current;
      if (deadline === null) return;
      const total = remainingFromDeadline(deadline, performance.now());
      if (authoritativeClockRef.current) setPreparationSeconds(Math.max(0, total - durationRef.current));
      const next = authoritativeClockRef.current ? Math.min(durationRef.current, total) : total;
      const previous = countdownPreviousRef.current;
      if (previous !== null && next < previous && next >= 1 && next <= 5) {
        callbacksRef.current.onCountdown?.();
      }
      countdownPreviousRef.current = next;
      setTimeLeft(current => current === next ? current : next);
    };
    tick();
    const timer = setInterval(tick, 150);
    return () => clearInterval(timer);
  }, [joined, paused, gameStage]);

  useEffect(() => {
    const onPageHide = () => {
      pageSuspendedRef.current = true;
      clearTimeout(reconnectTimerRef.current);
      const ws = socketRef.current;
      socketRef.current = null;
      if (ws) ws.close();
    };
    const onPageShow = (event) => {
      if (!pageSuspendedRef.current) return;
      pageSuspendedRef.current = false;
      if (connectionRef.current && resumeConnectionRef.current) {
        setReconnecting(true);
        resumeConnectionRef.current();
      }
    };
    window.addEventListener('pagehide', onPageHide);
    window.addEventListener('pageshow', onPageShow);
    return () => {
      window.removeEventListener('pagehide', onPageHide);
      window.removeEventListener('pageshow', onPageShow);
      connectionRef.current = null;
      clearTimeout(reconnectTimerRef.current);
      const activeSocket = socketRef.current;

      if (activeSocket) {
        try {
          activeSocket.close();
        } catch (error) {
          console.error(
            "WebSocket close error",
            error
          );
        }
      }
    };
  }, []);

  return {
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
    resetGame,
    closeSession,
  };
}
