import { useState, useEffect, useRef, useCallback } from 'react';
import { Room, RoomEvent, ConnectionState, Track, createLocalAudioTrack } from 'livekit-client';

import { backendUrl } from '@/lib/api';

const CONFIGURED_LIVEKIT_URL = process.env.NEXT_PUBLIC_LIVEKIT_URL || '';
const DEFAULT_LIVEKIT_URL = 'ws://localhost:7880';
const RECONNECT_BASE_MS = 1000;
const RECONNECT_MAX_MS = 30000;
const SPEAKING_IDLE_MS = 400;
const SILENCE_HOLD_MS = 250;

function isLoopbackUrl(url) {
    return /^wss?:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/.test(url || '');
}

export function resolveLiveKitUrl(tokenUrl) {
    if (CONFIGURED_LIVEKIT_URL && !isLoopbackUrl(CONFIGURED_LIVEKIT_URL)) {
        return CONFIGURED_LIVEKIT_URL;
    }
    if (tokenUrl && !isLoopbackUrl(tokenUrl)) {
        return tokenUrl;
    }
    return CONFIGURED_LIVEKIT_URL || tokenUrl || DEFAULT_LIVEKIT_URL;
}

// Persistent module-level room singleton to survive React StrictMode mount/unmount cycles
let sharedRoom = null;
let sharedLocalAudioTrack = null;
let isInitializing = false;
let disconnectTimer = null;
let reconnectTimer = null;
let speakingTimer = null;
let reconnectAttempt = 0;
let intentionalDisconnect = false;
let currentVisemeLevel = 0;
let currentInteractionState = 'idle';
const stateSubscribers = new Set();
const visemeSubscribers = new Set();
const remoteElements = new Set();

function notifySubscribers(stateUpdate) {
    if (stateUpdate.interactionState !== undefined) {
        if (stateUpdate.interactionState === currentInteractionState) {
            const { interactionState: _ignored, ...rest } = stateUpdate;
            if (Object.keys(rest).length === 0) return;
            stateSubscribers.forEach((cb) => cb(rest));
            return;
        }
        currentInteractionState = stateUpdate.interactionState;
    }
    stateSubscribers.forEach((cb) => cb(stateUpdate));
}

function setViseme(level) {
    currentVisemeLevel = level;
    visemeSubscribers.forEach((cb) => cb(level));
}

function clearSpeakingTimer() {
    if (speakingTimer) {
        clearTimeout(speakingTimer);
        speakingTimer = null;
    }
}

function scheduleSpeakingEnd(delayMs) {
    clearSpeakingTimer();
    speakingTimer = setTimeout(() => {
        speakingTimer = null;
        setViseme(0);
        if (sharedRoom?.state === ConnectionState.Connected) {
            notifySubscribers({ interactionState: 'listening' });
        }
    }, delayMs);
}

function clearReconnectTimer() {
    if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
    }
}

function scheduleReconnect() {
    if (intentionalDisconnect || stateSubscribers.size === 0 || reconnectTimer) {
        return;
    }
    const baseDelay = Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * 2 ** reconnectAttempt);
    const delay = Math.round(baseDelay * (0.5 + Math.random() * 0.5));
    reconnectAttempt += 1;
    reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        if (stateSubscribers.size > 0 && (!sharedRoom || sharedRoom.state === ConnectionState.Disconnected)) {
            getOrInitRoom();
        }
    }, delay);
}

async function refreshAudioDevices() {
    if (typeof Room.getLocalDevices !== 'function') return;
    try {
        const [inputs, outputs] = await Promise.all([
            Room.getLocalDevices('audioinput').catch(() => []),
            Room.getLocalDevices('audiooutput').catch(() => []),
        ]);
        notifySubscribers({ audioDevices: { inputs, outputs } });
    } catch {
        // Ignore device enumeration errors in restricted environments
    }
}

