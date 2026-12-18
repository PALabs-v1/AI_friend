'use client';

import { useEffect, useState, useRef } from 'react';
import Link from 'next/link';
import AssistantCircle from '../components/AssistantCircle';
import { useWebRTCVoice } from '../hooks/useWebRTCVoice';
import { motion, AnimatePresence } from 'framer-motion';
import { backendUrl } from '../lib/api';

export default function Home() {
    const {
        isConnected,
        isConnecting,
        state,
        visemeRef,
        canPlaybackAudio,
        audioDevices,
        activeInputDeviceId,
        activeOutputDeviceId,
        enableAudioPlayback,
        switchAudioDevice,
    } = useWebRTCVoice();
    const [visionSource, setVisionSource] = useState('screen'); // screen | camera
    const [visionError, setVisionError] = useState(null);
    const [localPreviewEnabled, setLocalPreviewEnabled] = useState(false);
    const [previewError, setPreviewError] = useState(null);
    const [devicesOpen, setDevicesOpen] = useState(false);
    const videoRef = useRef(null);

    // Local browser camera preview is opt-in so Observer 2 does not contend
    // with the host vision_agent for single-reader webcams (e.g. /dev/video0).
    useEffect(() => {
        if (visionSource !== 'camera' || !localPreviewEnabled) {
            if (videoRef.current?.srcObject) {
                videoRef.current.srcObject.getTracks().forEach((t) => t.stop());
                videoRef.current.srcObject = null;
            }
            return undefined;
        }

        let cancelled = false;
        let activeStream = null;
        const videoEl = videoRef.current;

        async function attachPreview() {
            if (!navigator?.mediaDevices?.getUserMedia) {
                if (!cancelled) {
                    setPreviewError('Browser camera preview requires HTTPS or localhost.');
                    setLocalPreviewEnabled(false);
                }
                return;
            }
            try {
                const stream = await navigator.mediaDevices.getUserMedia({ video: true });
                if (cancelled) {
                    stream.getTracks().forEach((t) => t.stop());
                    return;
                }
                activeStream = stream;
                if (videoRef.current) {
                    videoRef.current.srcObject = stream;
                    setPreviewError(null);
                } else {
                    stream.getTracks().forEach((t) => t.stop());
                }
            } catch (err) {
                if (!cancelled) {
                    const detail =
                        err?.name === 'NotReadableError'
                            ? 'Camera busy (in use by host vision agent).'
                            : err?.message || 'Camera preview unavailable.';
                    setPreviewError(detail);
                    setLocalPreviewEnabled(false);
                }
            }
        }

        attachPreview();

        return () => {
            cancelled = true;
            if (activeStream) {
                activeStream.getTracks().forEach((t) => t.stop());
            }
            if (videoEl?.srcObject) {
                videoEl.srcObject.getTracks().forEach((t) => t.stop());
                videoEl.srcObject = null;
            }
        };
    }, [visionSource, localPreviewEnabled]);

    // Handle Backend Vision Toggle
    const toggleVision = async (source) => {
        try {
            // Through the server-side proxy so the access key is attached;
            // a bare call to the backend was rejected once a key was set.
            const res = await fetch(`${backendUrl('/vision/toggle')}?source=${encodeURIComponent(source)}`, {
                method: 'POST',
            });
            if (res.ok) {
                setVisionError(null);
                setPreviewError(null);
                setVisionSource(source);
                if (source !== 'camera') {
                    setLocalPreviewEnabled(false);
                }
            } else {
                // M14: the backend rejected the switch (e.g. 500) - UI state
                // was never optimistically changed above, so there is
                // nothing to roll back, but silently doing nothing here left
                // the user with no signal the toggle didn't take effect.
                console.error(`Vision toggle to '${source}' failed: HTTP ${res.status}`);
                setVisionError(`Could not switch to ${source === 'camera' ? 'Observer 2' : 'Observer 1'}.`);
            }
        } catch (err) {
            console.error('Failed to toggle vision:', err);
            setVisionError('Vision backend unreachable.');
        }
    };

    useEffect(() => {
        if (!visionError) return;
        const timer = setTimeout(() => setVisionError(null), 4000);
        return () => clearTimeout(timer);
    }, [visionError]);

    const hasAudioDevices =
        (audioDevices?.inputs?.length || 0) > 0 || (audioDevices?.outputs?.length || 0) > 0;

    return (
        <main className="flex h-screen flex-col items-center justify-center bg-black overflow-hidden relative font-sans">
            {/* Atmospheric Layers */}
            <div className="atmosphere" />
            <div className="noise-overlay" />

            {/* Status Bar */}
            <div className={`absolute top-6 left-6 flex items-center gap-3 z-50 transition-opacity duration-500 ${isConnected || isConnecting ? 'opacity-100' : 'opacity-30'}`}>
                <div
                    className={`w-1.5 h-1.5 rounded-full ${
                        isConnected
                            ? 'bg-cyan-500 shadow-[0_0_10px_rgba(0,245,255,0.5)]'
                            : isConnecting
                              ? 'bg-amber-500'
                              : 'bg-red-500'
                    } animate-pulse`}
                />
                <span className="text-[9px] text-white/50 font-mono tracking-[0.3em] uppercase">
                    {isConnected ? 'Neural Bridge Active' : isConnecting ? 'Initializing Link...' : 'Signal Lost'}
                </span>
                {isConnected && !canPlaybackAudio && (
                    <button
                        type="button"
                        onClick={enableAudioPlayback}
                        className="glass-pill text-amber-300 border-amber-400/30"
                    >
                        Enable Audio
                    </button>
                )}
            </div>

            {/* Vision Controls */}
            <div className="absolute top-6 right-6 flex gap-3 z-50">
                <button
                    onClick={() => toggleVision('screen')}
                    className={`glass-pill ${visionSource === 'screen' ? 'active-pill' : ''}`}
                >
                    Observer 1
                </button>
                <button
                    onClick={() => toggleVision('camera')}
                    className={`glass-pill ${visionSource === 'camera' ? 'active-pill' : ''}`}
                >
                    Observer 2
                </button>
            </div>

            {/* Vision Toggle Error Banner */}
            <AnimatePresence>
                {visionError && (
                    <motion.div
                        initial={{ opacity: 0, y: -10 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -10 }}
                        className="absolute top-20 right-6 z-50 px-4 py-2 rounded-xl bg-red-500/10 border border-red-500/20 backdrop-blur-xl text-red-300 text-[10px] tracking-wide"
                    >
                        {visionError}
                    </motion.div>
                )}
            </AnimatePresence>

            {/* Webcam Status / Optional Local Preview (Holographic) */}
            <AnimatePresence>
                {visionSource === 'camera' && (
                    <motion.div
                        initial={{ opacity: 0, x: 50, filter: 'blur(20px)' }}
                        animate={{ opacity: 1, x: 0, filter: 'blur(0px)' }}
                        exit={{ opacity: 0, x: 20, filter: 'blur(10px)' }}
                        className="absolute bottom-20 right-6 w-64 h-40 rounded-3xl border border-white/10 overflow-hidden bg-white/5 backdrop-blur-2xl z-40 shadow-2xl flex flex-col justify-between p-3"
                    >
                        {localPreviewEnabled && (
                            <video
                                ref={videoRef}
                                autoPlay
                                playsInline
                                muted
                                className="absolute inset-0 w-full h-full object-cover grayscale opacity-40 hover:opacity-60 transition-opacity duration-700"
                            />
                        )}
                        <div className="relative z-10 flex items-center justify-between gap-2">
                            <span className="text-[7px] text-white/40 uppercase tracking-[0.35em]">
                                Visual Stream :: Cam
                            </span>
                            <button
                                type="button"
                                onClick={() => {
                                    setPreviewError(null);
                                    setLocalPreviewEnabled((prev) => !prev);
                                }}
                                className="px-2 py-0.5 rounded-full border border-white/15 bg-black/40 text-[8px] text-white/70 uppercase tracking-wider hover:bg-white/10"
                            >
                                {localPreviewEnabled ? 'Hide' : 'Preview'}
                            </button>
                        </div>
                        <div className="relative z-10 text-[10px] text-white/55 leading-snug">
                            {previewError ? (
                                <span className="text-amber-300">{previewError}</span>
                            ) : !localPreviewEnabled ? (
                                <span>Host camera active. Local preview off to avoid device contention.</span>
                            ) : null}
                        </div>
                        <div className="absolute inset-0 bg-gradient-to-t from-black/60 via-transparent to-transparent pointer-events-none" />

                        {/* Scanning Line Effect */}
                        <motion.div
                            animate={{ top: ['0%', '100%', '0%'] }}
                            transition={{ duration: 4, repeat: Infinity, ease: 'linear' }}
                            className="absolute left-0 w-full h-px bg-cyan-500/20 shadow-[0_0_15px_rgba(0,245,255,0.3)] pointer-events-none"
                        />
                    </motion.div>
                )}
            </AnimatePresence>

            {/* Main Interaction Circle */}
            <div className="relative flex items-center justify-center w-full h-full z-10">
                <AssistantCircle state={state} visemeRef={visemeRef} />
            </div>

            {/* Subtitles / Feedback */}
            <div className="absolute bottom-20 text-center max-w-lg px-8 z-20">
                <motion.p
                    animate={state === 'listening' ? { opacity: [0.4, 0.8, 0.4] } : { opacity: 0.6 }}
                    transition={{ duration: 2, repeat: Infinity }}
                    className="text-white/40 text-[11px] font-light tracking-[0.2em] leading-relaxed uppercase"
                >
                    {state === 'speaking'
                        ? 'Sourcing Neural Response...'
                        : state === 'thinking'
                          ? 'Processing Context...'
                          : state === 'listening'
                            ? 'Awaiting Vocal Signature...'
                            : 'Syncing Data...'}
                </motion.p>
            </div>

            {/* System Info */}
            <div className="absolute bottom-8 text-white/5 text-[7px] uppercase tracking-[0.6em] font-light">
                Sovereign Intelligence Mesh :: v3.0.42
            </div>

            {/* Audio Device Switcher */}
            {hasAudioDevices && (
                <div className="absolute bottom-6 left-6 z-50">
                    {devicesOpen && (
                        <div className="mb-2 w-64 rounded-2xl border border-white/10 bg-black/80 backdrop-blur-2xl p-3 text-xs text-white/80 space-y-2.5 shadow-2xl">
                            {audioDevices.inputs.length > 0 && (
                                <label className="block">
                                    <span className="block text-[9px] uppercase tracking-[0.2em] text-white/40 mb-1">
                                        Microphone
                                    </span>
                                    <select
                                        value={activeInputDeviceId}
                                        onChange={(e) => switchAudioDevice('audioinput', e.target.value)}
                                        className="w-full rounded-lg bg-white/5 border border-white/10 px-2 py-1 text-[11px] text-white/80 outline-none"
                                    >
                                        <option value="" disabled className="bg-black">
                                            Select microphone
                                        </option>
                                        {audioDevices.inputs.map((d, idx) => (
                                            <option key={d.deviceId || idx} value={d.deviceId} className="bg-black">
                                                {d.label || `Microphone ${idx + 1}`}
                                            </option>
                                        ))}
                                    </select>
                                </label>
                            )}
                            {audioDevices.outputs.length > 0 && (
                                <label className="block">
                                    <span className="block text-[9px] uppercase tracking-[0.2em] text-white/40 mb-1">
                                        Speaker
                                    </span>
                                    <select
                                        value={activeOutputDeviceId}
                                        onChange={(e) => switchAudioDevice('audiooutput', e.target.value)}
                                        className="w-full rounded-lg bg-white/5 border border-white/10 px-2 py-1 text-[11px] text-white/80 outline-none"
                                    >
                                        <option value="" disabled className="bg-black">
                                            Select speaker
                                        </option>
                                        {audioDevices.outputs.map((d, idx) => (
                                            <option key={d.deviceId || idx} value={d.deviceId} className="bg-black">
                                                {d.label || `Speaker ${idx + 1}`}
                                            </option>
                                        ))}
                                    </select>
                                </label>
                            )}
                        </div>
                    )}
                    <button
                        type="button"
                        onClick={() => setDevicesOpen((prev) => !prev)}
                        className={`glass-pill ${devicesOpen ? 'active-pill' : ''}`}
                    >
                        Devices
                    </button>
                </div>
            )}

            {/* App Navigation -- typing over voice, settings, memory browser */}
            <div className="absolute bottom-6 right-6 flex gap-2 z-50 text-[10px] tracking-[0.15em] uppercase">
                <Link href="/chat" className="glass-pill">Chat</Link>
                <Link href="/memories" className="glass-pill">Memories</Link>
                <Link href="/settings" className="glass-pill">Settings</Link>
            </div>
        </main>
    );
}
