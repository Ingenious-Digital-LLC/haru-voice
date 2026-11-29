"""Replay synthetic 30 s calls with a single speech.cpp v0.11.2 Vulkan worker."""

import argparse
from array import array
import base64
from contextlib import contextmanager
from itertools import chain, repeat
import json
import math
from pathlib import Path
import queue
import re
import subprocess
import sys
from threading import Event, Thread
from time import monotonic_ns
import wave

from replay_metrics import real_time_factor


VERSION = "0.11.2"
PROTOCOL = 4
SAMPLE_RATE = 24_000
FRAME_SAMPLES = 3_200
FRAME_BYTES = FRAME_SAMPLES * 2
FRAME_SECONDS = FRAME_SAMPLES / SAMPLE_RATE
CALL_SECONDS = 30
CALL_SAMPLES = SAMPLE_RATE * CALL_SECONDS
INPUT_FRAMES = CALL_SAMPLES // FRAME_SAMPLES
VOICE = "reference"
RMS_GATE = 0.01
VRAM_INTERVAL_SECONDS = 0.1
CARD_FIELDS = {
    "Your Persona": "persona",
    "Your Name": "name",
    "Your Gender": "gender",
    "Your Backchannels": "backchannel",
    "The Other Person's Name": "other_name",
    "Relationship": "relationship",
    "Situation": "situation",
}
BACKCHANNELS = {"sparse": "low", "moderate": "mid", "frequent": "high"}


class ReplayError(Exception):
    pass


def seconds(start_ns, end_ns):
    return (end_ns - start_ns) / 1_000_000_000


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def emit(event, **fields):
    print(json.dumps({"event": event, **fields}, separators=(",", ":")), flush=True)


def card_options(path):
    _, *sections = re.split(r"(?m)^\[([^\]\n]+)\][ \t]*\n", path.read_text(encoding="utf-8-sig"))
    result = {}
    for label, body in zip(sections[::2], sections[1::2]):
        option = CARD_FIELDS.get(label)
        if option is None or option in result or not body.strip():
            raise ReplayError(f"unknown, repeated, or empty card field: [{label}]")
        result[option] = body.strip()
    missing = set(CARD_FIELDS.values()) - result.keys()
    if missing:
        raise ReplayError(f"missing card fields: {', '.join(sorted(missing))}")
    backchannel = result["backchannel"].casefold()
    result["backchannel"] = BACKCHANNELS.get(backchannel, backchannel)
    result["gender"] = result["gender"].casefold()
    return result


def caller_pcm(path):
    with wave.open(str(path), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getnframes()) != (
            1, 2, SAMPLE_RATE, CALL_SAMPLES
        ):
            raise ReplayError(f"{path.name}: expected exactly 30 s of mono 24 kHz PCM16")
        pcm = source.readframes(CALL_SAMPLES)
    if len(pcm) != CALL_SAMPLES * 2:
        raise ReplayError(f"{path.name}: truncated PCM")
    return pcm


def samples_of(pcm):
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def write_wav(path, pcm):
    with wave.open(str(path), "wb") as target:
        target.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        target.writeframes(pcm)


class VramSampler:
    """Sample device-total used MiB on the lab guest's only NVIDIA GPU."""

    def __init__(self):
        self.samples = []
        self.error = None
        self._stop = Event()
        self._thread = Thread(target=self._run)

    def _sample(self):
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True,
            )
            at = monotonic_ns()
            lines = result.stdout.splitlines()
            if len(lines) != 1:
                raise ReplayError("VRAM sampling requires exactly one visible NVIDIA GPU")
            used_mib = int(lines[0])
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            detail = (getattr(exc, "stderr", None) or str(exc)).strip()
            raise ReplayError(f"nvidia-smi memory.used query failed: {detail}") from exc
        self.samples.append({"monotonic_ns": at, "used_mib": used_mib})

    def _run(self):
        try:
            while not self._stop.wait(VRAM_INTERVAL_SECONDS):
                self._sample()
        except ReplayError as exc:
            self.error = str(exc)

    def start(self):
        self._sample()  # Idle baseline before starting the worker.
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread.ident is not None:
            self._thread.join()


def vram_summary(samples):
    return {"sample_count": len(samples), "peak_used_mib": max((s["used_mib"] for s in samples), default=None)}