async function getOrInitRoom() {
    if (disconnectTimer) {
        clearTimeout(disconnectTimer);
        disconnectTimer = null;
    }
    clearReconnectTimer();

    if (sharedRoom && sharedRoom.state === ConnectionState.Connected) {
        return sharedRoom;
    }

    if (isInitializing) return null;
    isInitializing = true;

    try {
        notifySubscribers({ isConnecting: true });

        // 1. Fetch token
        const participantId = `user_${Date.now().toString(36)}`;
        // Goes through the server-side proxy, which adds the access key.
        const res = await fetch(`${backendUrl('/token')}?participant=${encodeURIComponent(participantId)}`);
        if (!res.ok) throw new Error('Failed to fetch token from backend');
        const { token, url } = await res.json();

        if (sharedRoom) {
            intentionalDisconnect = true;
            try {
                await sharedRoom.disconnect();
            } catch {
                // Ignore disconnect errors during reinit
            } finally {
                intentionalDisconnect = false;
            }
            sharedRoom = null;
        }

        // 2. Instantiate Room
        const room = new Room({
            adaptiveStream: false,
            dynacast: false,
            publishDefaults: {
                red: false,
                dtx: true,
            },
            audioCaptureDefaults: {
                // Bucket 1 (VOICE_REMEDIATION_PLAN.md): off, not on. The Rust
                // Endpointer's barge-in VAD is an adaptive-RMS detector
                // (speech_factor: 3.0 over a tracked noise floor) -- AGC
                // continuously re-normalises quiet ambient noise upward toward
                // a target level, compressing the exact room/speech gap that
                // ratio depends on. echoCancellation/noiseSuppression stay on;
                // AEC being present is why speaker-bleed self-interruption was
                // already ruled out as a cause.
                autoGainControl: false,
                echoCancellation: true,
                noiseSuppression: true,
            },
        });

        room
            .on(RoomEvent.Connected, () => {
                console.log('✅ Connected to LiveKit Room');
                reconnectAttempt = 0;
                clearReconnectTimer();
                notifySubscribers({
                    isConnected: true,
                    isConnecting: false,
                    interactionState: 'listening',
                    canPlaybackAudio: room.canPlaybackAudio ?? true,
                });
                refreshAudioDevices();
            })
            .on(RoomEvent.Reconnecting, () => {
                notifySubscribers({ isConnected: false, isConnecting: true });
            })
            .on(RoomEvent.Reconnected, () => {
                reconnectAttempt = 0;
                clearReconnectTimer();
                notifySubscribers({
                    isConnected: true,
                    isConnecting: false,
                    interactionState: 'listening',
                    canPlaybackAudio: room.canPlaybackAudio ?? true,
                });
            })
            .on(RoomEvent.Disconnected, () => {
                console.log('🔌 Disconnected from LiveKit Room');
                // A late event from a replaced room must not stop the new
                // room's microphone or remote audio.
                if (sharedRoom && sharedRoom !== room) return;
                clearSpeakingTimer();
                setViseme(0);
                remoteElements.forEach((el) => el.remove());
                remoteElements.clear();
                if (sharedLocalAudioTrack) {
                    sharedLocalAudioTrack.stop();
                    sharedLocalAudioTrack = null;
                }
                if (sharedRoom === room) {
                    sharedRoom = null;
                }
                notifySubscribers({ isConnected: false, isConnecting: false, interactionState: 'idle' });
                scheduleReconnect();
            })
            .on(RoomEvent.AudioPlaybackStatusChanged, () => {
                notifySubscribers({ canPlaybackAudio: room.canPlaybackAudio ?? true });
            })
            .on(RoomEvent.MediaDevicesChanged, () => {
                refreshAudioDevices();
            })
            .on(RoomEvent.ActiveDeviceChanged, (kind, deviceId) => {
                if (kind === 'audioinput') {
                    notifySubscribers({ activeInputDeviceId: deviceId || '' });
                } else if (kind === 'audiooutput') {
                    notifySubscribers({ activeOutputDeviceId: deviceId || '' });
                }
            })
            .on(RoomEvent.DataReceived, (payload, _participant, _kind, topic) => {
                if (topic !== 'visemes') return;
                try {
                    const viseme = JSON.parse(new TextDecoder().decode(payload));
                    if (typeof viseme.target_level !== 'number') return;
                    const level = Math.min(1, Math.max(0, viseme.target_level));
                    const isSilent = level < 0.05 || viseme.viseme_id === 'sil';
                    if (isSilent) {
                        setViseme(0);
                        if (speakingTimer) {
                            scheduleSpeakingEnd(SILENCE_HOLD_MS);
                        }
                    } else {
                        setViseme(level);
                        notifySubscribers({ interactionState: 'speaking' });
                        scheduleSpeakingEnd(SPEAKING_IDLE_MS);
                    }
                } catch {
                    // Drop malformed frame
                }
            })
            .on(RoomEvent.TrackSubscribed, (track) => {
                if (track.kind === Track.Kind.Audio || track.kind === 'audio') {
                    console.log('🔊 Subscribed to remote audio track:', track.sid);
                    const element = track.attach();
                    element.autoplay = true;
                    element.playsInline = true;
                    element.dataset.livekitRemoteAudio = 'true';
                    element.style.display = 'none';
                    document.body.appendChild(element);
                    remoteElements.add(element);
                }
            })
            .on(RoomEvent.TrackUnsubscribed, (track) => {
                track.detach().forEach((element) => {
                    remoteElements.delete(element);
                    element.remove();
                });
                // During barge-in track rotation transport_agent overlaps the
                // new track before unpublishing the old one, so only reset
                // speaking state when no remote audio track remains subscribed.
                if (remoteElements.size === 0) {
                    clearSpeakingTimer();
                    setViseme(0);
                    if (room.state === ConnectionState.Connected) {
                        notifySubscribers({ interactionState: 'listening' });
                    }
                }
            });

        // 3. Connect to SFU
        await room.connect(resolveLiveKitUrl(url), token, {
            autoSubscribe: true,
        });

        sharedRoom = room;
        notifySubscribers({ canPlaybackAudio: room.canPlaybackAudio ?? true });

        // 4. Create and publish local microphone track explicitly
        try {
            await room.startAudio();
            notifySubscribers({ canPlaybackAudio: room.canPlaybackAudio ?? true });
            if (sharedLocalAudioTrack) {
                sharedLocalAudioTrack.stop();
                sharedLocalAudioTrack = null;
            }

            const micTrack = await createLocalAudioTrack({
                echoCancellation: true,
                noiseSuppression: true,
                // See the matching comment on audioCaptureDefaults above --
                // must be set here too, since this is the call that actually
                // publishes the track.
                autoGainControl: false,
            });
            sharedLocalAudioTrack = micTrack;

            await room.localParticipant.publishTrack(micTrack, {
                name: 'microphone',
                source: Track.Source.Microphone,
                red: false,
                dtx: true,
            });

            console.log('🎙️ Microphone track created and published successfully');
            refreshAudioDevices();
        } catch (micErr) {
            console.warn('Microphone activation notice:', micErr);
        }

        return room;
    } catch (err) {
        console.error('WebRTC Connection Error:', err);
        notifySubscribers({ isConnected: false, isConnecting: false });
        scheduleReconnect();
        return null;
    } finally {
        isInitializing = false;
    }
}

