'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

// Records raw PCM via AudioWorkletNode, resamples to 22050 Hz via
// OfflineAudioContext, and encodes directly to a mono 16-bit WAV Blob.
// Encoding client-side ensures Safari, Firefox, and Chrome all hit the same
// backend WAV validation/commit path without browser-specific MediaRecorder
// containers (webm/opus vs mp4/aac).
export const TARGET_SAMPLE_RATE = 22050;
const WORKLET_PATH = '/pcm-recorder-worklet.js';

function concatChunks(chunks) {
    const totalLength = chunks.reduce((sum, c) => sum + c.length, 0);
    const pcm = new Float32Array(totalLength);
    let offset = 0;
    for (const chunk of chunks) {
        pcm.set(chunk, offset);
        offset += chunk.length;
    }
    return pcm;
}

export async function resamplePcm(pcm, inputSampleRate, targetSampleRate = TARGET_SAMPLE_RATE) {
    if (!pcm || pcm.length === 0 || !inputSampleRate || inputSampleRate === targetSampleRate) {
        return pcm;
    }
    const OfflineCtx = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    if (!OfflineCtx) {
        throw new Error('OfflineAudioContext is not supported in this browser.');
    }
    const targetLength = Math.max(1, Math.round((pcm.length * targetSampleRate) / inputSampleRate));
    const offlineCtx = new OfflineCtx(1, targetLength, targetSampleRate);
    const buffer = offlineCtx.createBuffer(1, pcm.length, inputSampleRate);
    buffer.getChannelData(0).set(pcm);
    const source = offlineCtx.createBufferSource();
    source.buffer = buffer;
    source.connect(offlineCtx.destination);
    source.start(0);
    const rendered = await offlineCtx.startRendering();
    return rendered.getChannelData(0);
}

export function encodeWav(pcm, sampleRate = TARGET_SAMPLE_RATE) {
    const bytesPerSample = 2; // 16-bit PCM
    const buffer = new ArrayBuffer(44 + pcm.length * bytesPerSample);
    const view = new DataView(buffer);

    const writeString = (offset, str) => {
        for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
    };

    writeString(0, 'RIFF');
    view.setUint32(4, 36 + pcm.length * bytesPerSample, true);
    writeString(8, 'WAVE');
    writeString(12, 'fmt ');
    view.setUint32(16, 16, true); // fmt chunk size
    view.setUint16(20, 1, true); // PCM format
    view.setUint16(22, 1, true); // mono
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * bytesPerSample, true); // byte rate
    view.setUint16(32, bytesPerSample, true); // block align
    view.setUint16(34, 16, true); // bits per sample
    writeString(36, 'data');
    view.setUint32(40, pcm.length * bytesPerSample, true);

    let pos = 44;
    for (let i = 0; i < pcm.length; i++) {
        const clamped = Math.max(-1, Math.min(1, pcm[i]));
        view.setInt16(pos, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
        pos += 2;
    }

    return new Blob([buffer], { type: 'audio/wav' });
}

export function useVoiceRecorder() {
    const [isRecording, setIsRecording] = useState(false);
    const [elapsedSeconds, setElapsedSeconds] = useState(0);
    const [error, setError] = useState(null);

    const audioContextRef = useRef(null);
    const streamRef = useRef(null);
    const workletRef = useRef(null);
    const gainRef = useRef(null);
    const sourceRef = useRef(null);
    const chunksRef = useRef([]);
    const startedAtRef = useRef(0);
    const tickRef = useRef(null);
    const startTokenRef = useRef(0);

    const cleanup = useCallback(() => {
        if (tickRef.current) {
            clearInterval(tickRef.current);
            tickRef.current = null;
        }
        if (workletRef.current) {
            if (workletRef.current.port) {
                workletRef.current.port.onmessage = null;
            }
            workletRef.current.disconnect();
        }
        gainRef.current?.disconnect();
        sourceRef.current?.disconnect();
        streamRef.current?.getTracks().forEach((t) => t.stop());
        audioContextRef.current?.close().catch(() => {});
        workletRef.current = null;
        gainRef.current = null;
        sourceRef.current = null;
        streamRef.current = null;
        audioContextRef.current = null;
    }, []);

    useEffect(() => {
        return () => {
            startTokenRef.current += 1;
            cleanup();
        };
    }, [cleanup]);

    const start = useCallback(async () => {
        const token = ++startTokenRef.current;
        cleanup();
        setIsRecording(false);
        setError(null);
        chunksRef.current = [];

        let stream = null;
        let audioContext = null;
        try {
            if (!navigator?.mediaDevices?.getUserMedia) {
                throw new Error('Microphone access requires a browser with mediaDevices support over HTTPS or localhost.');
            }
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            if (startTokenRef.current !== token) {
                stream.getTracks().forEach((t) => t.stop());
                return;
            }

            const AudioCtx = window.AudioContext || window.webkitAudioContext;
            audioContext = new AudioCtx();
            if (!audioContext.audioWorklet) {
                throw new Error('AudioWorklet is not supported in this browser.');
            }
            if (audioContext.state === 'suspended') {
                await audioContext.resume();
            }
            await audioContext.audioWorklet.addModule(WORKLET_PATH);
            if (startTokenRef.current !== token) {
                stream.getTracks().forEach((t) => t.stop());
                audioContext.close().catch(() => {});
                return;
            }

            const source = audioContext.createMediaStreamSource(stream);
            const worklet = new AudioWorkletNode(audioContext, 'pcm-recorder-processor', {
                numberOfInputs: 1,
                numberOfOutputs: 1,
                channelCount: 1,
            });
            const silentGain = audioContext.createGain();
            silentGain.gain.value = 0;

            worklet.port.onmessage = (event) => {
                if (event.data) {
                    chunksRef.current.push(
                        event.data instanceof Float32Array ? event.data : new Float32Array(event.data)
                    );
                }
            };

            source.connect(worklet);
            worklet.connect(silentGain);
            silentGain.connect(audioContext.destination);

            streamRef.current = stream;
            audioContextRef.current = audioContext;
            sourceRef.current = source;
            workletRef.current = worklet;
            gainRef.current = silentGain;
            startedAtRef.current = Date.now();
            setElapsedSeconds(0);
            tickRef.current = setInterval(() => {
                setElapsedSeconds((Date.now() - startedAtRef.current) / 1000);
            }, 200);
            setIsRecording(true);
        } catch (err) {
            stream?.getTracks().forEach((t) => t.stop());
            audioContext?.close().catch(() => {});
            cleanup();
            if (startTokenRef.current === token) {
                setError(err?.message || 'Could not access the microphone.');
                setIsRecording(false);
            }
        }
    }, [cleanup]);

    const stop = useCallback(async () => {
        if (!audioContextRef.current) return null;
        const inputSampleRate = audioContextRef.current.sampleRate;
        const chunks = chunksRef.current;
        chunksRef.current = [];
        startTokenRef.current += 1;
        cleanup();
        setIsRecording(false);

        try {
            const rawPcm = concatChunks(chunks);
            const pcm = await resamplePcm(rawPcm, inputSampleRate, TARGET_SAMPLE_RATE);
            const blob = encodeWav(pcm, TARGET_SAMPLE_RATE);
            const durationS = pcm.length / TARGET_SAMPLE_RATE;
            return { blob, durationS, sampleRate: TARGET_SAMPLE_RATE };
        } catch (err) {
            setError(err?.message || 'Could not process the recorded audio.');
            return null;
        }
    }, [cleanup]);

    return { isRecording, elapsedSeconds, error, start, stop };
}