class Worker:
    def __init__(self, process, started_ns):
        self.process = process
        self.started_ns = started_ns
        self.lines = queue.Queue()
        self.reader = Thread(target=self._read_stdout, daemon=True)
        self.reader.start()

    def _read_stdout(self):
        try:
            while True:
                line = self.process.stdout.readline()
                self.lines.put((line, monotonic_ns()))
                if not line:
                    return
        except OSError as exc:
            self.lines.put((exc, monotonic_ns()))

    def _next_line(self, timeout):
        try:
            line, at = self.lines.get(timeout=timeout)
        except queue.Empty as exc:
            raise ReplayError(f"worker did not answer within {timeout} s") from exc
        if isinstance(line, OSError):
            raise ReplayError(f"reading worker stdout: {line}") from line
        return line, at

    def send(self, message):
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        submit_ns = monotonic_ns()
        self.process.stdin.write(line)
        self.process.stdin.flush()
        return submit_ns

    def expect(self, kind, request_id=None, timeout=30):
        line, ready_ns = self._next_line(timeout)
        if not line:
            raise ReplayError(f"worker closed stdout awaiting {kind} (exit status: {self.process.poll()})")
        try:
            result = json.loads(line.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ReplayError("worker stdout was not UTF-8 JSON") from exc
        if not isinstance(result, dict) or not isinstance(result.get("type"), str):
            raise ReplayError("worker answer was not an object with a string type")
        if result["type"] in {"error", "fatal"}:
            error = result.get("error")
            raise ReplayError(f"worker {result['type']}: {json.dumps(error, ensure_ascii=False)}")
        if result["type"] != kind or result.get("id") != request_id:
            raise ReplayError(f"expected worker {kind} for {request_id!r}; got {result['type']} for {result.get('id')!r}")
        return result, ready_ns

    def finish(self):
        self.process.stdin.close()
        if self._next_line(15)[0]:
            raise ReplayError("worker wrote extra stdout after its last response")
        if self.process.wait(timeout=15) != 0:
            raise ReplayError(f"worker exited with status {self.process.returncode}")


@contextmanager
def worker_process(command):
    started_ns = monotonic_ns()
    # stderr is inherited so startup failures, including native crashes, appear in the job log.
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        worker = None
        try:
            worker = Worker(process, started_ns)
            yield worker
            worker.finish()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            if worker is not None:
                worker.reader.join()


def read_frame(worker, request_id, seq, submit_ns, agent):
    message, ready_ns = worker.expect("chunk", request_id, timeout=180 if seq == 0 else 30)
    if message.get("seq") != seq or not isinstance(message.get("text"), str):
        raise ReplayError(f"invalid sequence or text for output frame {seq}")
    try:
        pcm = base64.b64decode(message.get("pcm"), validate=True)
    except (TypeError, ValueError) as exc:
        raise ReplayError(f"invalid base64 PCM for output frame {seq}") from exc
    if len(pcm) != FRAME_BYTES:
        raise ReplayError(f"output frame {seq} did not contain {FRAME_SAMPLES} PCM16 samples")
    agent.extend(pcm)
    duration = seconds(submit_ns, ready_ns)
    input_start = (seq - 1) * FRAME_SAMPLES if seq else None
    return {
        "seq": seq,
        "text": message["text"],
        "rms": math.sqrt(sum(x * x for x in samples_of(pcm)) / FRAME_SAMPLES) / 32768,
        "submit_monotonic_ns": submit_ns,
        "ready_monotonic_ns": ready_ns,
        "compute_seconds": duration,
        "rtf": duration / FRAME_SECONDS if seq else None,
        "input_seq": seq - 1 if seq else None,
        "input_start_sample": input_start,
        "input_end_sample": seq * FRAME_SAMPLES if seq else None,
        "output_start_sample": seq * FRAME_SAMPLES,
        "output_end_sample": (seq + 1) * FRAME_SAMPLES,
    }


def candidate_ttfa(frames, start_ns):
    for first, second in zip(frames, frames[1:]):
        if first["rms"] >= RMS_GATE and second["rms"] >= RMS_GATE:
            return {
                "seq": first["seq"],
                "output_start_sample": first["output_start_sample"],
                "ready_seconds": seconds(start_ns, first["ready_monotonic_ns"]),
                "confirmation_ready_seconds": seconds(start_ns, second["ready_monotonic_ns"]),
            }
    return None


def replay(worker, request_id, caller, options):
    agent = bytearray()
    start_ns = worker.send({"type": "dialogue", "id": request_id, "sample_rate": SAMPLE_RATE, **options})
    frames = [read_frame(worker, request_id, 0, start_ns, agent)]
    for seq in range(INPUT_FRAMES):
        offset = seq * FRAME_BYTES
        pcm = base64.b64encode(caller[offset:offset + FRAME_BYTES]).decode("ascii")
        submit_ns = worker.send({"type": "chunk", "id": request_id, "seq": seq, "pcm": pcm})
        frames.append(read_frame(worker, request_id, seq + 1, submit_ns, agent))
    hang_up_ns = worker.send({"type": "hang_up", "id": request_id})
    end, end_ns = worker.expect("end", request_id)
    if end.get("frames") != len(frames) or end.get("samples") != len(agent) // 2:
        raise ReplayError("worker end counts did not match the received audio")
    session_seconds = seconds(start_ns, end_ns)
    return agent, {
        "sample_rate": SAMPLE_RATE,
        "frame_samples": FRAME_SAMPLES,
        "input_samples": CALL_SAMPLES,
        "output_samples": end["samples"],
        "dialogue_submit_monotonic_ns": start_ns,
        "hang_up_submit_monotonic_ns": hang_up_ns,
        "end_ready_monotonic_ns": end_ns,
        "initial_frame_seconds": frames[0]["compute_seconds"],
        "session_seconds": session_seconds,
        "rtf": real_time_factor(session_seconds, CALL_SAMPLES, SAMPLE_RATE),
        "input_processing_rtf": real_time_factor(
            seconds(frames[1]["submit_monotonic_ns"], frames[-1]["ready_monotonic_ns"]),
            CALL_SAMPLES, SAMPLE_RATE),
        "audio_gate": {"kind": "rms_only_not_validated_speech", "threshold": RMS_GATE, "consecutive_frames": 2},
        "candidate_ttfa": candidate_ttfa(frames, start_ns),
        "frames": frames,
    }


def save_call(name, caller, agent, metrics):
    # Frame zero starts at timeline zero; each reply to a caller block starts one frame later.
    # The last caller block still has a reply: silence extends the caller at the end, not the start.
    padded_caller = chain(samples_of(caller), repeat(0, FRAME_SAMPLES))
    mixed = array("h", (round((x + y) * 0.5) for x, y in zip(padded_caller, samples_of(agent))))
    if sys.byteorder == "big":
        mixed.byteswap()
    write_wav(Path(f"{name}.agent.wav"), agent)
    write_wav(Path(f"{name}.mixed.wav"), mixed.tobytes())
    write_json(Path(f"{name}.metrics.json"), metrics)


def run(args, names, telemetry_path, sampler, state):
    options = dict(card_options(args.card), voice=VOICE, language="en", seed=0, speak_first=True, max_seconds=36)
    state["phase"] = "vram baseline"
    sampler.start()
    state["phase"] = "model load"
    command = [args.speech_bin, "worker", args.model, "--device", args.device, "--no-warmup"]
    with worker_process(command) as worker:
        state["worker_spawn_monotonic_ns"] = worker.started_ns
        ready, ready_ns = worker.expect("ready", timeout=300)
        model = ready.get("model")
        actual_device = model.get("device") if isinstance(model, dict) else None
        state["ready_monotonic_ns"] = ready_ns
        state["model_load_seconds"] = seconds(worker.started_ns, ready_ns)
        state["device"] = actual_device
        state["version"] = ready.get("version")
        state["protocol"] = ready.get("protocol")
        emit("ready", device=actual_device, version=state["version"], protocol=state["protocol"],
             model_load_seconds=state["model_load_seconds"])
        if state["protocol"] != PROTOCOL or state["version"] != VERSION:
            raise ReplayError(f"expected speech.cpp {VERSION} worker protocol {PROTOCOL}")
        if not isinstance(actual_device, str) or actual_device.casefold() != args.device.casefold():
            raise ReplayError(f"expected Vulkan device {args.device!r}, got {actual_device!r}")
        if (model.get("architecture"), model.get("task"), model.get("sample_rate"), model.get("frame_samples")) != (
            "haru", "dialogue", SAMPLE_RATE, FRAME_SAMPLES
        ):
            raise ReplayError("expected Haru dialogue model with 3,200-sample frames at 24 kHz")
        state["weight_type"] = model.get("weight_type")
        state["phase"] = "reference encoding"
        reference_start = worker.send({"type": "add_voice", "id": "voice", "name": VOICE, "path": args.reference})
        state["reference_submit_monotonic_ns"] = reference_start
        _, reference_ready = worker.expect("end", "voice", timeout=180)
        state["reference_ready_monotonic_ns"] = reference_ready
        state["reference_seconds"] = seconds(reference_start, reference_ready)
        for index, (name, path) in enumerate(zip(names, args.inputs), start=1):
            state["phase"] = f"call {name}"
            caller = caller_pcm(path)
            agent, metrics = replay(worker, f"call-{index}", caller, options)
            start_ns = metrics["dialogue_submit_monotonic_ns"]
            end_ns = metrics["end_ready_monotonic_ns"]
            samples = [sample for sample in sampler.samples if start_ns <= sample["monotonic_ns"] <= end_ns]
            metrics.update({
                "dataset": name,
                "input_file": path.name,
                "session_index": index,
                "worker": {k: state[k] for k in ("version", "protocol", "device", "weight_type",
                                                 "model_load_seconds", "reference_seconds")},
                "options": options,
                "vram": {"telemetry_file": telemetry_path.name, **vram_summary(samples)},
            })
            save_call(name, caller, agent, metrics)
            state["completed_calls"].append(name)
            ttfa = metrics["candidate_ttfa"]
            emit("call", dataset=name, session_index=index, session_seconds=metrics["session_seconds"],
                 initial_frame_seconds=metrics["initial_frame_seconds"], rtf=metrics["rtf"],
                 input_processing_rtf=metrics["input_processing_rtf"],
                 candidate_ttfa_seconds=ttfa["ready_seconds"] if ttfa else None,
                 session_peak_vram_mib=metrics["vram"]["peak_used_mib"])
        state["phase"] = "worker shutdown"
    state["phase"] = "complete"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("speech_bin", metavar="SPEECH_BIN")
    parser.add_argument("model", metavar="MODEL_GGUF")
    parser.add_argument("device", metavar="DEVICE", help="explicit Vulkan device name, e.g. Vulkan0")
    parser.add_argument("reference", metavar="REFERENCE_WAV")
    parser.add_argument("card", metavar="CARD", type=Path)
    parser.add_argument("inputs", metavar="INPUT_WAV", nargs="+", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"Vulkan[0-9]+", args.device, flags=re.IGNORECASE):
        parser.error("DEVICE must name an explicit Vulkan device, e.g. Vulkan0")
    names = [path.name.removesuffix(".caller.wav") if path.name.endswith(".caller.wav") else path.stem
             for path in args.inputs]
    if not all(names) or len(set(names)) != len(names):
        parser.error("input WAVs must have distinct, non-empty dataset names")
    telemetry_path = Path(f"{names[0]}.vram.json")
    sampler = VramSampler()
    state = {"phase": "call card", "requested_device": args.device, "completed_calls": []}
    status = 0
    try:
        run(args, names, telemetry_path, sampler, state)
    except (ReplayError, OSError, ValueError, EOFError, wave.Error, subprocess.SubprocessError) as exc:
        state["error"] = str(exc)
        status = 1
    except KeyboardInterrupt:
        state["error"] = "interrupted"
        status = 130
    finally:
        sampler.stop()
        if state.get("error"):
            print(f"gpu-replay: {state['phase']}: {state['error']}", file=sys.stderr)
        if sampler.error:
            print(f"gpu-replay: {sampler.error}", file=sys.stderr)
            status = status or 1
        summary = vram_summary(sampler.samples)
        try:
            write_json(telemetry_path, {
                **state, "measurement": "nvidia-smi device-total memory.used (MiB)",
                "poll_interval_seconds": VRAM_INTERVAL_SECONDS, "sampling_error": sampler.error,
                **summary, "samples": sampler.samples,
            })
            emit("vram", file=telemetry_path.name, **summary)
        except OSError as exc:
            print(f"gpu-replay: writing VRAM telemetry: {exc}", file=sys.stderr)
            status = status or 1
    return status


if __name__ == "__main__":
    sys.exit(main())
