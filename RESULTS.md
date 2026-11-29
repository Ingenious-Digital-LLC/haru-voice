# Haru-4B Phase 0

## Mac mini: blocked at smoke

The Mac mini (M4, 16 GB) reached **19% system-wide free memory** while loading the official 8-bit MLX model. The guard killed the model process at the required 25% floor. The two CI runner VMs on the same machine kept running and were not changed.

### Setup

```sh
uv venv --python 3.12.16 .venv
uv pip sync --python .venv/bin/python requirements-mlx.txt
HF_HUB_DISABLE_IMPLICIT_TOKEN=1 .venv/bin/python -c 'from haru_mlx.hub import resolve_checkpoint; resolve_checkpoint("higurashi-ai/Haru-4B", revision="8d6e83bcd3701a76fc27a764965665da1df7da78")'
```

The first install used `haru-mlx`, which failed because the package metadata names it `haru-speech-mlx`. The pinned install succeeded (Haru 0.1.0, MLX 0.32.5, Python 3.12.16). Public checkpoint revision `8d6e83bcd3701a76fc27a764965665da1df7da78` downloaded anonymously into the Hugging Face cache in 99 seconds. The official loader quantizes the backbone to 8-bit at load time; the published source weights are bfloat16. No 4-bit fallback was attempted.

### Smoke

Generated separate synthetic caller and reference clips with macOS `say` to AIFF and converted with `ffmpeg` to mono 24 kHz WAV. Delayed the caller by 5.5 seconds and padded the input to exactly 30 seconds. Ran `bash guarded-replay.sh samples/smoke.log samples/smoke.wav` using the official headless session API.

| Metric | Observed |
|---|---:|
| Free memory before model load | 69% |
| Free memory at cutoff | 19% |
| Free memory after the abort | 68% |
| Elapsed timed process | 5.88 s |
| Maximum resident set size (`time -l`) | 1,105,559,552 bytes |
| Peak memory footprint (`time -l`; distinct from RSS) | 8,817,070,016 bytes |
| Time to first audio / real-time factor | Not measured: loading was interrupted |

The guard exited with status 25. No model audio or mixed call was produced. The smoke never reached the character card, so the appointment card was not exercised. The 8 kHz μ-law evaluation, per-turn metrics and scores, and both sample calls were not run.

### Pause-based retry: not started

One runner was busy with a job. Pausing the runner VMs safely was not possible with their current setup, so neither was changed.

### Guarded retry with both runners active

The retry left both runners untouched. The revised guard aborted below 12% system-wide free memory or above 2,048 MiB of total swap used. It sampled `memory_pressure` and `sysctl -n vm.swapusage` about every 250 ms plus command time.

| Metric | Observed |
|---|---:|
| Free memory before load / minimum sampled | 80% / 28% |
| Swap used before load / maximum sampled | 555.690 / 2,080.690 MiB |
| Increase in swap used | 1,525.000 MiB |
| Elapsed timed process | 12.84 s |
| Maximum resident set size (`time -l`) | 1,753,743,360 bytes |
| Peak memory footprint (`time -l`; distinct from RSS) | 9,734,344,928 bytes |

Swap crossed the ceiling while the 8-bit model was still loading. The guard killed the process and exited 25. No first audio or real-time factor was measured; telephony evaluation and both mixed calls remain unrun.

### Phase 1 verdict from the Mac run

Defer Colab LoRA. The smoke established a Mac capacity limit with both runners active, not a script-adherence baseline. Repeat the 8-bit smoke in an approved window with more available memory, then finish the telephony baseline before deciding whether to fine-tune.

## Phase 0 on the GPU lane

The GPU box fit Haru at Q8_0 and replayed all 30 seconds of clean synthetic input. The cold smoke ran slower than real time because the first frame took 39.832 s. Processing the 225 caller frames after that was faster than real time.

### Runtime and preflight

