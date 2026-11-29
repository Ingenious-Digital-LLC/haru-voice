# Haru-4B model notes

## License and provenance

- **Mac MLX:** The [official Haru-4B checkpoint at `8d6e83b`](https://huggingface.co/higurashi-ai/Haru-4B/tree/8d6e83bcd3701a76fc27a764965665da1df7da78) publishes bfloat16 weights under Apache License 2.0. The [official MLX implementation at `7fe6b76`](https://github.com/higurashi-ai/Haru/tree/7fe6b7665f8bf035998f401f8cb779fbe53f2751) is also Apache-2.0. It quantizes the backbone and embedding table to 8-bit at load time. The Mac mini did not finish loading the checkpoint.
- **Linux Vulkan:** The [Haru Q8_0 GGUF at `fc02618`](https://huggingface.co/sakasegawa/Haru-4B-GGUF/tree/fc026182f7bbfaa0400b2d44358a5e9e327b957f) is an upstream community conversion of that same checkpoint. Its publisher identifies Apache-2.0 for Haru and MIT for the bundled VibeVoice acoustic codec parameters, and ships both notices. It is a speech.cpp-specific GGUF, not the official MLX model. See [GPU pins](requirements-gpu.txt) for the exact file and digest.

## What this showcase publishes

Publish original replay and fixture-generation code, synthetic scripts, aggregate or numeric-only metrics, figures, and reproduction instructions with links to upstream artifacts. Keep required attribution and notices with any material copied from upstream. **This repository does not redistribute model weights**, including quantized files, adapters, or model caches. That is a showcase policy, not a claim that Apache-2.0 or MIT prohibits redistribution. Download the artifacts from their upstream releases.

## Synthetic voices only

Generate caller and reference voices with a stock speech synthesizer. Do not use real caller recordings, upload microphone captures, or clone or imitate identifiable people. Keep generated audio, stems, mixed calls, raw transcripts, and other replay artifacts out of Git. The two Phase 0 sample calls are published as MP3 assets of the v0.1-phase0 release instead. The synthetic appointment evaluation was offline and tool-free: it made no calls, bookings, or callbacks. [Phase 0](RESULTS.md) documents the base model's script failures; these results do not establish suitability for live calls.
