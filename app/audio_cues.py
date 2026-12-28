"""
Pure-Python procedural 16-bit 16 kHz mono PCM WAV synthesizer for Twilio ConversationRelay `play` frames.
Generates crisp, audible hardware dispatch audio cues (0.45s–0.70s) optimized for PSTN speakerphone.
"""
from __future__ import annotations

import io
import math
import struct
import wave

SAMPLE_RATE = 16000  # Wideband 16 kHz mono PCM WAV — crisp over Twilio PSTN HD Voice & browsers


def _render_tones(segments: list[tuple[float, float, float]]) -> bytes:
    """
    Render a list of (freq_hz, duration_sec, amplitude) tone segments (freq=0 for silence)
    into a valid 16-bit mono PCM WAV byte buffer with smooth attack/release envelopes.
    """
    frames = bytearray()
    for freq, dur, amp in segments:
        n_samples = max(1, int(SAMPLE_RATE * dur))
        fade_len = min(int(SAMPLE_RATE * 0.015), n_samples // 4)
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
                # Rich dual-harmonic hardware annunciator timbre for clear audibility on speakerphone
                val = (
                    0.75 * math.sin(2.0 * math.pi * freq * t)
                    + 0.25 * math.sin(4.0 * math.pi * freq * t)
                ) * amp * env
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
    # Crisp dual aviation caution alert when 2FA change gate arms (~0.58s)
    "armed": _render_tones([
        (0.0, 0.04, 0.0),
        (880.0, 0.14, 0.72),
        (0.0, 0.07, 0.0),
        (1174.66, 0.18, 0.76),
        (0.0, 0.06, 0.0),
        (1174.66, 0.12, 0.65),
    ]),
    # Clean ascending triad confirmation chime when 2FA OTP / PIN verifies (~0.64s)
    "approved": _render_tones([
        (0.0, 0.04, 0.0),
        (587.33, 0.11, 0.68),
        (880.0, 0.11, 0.72),
        (1174.66, 0.24, 0.78),
        (0.0, 0.06, 0.0),
    ]),
    # Crisp low double buzz when PIN is denied (~0.56s)
    "denied": _render_tones([
        (0.0, 0.03, 0.0),
        (260.0, 0.18, 0.75),
        (0.0, 0.08, 0.0),
        (205.0, 0.24, 0.78),
    ]),
    # Clean radio channel-switch chirp for multilingual handoff (~0.42s)
    "lang": _render_tones([
        (0.0, 0.03, 0.0),
        (659.25, 0.11, 0.68),
        (0.0, 0.04, 0.0),
        (987.77, 0.18, 0.74),
        (0.0, 0.04, 0.0),
    ]),
    # Telemetry sonar double-ping when probing a live external URL (~0.48s)
    "probe": _render_tones([
        (0.0, 0.03, 0.0),
        (784.0, 0.12, 0.65),
        (0.0, 0.08, 0.0),
        (1046.5, 0.16, 0.70),
        (0.0, 0.04, 0.0),
    ]),
    # Descending telecom sign-off tone before graceful `end` hangup (~0.45s)
    "disconnect": _render_tones([
        (0.0, 0.03, 0.0),
        (784.0, 0.12, 0.62),
        (523.25, 0.22, 0.65),
    ]),
}


def get_audio_cue(name: str) -> bytes | None:
    clean = name.removesuffix(".wav").strip().lower()
    return AUDIO_CUES.get(clean)