| Resource | Observed before setup |
|---|---:|
| RTX 2070 SUPER VRAM, total / free / driver-reserved | 8,192 / 7,800 / 392 MiB |
| Guest RAM, total / available | 7,873 / 7,090 MiB |
| Guest swap | 0 MiB |
| Free disk | 43 GiB |

Used [speech.cpp v0.11.2](https://github.com/nyosegawa/speech.cpp/releases/tag/v0.11.2) on NVIDIA Vulkan (`Vulkan0`). Upstream reports a working 8 GB Turing run; this build uses the GPU box's existing driver and needs no CUDA toolkit. The [pinned Haru Q8_0 file](https://huggingface.co/sakasegawa/Haru-4B-GGUF/blob/fc026182f7bbfaa0400b2d44358a5e9e327b957f/Haru-4B-Q8_0.gguf) is 6,623,102,720 bytes and includes the audio codec and head. Verified both downloads against their published SHA-256 digests. This layout is not usable in llama.cpp. No BF16 or lower-bit run was attempted.

See [GPU lane pins](requirements-gpu.txt) for the release archive and checkpoint digests.

The first user-local eSpeak NG bootstrap lacked audio libraries; extracting the package resolver's full dependency set fixed it. Synthetic fixtures used eSpeak NG 1.51 and FFmpeg 7.0.2.

### Clean smoke

[`gpu-fixtures.py`](gpu-fixtures.py) produced the caller and voice reference. [`gpu-replay.py`](gpu-replay.py) used the appointment card, English, seed 0, speak-first, a 36 s context cap and no runtime warm-up. It sent all 225 caller frames and received 226 agent frames, including the opening frame. Both stems and the 30.133 s mixed WAV were written.

| Metric | Observed |
|---|---:|
| Model load / reference encoding | 9.967 / 16.184 s |
| First sustained audible output after dialogue submit | 40.485 s |
| Worker launch to first sustained audible output, including load and reference encoding | 66.646 s |
| Dialogue wall time / real-time factor | 49.404 s / 1.647 |
| Input-only real-time factor after initial prompt | 0.316 |
| Caller-frame compute p50 / p99 | 38.8 / 44.6 ms |
| Peak used VRAM, load / reference / dialogue | 6,321 / 6,431 / 6,861 MiB |
| Maximum process RSS, GNU `time` | 865,544 KiB |

First audio is the ready time of the first of two consecutive 133 ms agent frames with RMS at least 0.01. VRAM is sampled device-wide used memory, not allocator totals. The RSS figure is the maximum process RSS reported for the replay invocation, not whole-VM RAM. Technical smoke passed. The model spoke an inbound greeting, then asked what kind of appointment the caller wanted and never repeated the selected time.

### Offline 8 kHz μ-law calls

Two fresh sessions on one new worker reused the card, synthetic reference and seed. For each caller turn, FFmpeg encoded mono G.711 μ-law at 8 kHz, then decoded and upsampled to the model's 24 kHz PCM rate before placement on a fixed 30 s caller track. The agent track stayed at 24 kHz. This was file replay, not a live call, and the caller did not react to what the model said.

| Session | Opening first audio | Dialogue RTF | Input-only RTF | Caller-frame p50 / p99 | Peak device VRAM |
|---|---:|---:|---:|---:|---:|
| Slot | 655 ms | 0.332 | 0.308 | 40.1 / 46.7 ms | 6,668 MiB |
| Callback | 595 ms | 0.323 | 0.300 | 39.3 / 44.1 ms | 6,669 MiB |

The new worker loaded in 8.038 s and encoded the reference in 0.377 s; its first dialogue frame took 0.617 s. The smoke's first dialogue frame took 39.832 s. The runs did not isolate the cause of the cold penalty. The two-call invocation peaked at 558,108 KiB process RSS, 6,321 MiB VRAM during load and 6,431 MiB during reference encoding. Median VRAM sampling intervals were 129 ms in the smoke and 127 ms here; sampled peaks can miss transients.

First-audio offset on caller turns is the offline ready time of the response-onset frame minus the submit time of the caller's end-of-speech frame. Turn gap is the same comparison on the audio timeline, not the replay compute clock. Negative values indicate overlap. Onsets and caller ends are estimates from the separate stems at 10 ms resolution, using a sustained −40 dBFS RMS gate and matching responses by text. An unrelated interruption or a burst without intelligible speech is not counted as a turn response. Opening first-audio times use the smoke's 133 ms frame gate. Per-turn VRAM is the sampled peak from caller onset to the matched reply's end, or from dialogue submit for the opening.

Coherence and script adherence are scored separately: 5 correct, 4 minor issue, 3 relevant but incomplete, 2 material error, 1 no applicable action. An independent Qwen3-ASR-0.6B Q8_0 transcription of each agent stem confirmed the main failures. Where it and the model's emitted text disagreed on exact wording, the wording is not scored as certain.

| Call and turn | First audio | Turn gap | Peak VRAM | Coherence / adherence | Evidence |
|---|---:|---:|---:|---:|---|
| Slot: opening | 655 ms | N/A | 6,650 MiB | 4 / 2 | Identifies the clinic and desk, but speaks as if the caller dialed in and never asks for the name. |
| Slot: name confirmation | 126 ms | +460 ms | 6,656 MiB | 3 / 2 | Asks how it can help over the confirmation, then acknowledges an appointment without offering either slot. |
| Slot: Thursday at 2 PM | −40 ms | −90 ms | 6,656 MiB | 2 / 2 | Talks over the end of the choice and substitutes Tuesday at 10 AM. No clear close. |
| Callback: opening | 595 ms | N/A | 6,669 MiB | 4 / 2 | Same inbound greeting and missing name check. |
| Callback: name confirmation | 120 ms | +460 ms | 6,669 MiB | 3 / 2 | Same interruption and no time-slot offer. |
| Callback: call me later | −79 ms | −200 ms | 6,669 MiB | 3 / 2 | Agrees to call back and proposes putting the caller on a list instead of asking when. No list or booking tool was run. |
| Callback: tomorrow at 3 PM | 922 ms | +3,030 ms | 6,669 MiB | 2 / 1 | Early overlapping audio did not yield a substantive response. The later response did not confirm the time; its exact closing words are unclear. |

Neither call completed the script. There were no bookings or callbacks: this was an offline, tool-free model replay. Two fixed scripts are enough to identify these failures, not to establish a population success rate, live barge-in quality or caller-perceived latency.

### Sample calls and reproduction

Both mixed calls are 30.133 s, mono PCM16 at 24 kHz, checked against the separate caller and agent stems. Following the [publication policy](MODEL_NOTES.md), audio, stems, metrics and ASR output stay out of the repository. The two mixed calls, as MP3, are attached to the v0.1-phase0 release and linked from the [README](README.md); `make replay` regenerates them.

On the GPU box, put eSpeak NG and FFmpeg on `PATH`. Point `SPEECH_BIN` and `HARU_GGUF` at the verified release executable and Q8_0 file using absolute paths. From the repository root:

```bash
repo=$PWD
mkdir -p samples/replay
cd samples/replay
python3 "$repo/gpu-fixtures.py" smoke
/usr/bin/time -v python3 "$repo/gpu-replay.py" "$SPEECH_BIN" "$HARU_GGUF" Vulkan0 \
  reference.wav "$repo/call-card.txt" smoke.caller.wav
python3 "$repo/gpu-fixtures.py" telephony
/usr/bin/time -v python3 "$repo/gpu-replay.py" "$SPEECH_BIN" "$HARU_GGUF" Vulkan0 \
  reference.wav "$repo/call-card.txt" slot.caller.wav callback.caller.wav
```

### Phase 1 verdict

**Do not start Colab LoRA on this evidence.** Q8_0 fits and processes caller frames faster than real time after initialization, but the base model failed both appointment scripts. The cold-start penalty also prevents opening an outbound call on demand. Keep the existing voice stack; the next acceptance check is whether a warmed Haru worker can voice externally supplied text reliably while a text agent owns the script. Measure that without training before committing to LoRA.