function scheduleRoomTeardown() {
    if (stateSubscribers.size === 0) {
        clearReconnectTimer();
        disconnectTimer = setTimeout(() => {
            if (stateSubscribers.size === 0 && sharedRoom) {
                console.log('Tearing down idle LiveKit room...');
                clearSpeakingTimer();
                setViseme(0);
                if (sharedLocalAudioTrack) {
                    sharedLocalAudioTrack.stop();
                    sharedLocalAudioTrack = null;
                }
                intentionalDisconnect = true;
                try {
                    sharedRoom.disconnect();
                } finally {
                    intentionalDisconnect = false;
                    sharedRoom = null;
                }
            }
        }, 1000);
    }
}

export function useWebRTCVoice() {
    const connectedNow = sharedRoom?.state === ConnectionState.Connected;
    const [isConnected, setIsConnected] = useState(connectedNow);
    const [isConnecting, setIsConnecting] = useState(isInitializing);
    const [interactionState, setInteractionState] = useState(connectedNow ? 'listening' : 'idle'); // idle | listening | speaking
    const [canPlaybackAudio, setCanPlaybackAudio] = useState(sharedRoom?.canPlaybackAudio ?? true);
    const [audioDevices, setAudioDevices] = useState({ inputs: [], outputs: [] });
    const [activeInputDeviceId, setActiveInputDeviceId] = useState('');
    const [activeOutputDeviceId, setActiveOutputDeviceId] = useState('');
    const visemeRef = useRef(currentVisemeLevel);

    const startRecording = useCallback(async () => {
        setInteractionState('listening');
        if (sharedLocalAudioTrack && sharedLocalAudioTrack.isMuted) {
            await sharedLocalAudioTrack.unmute();
        }
    }, []);

    const stopRecording = useCallback(async () => {
        setInteractionState('idle');
        if (sharedLocalAudioTrack && !sharedLocalAudioTrack.isMuted) {
            await sharedLocalAudioTrack.mute();
        }
    }, []);

    const enableAudioPlayback = useCallback(async () => {
        if (!sharedRoom) return false;
        try {
            await sharedRoom.startAudio();
            const allowed = sharedRoom.canPlaybackAudio ?? true;
            notifySubscribers({ canPlaybackAudio: allowed });
            return allowed;
        } catch (err) {
            console.warn('Could not resume audio context:', err);
            return false;
        }
    }, []);

    const switchAudioDevice = useCallback(async (kind, deviceId) => {
        if (!sharedRoom || !deviceId) return false;
        try {
            const ok = await sharedRoom.switchActiveDevice(kind, deviceId);
            if (ok) {
                if (kind === 'audioinput') {
                    notifySubscribers({ activeInputDeviceId: deviceId });
                } else if (kind === 'audiooutput') {
                    notifySubscribers({ activeOutputDeviceId: deviceId });
                }
            }
            return ok;
        } catch (err) {
            console.warn(`Could not switch ${kind} device:`, err);
            return false;
        }
    }, []);

    useEffect(() => {
        const handleStateUpdate = (update) => {
            if (update.isConnected !== undefined) setIsConnected(update.isConnected);
            if (update.isConnecting !== undefined) setIsConnecting(update.isConnecting);
            if (update.interactionState !== undefined) setInteractionState(update.interactionState);
            if (update.canPlaybackAudio !== undefined) setCanPlaybackAudio(update.canPlaybackAudio);
            if (update.audioDevices !== undefined) setAudioDevices(update.audioDevices);
            if (update.activeInputDeviceId !== undefined) setActiveInputDeviceId(update.activeInputDeviceId);
            if (update.activeOutputDeviceId !== undefined) setActiveOutputDeviceId(update.activeOutputDeviceId);
        };
        const handleVisemeUpdate = (level) => {
            visemeRef.current = level;
        };

        stateSubscribers.add(handleStateUpdate);
        visemeSubscribers.add(handleVisemeUpdate);
        visemeRef.current = currentVisemeLevel;

        // Connect to room if not yet initiated
        if (!sharedRoom || sharedRoom.state === ConnectionState.Disconnected) {
            getOrInitRoom();
        } else if (sharedRoom.state === ConnectionState.Connected) {
            refreshAudioDevices();
        }

        return () => {
            stateSubscribers.delete(handleStateUpdate);
            visemeSubscribers.delete(handleVisemeUpdate);
            scheduleRoomTeardown();
        };
    }, []);

    // Autoplay Policy Fix: Resume AudioContext on any user gesture
    useEffect(() => {
        const handleInteraction = async () => {
            if (sharedRoom && sharedRoom.canPlaybackAudio === false) {
                try {
                    await sharedRoom.startAudio();
                    notifySubscribers({ canPlaybackAudio: sharedRoom.canPlaybackAudio ?? true });
                    console.log('🔊 AudioContext unlocked by user gesture');
                } catch (err) {
                    console.warn('Could not resume audio context:', err);
                }
            }
        };

        window.addEventListener('click', handleInteraction);
        window.addEventListener('touchstart', handleInteraction);
        window.addEventListener('keydown', handleInteraction);

        return () => {
            window.removeEventListener('click', handleInteraction);
            window.removeEventListener('touchstart', handleInteraction);
            window.removeEventListener('keydown', handleInteraction);
        };
    }, []);

    return {
        isConnected,
        isConnecting,
        state: interactionState,
        visemeRef,
        canPlaybackAudio,
        audioDevices,
        activeInputDeviceId,
        activeOutputDeviceId,
        enableAudioPlayback,
        switchAudioDevice,
        startRecording,
        stopRecording,
    };
}
