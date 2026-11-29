<p align="center">
  <img src="docs/hero.svg" alt="Haru voice, Phase 0, by Ingenious Digital" width="100%">
</p>

<p align="center">
  <img alt="Phase 0: baseline" src="https://img.shields.io/badge/phase%200-baseline-f0572e?labelColor=000&style=flat-square">
  <img alt="Scripts passed: 0 of 2" src="https://img.shields.io/badge/phone%20scripts-0%20of%202-ff3d3d?labelColor=000&style=flat-square">
  <img alt="Model: Haru-4B Q8_0, Apache-2.0" src="https://img.shields.io/badge/model-Haru--4B%20Q8__0-f3efe9?labelColor=000&style=flat-square">
  <img alt="GPU: 8 GB" src="https://img.shields.io/badge/GPU-8%20GB-f3efe9?labelColor=000&style=flat-square">
  <a href="LICENSE"><img alt="Code: MIT" src="https://img.shields.io/badge/code-MIT-f0572e?labelColor=000&style=flat-square"></a>
</p>

[Haru-4B](https://huggingface.co/higurashi-ai/Haru-4B) is an open full-duplex speech model: it
listens and talks at the same time, frame by frame, with no separate speech-to-text or
text-to-speech step. We wanted to know whether it could run a short outbound appointment call on
one 8 GB consumer GPU, over phone-quality audio, before spending anything on fine-tuning it.

**Short answer: it runs, it keeps up, and it did not follow the script.** At 8-bit (Q8_0) it fits
in 6.9 GB of VRAM and processes caller audio about three times faster than real time once warm.
It passed neither of the two phone scripts. On this evidence we are not fine-tuning it, and our
current voice stack stays in place.

## Listen

Both calls are 30 seconds, offline file replays. The caller is a synthetic voice reading a fixed
script through an 8 kHz phone codec; it does not react to what Haru says.

<p align="center">
  <a href="https://github.com/Ingenious-Digital-LLC/haru-voice/releases/download/v0.1-phase0/haru-phase0-slot.mp3"><img src="docs/waveform-slot.svg" alt="Call 1 waveform: caller above, Haru below" width="100%"></a>
</p>

**[Play call 1: choosing a slot](https://github.com/Ingenious-Digital-LLC/haru-voice/releases/download/v0.1-phase0/haru-phase0-slot.mp3)** (MP3, 30 s)

<p align="center">
  <a href="https://github.com/Ingenious-Digital-LLC/haru-voice/releases/download/v0.1-phase0/haru-phase0-callback.mp3"><img src="docs/waveform-callback.svg" alt="Call 2 waveform: caller above, Haru below" width="100%"></a>
</p>

**[Play call 2: asking for a callback](https://github.com/Ingenious-Digital-LLC/haru-voice/releases/download/v0.1-phase0/haru-phase0-callback.mp3)** (MP3, 30 s)

Grey is the caller, ember is Haru. The recordings are attached to the
[v0.1-phase0 release](https://github.com/Ingenious-Digital-LLC/haru-voice/releases/tag/v0.1-phase0)
rather than committed: our [publication policy](MODEL_NOTES.md) keeps generated audio out of
Git. `make replay` regenerates both calls.

Both voices are synthetic. The caller is eSpeak NG reading the script, and Haru's voice comes from
a short eSpeak NG reference clip. We used no real recordings and cloned no one's voice; see
[`MODEL_NOTES.md`](MODEL_NOTES.md). In both calls Haru starts its reply while the caller is still
finishing, and it never offers the two time slots the card gives it.

## The test

<p align="center">
  <img src="docs/pipeline.svg" alt="Caller script, phone codec, Haru-4B, scoring" width="100%">
</p>

The character card ([`call-card.txt`](call-card.txt)) describes an appointment desk at a
fictional clinic making an outbound confirmation call. It should confirm the name, offer Tuesday
at 10 AM or Thursday at 2 PM, repeat the caller's choice and close. If the caller asks to be
called later, it should ask when, repeat the time and close.

Each caller turn was encoded to G.711 mu-law at 8 kHz, decoded, and upsampled to the model's
24 kHz before replay. Haru ran in [speech.cpp v0.11.2](https://github.com/nyosegawa/speech.cpp)
on Vulkan, on an 8 GB Turing card (RTX 2070 SUPER), with the
[Q8_0 GGUF](https://huggingface.co/sakasegawa/Haru-4B-GGUF) and a pinned, checksum-verified
download. An independent Qwen3-ASR transcript of each Haru track backed up the scoring.

## Results

| Measure | Call 1 (slot) | Call 2 (callback) |
|---|---:|---:|
| First audio after the call opens | 655 ms | 595 ms |
| Real-time factor, whole dialogue | 0.332 | 0.323 |
| Real-time factor, caller input only | 0.308 | 0.300 |
| Compute per 133 ms caller frame, p50 / p99 | 40.1 / 46.7 ms | 39.3 / 44.1 ms |
| Peak VRAM (device) | 6,668 MiB | 6,669 MiB |
| Script completed | no | no |

A real-time factor under 1 means faster than the audio itself. The first run on a fresh worker
was much slower: its first frame took 39.8 s, so the whole cold dialogue ran at a factor of 1.65
and first audio arrived 40.5 s after the call opened. A warm worker answered in about 0.6 s. We
did not isolate the cause of the cold penalty. Peak VRAM across all runs was 6,861 MiB.

<p align="center">
  <img src="figures/first-audio.svg" alt="First-audio offset per turn" width="49%">
  <img src="figures/vram-telephony.svg" alt="Device VRAM over the two-call run" width="49%">
</p>

### Turn by turn

Scores are 5 (correct) to 1 (no applicable action), for coherence and for script adherence.

| Call and turn | First audio | Gap after caller | Coherence / adherence | What happened |
|---|---:|---:|---:|---|
| Slot: opening | 655 ms | | 4 / 2 | Names the clinic and desk, but speaks as if the caller dialled in and never asks for the name. |
| Slot: name confirmed | 126 ms | +460 ms | 3 / 2 | Asks how it can help over the confirmation, then acknowledges an appointment without offering either slot. |
| Slot: "Thursday at 2 PM" | −40 ms | −90 ms | 2 / 2 | Talks over the end of the choice and substitutes Tuesday at 10 AM. No clear close. |
| Callback: opening | 595 ms | | 4 / 2 | The same inbound greeting and missing name check. |
| Callback: name confirmed | 120 ms | +460 ms | 3 / 2 | The same interruption, and no time-slot offer. |
| Callback: "call me later" | −79 ms | −200 ms | 3 / 2 | Agrees to call back and proposes a list instead of asking when. |
| Callback: "tomorrow at 3 PM" | 922 ms | +3,030 ms | 2 / 1 | Early overlapping audio with nothing in it; the later reply does not confirm the time. |

A negative gap means Haru started before the caller finished. Two fixed scripts are enough to
show these failures. They are not enough to estimate a success rate, live barge-in quality or
the latency a caller would notice.

## What we tried first

The first attempt ran the official 8-bit MLX build on a 16 GB Apple M4 Mac mini that also runs
two CI runner VMs. A memory guard stopped the model while it was still loading, once at 19% free
memory and once when swap grew past 2 GB, so the test moved to the GPU. The full log is in [`RESULTS.md`](RESULTS.md).

## What is next

Fine-tuning (a LoRA on Colab) was the planned Phase 1. We are not starting it: the base model
fits and keeps up, but it does not follow a simple card, and the cold start rules out opening an
outbound call on demand. The next check is narrower. Keep a Haru worker warm, let a text agent
own the script, and measure whether Haru reliably voices the text it is given.

## Reproduce

[`RESULTS.md`](RESULTS.md) has the method in full, and [`requirements-gpu.txt`](requirements-gpu.txt)
pins the speech.cpp release and the Q8_0 file by digest. Neither of these loads model weights:

```bash
make check   # CPU prerequisites, and prints the GPU command plan
make test    # metric tests on synthetic PCM
```

On a Linux machine with a Vulkan GPU, eSpeak NG and FFmpeg, set `SPEECH_BIN` and `HARU_GGUF` to
absolute paths and run `make replay`. It writes the clean smoke and both phone calls under
`samples/replay/`. `python3 figures/plot.py` regenerates the figures. Provenance and licences
for each model file are in [`MODEL_NOTES.md`](MODEL_NOTES.md).

## Licence

Our scripts are under the [MIT licence](LICENSE), and the text and figures under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Haru-4B and its GGUF conversion are
Apache-2.0 (the GGUF also carries MIT notices for its codec) and are not included; speech.cpp is
MIT. Every voice in the test is synthetic. The figures embed the Archivo Black font, Copyright 2017 The
Archivo Black Project Authors, under the [SIL Open Font License 1.1](docs/fonts/OFL-ArchivoBlack.txt).

<p align="center"><sub>Built by <a href="https://github.com/Ingenious-Digital-LLC">Ingenious Digital</a>.</sub></p>
