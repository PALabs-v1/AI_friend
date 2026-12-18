'use client';

import React, { useEffect, useRef } from 'react';
import { motion, AnimatePresence, useMotionValue, useTransform } from 'framer-motion';

export default function AssistantCircle({ state = 'idle', visemeRef = null, visemeLevel = 0 }) {
    // visemeRef (0..1, Phase 5.3): live audio amplitude updated outside React
    // state so viseme frames drive MotionValues + CSS variables at animation
    // frame rate without re-rendering Home() or AssistantCircle().
    const auraRef = useRef(null);
    const levelMotion = useMotionValue(0);
    const speakingScale = useTransform(levelMotion, (v) => 1 + v * 0.5);
    const speakingOpacity = useTransform(levelMotion, (v) => 0.7 + v * 0.3);
    const singularityScale = useTransform(levelMotion, (v) => 1 + v * 0.7);

    useEffect(() => {
        if (state !== 'speaking') {
            levelMotion.set(0);
            auraRef.current?.style.setProperty('--viseme', '0');
            return undefined;
        }

        let rafId = 0;
        let current = levelMotion.get();
        const tick = () => {
            const raw = visemeRef ? visemeRef.current : visemeLevel;
            const target = Math.min(1, Math.max(0, raw || 0));
            current += (target - current) * 0.35;
            levelMotion.set(current);
            auraRef.current?.style.setProperty('--viseme', current.toFixed(3));
            rafId = requestAnimationFrame(tick);
        };
        rafId = requestAnimationFrame(tick);
        return () => cancelAnimationFrame(rafId);
    }, [state, visemeRef, visemeLevel, levelMotion]);

    // Variants for the core atmosphere
    const auraVariants = {
        idle: {
            scale: 1,
            opacity: 0.4,
            transition: { duration: 3, repeat: Infinity, repeatType: 'reverse' },
        },
        listening: {
            scale: 1.25,
            opacity: 0.8,
            transition: { type: 'spring', stiffness: 200, damping: 15 },
        },
        thinking: {
            scale: 0.9,
            opacity: 0.3,
            transition: { duration: 2, repeat: Infinity, repeatType: 'reverse' },
        },
    };

    const auraAppearanceClass =
        state === 'speaking'
            ? 'bg-pink-500/20 shadow-[0_0_96px_rgba(236,72,153,0.3)]'
            : state === 'listening'
              ? 'bg-cyan-500/20 shadow-[0_0_84px_rgba(0,245,255,0.25)]'
              : state === 'thinking'
                ? 'bg-indigo-500/10 shadow-[0_0_72px_rgba(99,102,241,0.18)]'
                : 'bg-white/5 shadow-[0_0_60px_rgba(255,255,255,0.06)]';

    return (
        <div className="relative flex items-center justify-center w-full h-full">
            {/* Inbound Resonance (Speaking) */}
            <AnimatePresence>
                {state === 'speaking' && (
                    <motion.div
                        initial={{ opacity: 0, scale: 0.5 }}
                        animate={{ opacity: 1, scale: 1.5 }}
                        exit={{ opacity: 0 }}
                        transition={{ duration: 1, repeat: Infinity }}
                        className="absolute w-[400px] h-[400px] rounded-full border border-pink-500/10 blur-sm"
                    />
                )}
            </AnimatePresence>

            {/* Core Neural Atmosphere (GPU-composited glow + MotionValues) */}
            <motion.div
                ref={auraRef}
                variants={auraVariants}
                animate={state === 'speaking' ? undefined : state}
                style={state === 'speaking' ? { scale: speakingScale, opacity: speakingOpacity } : undefined}
                className={`relative w-72 h-72 rounded-full transition-colors duration-1000 ${auraAppearanceClass}`}
            >
                {/* Central Singularity */}
                <div className="absolute inset-0 flex items-center justify-center">
                    <motion.div
                        animate={state === 'speaking' ? undefined : { scale: 1 }}
                        style={state === 'speaking' ? { scale: singularityScale } : undefined}
                        transition={{ duration: 0.12, ease: 'easeOut' }}
                        className={`w-36 h-36 rounded-full blur-2xl ${
                            state === 'speaking'
                                ? 'bg-pink-400/40'
                                : state === 'listening'
                                  ? 'bg-cyan-400/40'
                                  : 'bg-white/10'
                        }`}
                    />
                </div>

                {/* Orbital Paths (Listening/Thinking) */}
                <AnimatePresence>
                    {(state === 'listening' || state === 'thinking') && (
                        <motion.div
                            initial={{ opacity: 0 }}
                            animate={{ opacity: 1 }}
                            exit={{ opacity: 0 }}
                            className="absolute inset-0"
                        >
                            {[0, 1, 2].map((i) => (
                                <motion.div
                                    key={i}
                                    className={`absolute left-1/2 top-1/2 w-2 h-2 rounded-full blur-[1px] ${
                                        state === 'listening' ? 'bg-cyan-400' : 'bg-white'
                                    }`}
                                    animate={{
                                        rotate: 360,
                                        x: 100 * Math.cos(i * 120 * (Math.PI / 180)),
                                        y: 100 * Math.sin(i * 120 * (Math.PI / 180)),
                                    }}
                                    transition={{
                                        rotate: { duration: 4, repeat: Infinity, ease: 'linear', delay: i * 0.5 },
                                    }}
                                />
                            ))}
                        </motion.div>
                    )}
                </AnimatePresence>
            </motion.div>

            {/* Interaction States */}
            <div className="absolute flex items-center justify-center font-mono text-[8px] tracking-[0.4em] uppercase text-white/20 select-none">
                <AnimatePresence mode="wait">
                    <motion.span
                        key={state}
                        initial={{ opacity: 0, y: 10 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -10 }}
                    >
                        {state}
                    </motion.span>
                </AnimatePresence>
            </div>
        </div>
    );
}
