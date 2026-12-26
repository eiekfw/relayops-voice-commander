"""
Pure-Python procedural 16-bit PCM WAV synthesizer for Twilio ConversationRelay `play` frames.
Generates crisp, short (<0.4s) hardware dispatch audio cues with zero external audio assets.
"""
from __future__ import annotations

import io
import math
import struct
import wave

SAMPLE_RATE = 8000  # Optimal telephony rate for Twilio PSTN <ConversationRelay> play frames


def _render_tones(segments: list[tuple[float, float, float]]) -> bytes:
    """
    Render a list of (freq_hz, duration_sec, amplitude) tone segments (freq=0 for silence)
    into a valid 16-bit mono PCM WAV byte buffer with smooth attack/release envelopes.
    """
    frames = bytearray()
    for freq, dur, amp in segments:
        n_samples = max(1, int(SAMPLE_RATE * dur))
        fade_len = min(int(SAMPLE_RATE * 0.012), n_samples // 4)
        for i in range(n_samples):
            if freq <= 0:
                val = 0.0
            else:
                env = 1.0
                if fade_len > 0:
                    if i < fade_len:
                        env = i / fade_len
                    elif i > n_samples - fade_len:
                        env = (n_samples - i) / fade_len
                t = i / SAMPLE_RATE
                # Subtle second harmonic gives a clean hardware annunciator timbre
                val = (math.sin(2.0 * math.pi * freq * t) + 0.18 * math.sin(4.0 * math.pi * freq * t)) * amp * env
            sample = max(-32767, min(32767, int(val * 32767)))
            frames.extend(struct.pack("<h", sample))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


AUDIO_CUES: dict[str, bytes] = {
    # Crisp dual caution pulse when 2FA change gate arms
    "armed": _render_tones([(880.0, 0.10, 0.42), (0.0, 0.05, 0.0), (1174.66, 0.13, 0.45)]),
    # Clean ascending triad confirmation when PIN / OTP verifies
    "approved": _render_tones([(587.33, 0.08, 0.40), (880.0, 0.08, 0.42), (1174.66, 0.16, 0.46)]),
    # Crisp low double buzz when PIN is denied
    "denied": _render_tones([(260.0, 0.12, 0.45), (0.0, 0.05, 0.0), (205.0, 0.16, 0.48)]),
    # Subtle radio channel-switch chirp for multilingual handoff
    "lang": _render_tones([(659.25, 0.07, 0.36), (987.77, 0.11, 0.40)]),
    # Brief soft telemetry pulse when executing an external live probe
    "probe": _render_tones([(740.0, 0.07, 0.30), (0.0, 0.04, 0.0), (740.0, 0.07, 0.30)]),
}


def get_audio_cue(name: str) -> bytes | None:
    clean = name.removesuffix(".wav").strip().lower()
    return AUDIO_CUES.get(clean)
