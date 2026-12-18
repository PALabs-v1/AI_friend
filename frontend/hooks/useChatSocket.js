'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { backendWsUrl } from '@/lib/api';

// Reconnect with the same exponential-backoff-plus-jitter shape
// useWebRTCVoice.js's LiveKit room already assumes for its own connection --
// a text chat left open in a background tab should recover the same way a
// dropped voice call does, not require a manual page reload.
const RECONNECT_BASE_MS = 1000;
const RECONNECT_MAX_MS = 30000;

let nextTurnSeq = 0;
function uniqueTurnId(prefix) {
    nextTurnSeq += 1;
    return `${prefix}-${Date.now()}-${nextTurnSeq}`;
}

export function computeReconnectDelay(attempt, randomFn = Math.random) {
    const baseDelay = Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * 2 ** attempt);
    const jitterFactor = 0.5 + randomFn() * 0.5;
    return Math.round(baseDelay * jitterFactor);
}

export function appendChunk(priorContent, chunk) {
    if (!chunk) return priorContent;
    if (!priorContent) return chunk;
    const noSpaceAfter = /[\s(\[{"'‘“]$/.test(priorContent);
    const noSpaceBefore = /^(?:\s|[,.;:!?)\]}\u2026%’”]|'(?:s|t|ll|ve|re|d|m)\b)/i.test(chunk);
    return `${priorContent}${noSpaceAfter || noSpaceBefore ? '' : ' '}${chunk}`;
}

export function mergeChatOutput(prev, output) {
    if (output?.role === 'user') {
        if (!output.content) return prev;
        const turnId = output.turn_id || uniqueTurnId('spoken');
        if (prev.some((m) => m.role === 'user' && m.turnId === turnId)) {
            return prev;
        }
        return [
            ...prev,
            {
                turnId,
                role: 'user',
                content: output.content,
                done: true,
                timestamp: output.timestamp,
            },
        ];
    }

    const turnId = output.turn_id || uniqueTurnId('untracked');
    const idx = prev.findIndex((m) => m.role === 'friend' && m.turnId === turnId);
    const priorContent = idx >= 0 ? prev[idx].content : '';
    const accumulated = appendChunk(priorContent, output.content);
    const entry = {
        turnId,
        role: 'friend',
        // The done message's full_response is the canonical text -- prefer
        // it over the client-side accumulation so a dropped chunk (a NAK'd
        // redelivery, a message that arrived out of order) can't leave the
        // rendered transcript permanently short of what was actually said.
        content: output.done && output.full_response ? output.full_response : accumulated,
        done: output.done,
        proactive: !!output.proactive,
        error: output.generation_error || null,
        timestamp: output.timestamp,
    };
    if (idx >= 0) {
        const next = [...prev];
        next[idx] = entry;
        return next;
    }
    return [...prev, entry];
}

export function useChatSocket() {
    const [messages, setMessages] = useState([]);
    const [connected, setConnected] = useState(false);
    const [error, setError] = useState(null);
    const wsRef = useRef(null);
    const reconnectAttempt = useRef(0);
    const reconnectTimer = useRef(null);

    useEffect(() => {
        // Per-run flag, not a ref: StrictMode mounts, unmounts and mounts
        // again, and a shared ref reset by the second mount would let the
        // first run's pending ticket fetch open a socket nothing closes.
        let cancelled = false;

        function scheduleReconnect() {
            if (cancelled) return;
            const delay = computeReconnectDelay(reconnectAttempt.current);
            reconnectAttempt.current += 1;
            reconnectTimer.current = setTimeout(connect, delay);
        }

        async function connect() {
            let ws;
            try {
                // Each attempt mints a fresh single-use ticket; a ticket from
                // an earlier attempt is already spent or expired.
                const url = await backendWsUrl('/api/chat/ws');
                if (cancelled) return;
                ws = new WebSocket(url);
            } catch {
                setError('Could not open a chat connection.');
                scheduleReconnect();
                return;
            }
            wsRef.current = ws;

            ws.onopen = () => {
                reconnectAttempt.current = 0;
                setConnected(true);
                setError(null);
            };

            ws.onmessage = (event) => {
                let output;
                try {
                    output = JSON.parse(event.data);
                } catch {
                    return;
                }
                setMessages((prev) => mergeChatOutput(prev, output));
            };

            ws.onerror = () => {
                setError('Chat connection error.');
            };

            ws.onclose = () => {
                if (wsRef.current === ws) {
                    wsRef.current = null;
                    setConnected(false);
                }
                scheduleReconnect();
            };
        }

        connect();

        return () => {
            cancelled = true;
            if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
            wsRef.current?.close();
        };
    }, []);

    const sendMessage = useCallback((text) => {
        const trimmed = text.trim();
        if (!trimmed) return false;
        const ws = wsRef.current;
        if (!ws || ws.readyState !== WebSocket.OPEN) {
            setError('Not connected -- your friend will see this once the connection is back.');
            return false;
        }
        setMessages((prev) => [
            ...prev,
            { turnId: uniqueTurnId('local'), role: 'user', content: trimmed, done: true },
        ]);
        ws.send(trimmed);
        return true;
    }, []);

    return { messages, connected, error, sendMessage };
}
