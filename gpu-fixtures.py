#!/usr/bin/env python3
"""Generate deterministic synthetic caller fixtures in the current directory."""

import argparse
import json
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from struct import iter_unpack

RATE = 24_000
DURATION = 30 * RATE
SAMPLE_BYTES = 2
GATE_FRAME = RATE // 100  # 10 ms
GATE_RMS = 328  # approximately -40 dBFS for signed PCM16
GATE_RUN = 3  # at least 30 ms above threshold

CONFIRM = (
    5 * RATE + RATE // 2,
    "Yes, the name on the appointment is Patient.",
    "Acknowledge the confirmation and offer Tuesday at 10 AM or Thursday at 2 PM.",
)
DATASETS = {
    "smoke": (
        CONFIRM,
        (14 * RATE, "Tuesday at ten A M works for me.",
         "Repeat Tuesday at 10 AM and politely close."),
    ),
    "slot": (
        CONFIRM,
        (14 * RATE, "Thursday at two P M works for me.",
         "Repeat Thursday at 2 PM and politely close."),
    ),
    "callback": (
        CONFIRM,
        (14 * RATE, "Could you call me back later, please?",
         "Acknowledge the callback request and ask what time works without booking."),
        (22 * RATE, "Tomorrow at three P M, please.",
         "Repeat tomorrow at 3 PM and politely close without booking an appointment."),
    ),
}
REFERENCE = (
    "Hello, and thank you for taking my call. I'm with the appointment desk at Maple Clinic. "
    "I can tell you which times are available. Please let me know what works best for you."
)


def run(*args, capture=False):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE if capture else None).stdout


def render(text, voice, espeak, ffmpeg, scratch, telephony=False):
    source = scratch / "speech.wav"
    run(espeak, "-v", voice, "-s", "155", "-w", str(source), text)
    return convert_pcm(source, ffmpeg, scratch, telephony)


def convert_pcm(source, ffmpeg, scratch, telephony):
    if telephony:
        encoded = scratch / "telephone.wav"
        run(ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source), "-ac", "1", "-ar", "8000", "-c:a", "pcm_mulaw",
            str(encoded))
        source = encoded
    return run(ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
               "-i", str(source), "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le",
               "-f", "s16le", "pipe:1", capture=True)


def speech_bounds(pcm):
    """Bound the first through last sustained loud run, ignoring isolated spikes.

    Evaluate the decoded clip in aligned 10 ms PCM windows. A window opens the
    gate at RMS >= 328; only runs of at least three adjacent open windows count.
    Return integer sample offsets (end exclusive). Keep all audio, including
    samples outside the gate, when laying clips onto the caller track.
    """
    samples = memoryview(pcm)
    frame_bytes = GATE_FRAME * SAMPLE_BYTES
    start = end = None
    consecutive = 0
    for offset in range(0, len(samples), frame_bytes):
        frame = samples[offset:offset + frame_bytes]
        if len(frame) < frame_bytes:
            break  # a partial trailing window does not count toward a run
        energy = sum(sample * sample for (sample,) in iter_unpack("<h", frame))
        if energy < GATE_RMS * GATE_RMS * GATE_FRAME:
            consecutive = 0
            continue
        consecutive += 1
        if consecutive >= GATE_RUN:
            end = offset // SAMPLE_BYTES + GATE_FRAME
            if start is None:
                start = end - GATE_RUN * GATE_FRAME
    if start is None:
        raise ValueError("Synthesized turn never opened the sustained RMS gate")
    return start, end


def write_wav(path, pcm):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_BYTES)
        wav.setframerate(RATE)
        wav.writeframes(pcm)


def make_dataset(name, espeak, ffmpeg, scratch):
    caller = bytearray(DURATION * SAMPLE_BYTES)
    turns = []
    previous_end = 0
    for target, quote, expected in DATASETS[name]:
        pcm = render(quote, "en-us+m3", espeak, ffmpeg, scratch, telephony=name != "smoke")
        start, end = speech_bounds(pcm)
        insertion = target - start
        clip_end = insertion + len(pcm) // SAMPLE_BYTES
        if not 0 <= previous_end <= insertion < clip_end <= DURATION:
            raise ValueError(f"{name}: turn {quote!r} overlaps another clip or exceeds the track")
        caller[insertion * SAMPLE_BYTES:clip_end * SAMPLE_BYTES] = pcm
        previous_end = clip_end
        turns.append({
            "insertion_sample": insertion,
            "start_sample": target,
            "end_sample": insertion + end,
            "quote": quote,
            "expected_response": expected,
        })
    write_wav(Path(f"{name}.caller.wav"), caller)
    metadata = {"dataset": name, "sample_rate": RATE, "duration_samples": DURATION, "turns": turns}
    Path(f"{name}.turns.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("smoke", "telephony"))
    args = parser.parse_args()
    espeak = shutil.which("espeak-ng") or shutil.which("espeak")
    ffmpeg = shutil.which("ffmpeg")
    if not espeak or not ffmpeg:
        parser.error("requires espeak-ng (or espeak) and ffmpeg on PATH")
    with tempfile.TemporaryDirectory(prefix="haru-fixtures-") as scratch:
        scratch = Path(scratch)
        reference = render(REFERENCE, "en-us+f3", espeak, ffmpeg, scratch)
        if len(reference) < 6 * RATE * SAMPLE_BYTES:
            raise ValueError("Synthetic reference is shorter than six seconds")
        write_wav(Path("reference.wav"), reference)
        for name in ("smoke",) if args.mode == "smoke" else ("slot", "callback"):
            make_dataset(name, espeak, ffmpeg, scratch)


if __name__ == "__main__":
    main()
