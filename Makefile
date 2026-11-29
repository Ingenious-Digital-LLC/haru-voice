PYTHON ?= python3
DEVICE ?= Vulkan0

.PHONY: check replay test check-cpu check-gpu

check: check-cpu
	@$(MAKE) --no-print-directory -n replay

check-cpu:
	@$(PYTHON) -B gpu-fixtures.py --help >/dev/null
	@$(PYTHON) -B gpu-replay.py --help >/dev/null
	@command -v ffmpeg >/dev/null || { echo 'FFmpeg is required' >&2; exit 1; }

check-gpu:
	@test "$$(uname -s)" = Linux || { echo 'Run GPU replay on the Linux Vulkan GPU box' >&2; exit 1; }
	@command -v espeak-ng >/dev/null || { echo 'eSpeak NG is required' >&2; exit 1; }
	@command -v nvidia-smi >/dev/null || { echo 'nvidia-smi is required' >&2; exit 1; }
	@/usr/bin/time -v true 2>/dev/null || { echo 'GNU time is required' >&2; exit 1; }
	@case "$(SPEECH_BIN)" in /*) test -f "$(SPEECH_BIN)" && test -x "$(SPEECH_BIN)" ;; *) false ;; esac || { echo 'Set SPEECH_BIN to the absolute path of the executable' >&2; exit 1; }
	@case "$(HARU_GGUF)" in /*) test -f "$(HARU_GGUF)" && test -r "$(HARU_GGUF)" ;; *) false ;; esac || { echo 'Set HARU_GGUF to the absolute path of the pinned checkpoint' >&2; exit 1; }
	@printf '%s\n' "$(DEVICE)" | grep -Eiq '^Vulkan[0-9]+$$' || { echo 'Set DEVICE to a Vulkan device, e.g. Vulkan0' >&2; exit 1; }

replay: check-cpu check-gpu
	mkdir -p samples/replay
	cd samples/replay && $(PYTHON) -B ../../gpu-fixtures.py smoke
	cd samples/replay && /usr/bin/time -v $(PYTHON) -B ../../gpu-replay.py "$(SPEECH_BIN)" "$(HARU_GGUF)" "$(DEVICE)" reference.wav ../../call-card.txt smoke.caller.wav
	cd samples/replay && $(PYTHON) -B ../../gpu-fixtures.py telephony
	cd samples/replay && /usr/bin/time -v $(PYTHON) -B ../../gpu-replay.py "$(SPEECH_BIN)" "$(HARU_GGUF)" "$(DEVICE)" reference.wav ../../call-card.txt slot.caller.wav callback.caller.wav

test: check-cpu
	$(PYTHON) -B -m unittest -v test_replay_metrics
