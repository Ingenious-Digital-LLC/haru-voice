"""Replay 24 kHz synthetic input through the official Haru MLX session."""
import argparse
import json
from pathlib import Path
from time import perf_counter

from replay_metrics import real_time_factor


def main():
    import numpy as np
    from haru_mlx.audio import SAMPLE_RATE, load_audio, prepare_reference, save_audio
    from haru_mlx.models import load_model
    from haru_mlx.session import DuplexConfig, DuplexSession

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('card', type=Path)
    parser.add_argument('inputs', nargs='+', type=Path)
    args = parser.parse_args()
    print('Loading official 8-bit model', flush=True)
    model = load_model('higurashi-ai/Haru-4B',
                       revision='8d6e83bcd3701a76fc27a764965665da1df7da78', quantize=8)
    reference = prepare_reference(load_audio(args.reference))
    card = args.card.read_text().strip()
    size = model.config.frame_samples
    for path in args.inputs:
        user = load_audio(path)
        count = -(-len(user) // size)
        user = np.pad(user, (0, count * size - len(user)))
        start = perf_counter()
        session = DuplexSession(model, card, reference, DuplexConfig(
            seed=0, speak_first=True, max_frames=count + 1))
        frames = []
        rows = []
        for index in range(count):
            before = perf_counter()
            frame = (session.step(user[(index - 1) * size:index * size])
                     if index else session.start())
            audio = np.asarray(frame.audio)
            ready = perf_counter()
            rows.append(dict(t=index * size / SAMPLE_RATE, ready=ready - start,
                             compute=ready - before, rms=float(np.sqrt(np.mean(audio ** 2))),
                             text=frame.text))
            frames.append(audio)
        elapsed = perf_counter() - start
        reply = np.concatenate(frames)
        save_audio(path.with_suffix('.mixed.wav'), (user + reply) * 0.5)
        path.with_suffix('.json').write_text(json.dumps(dict(
            seconds=len(user) / SAMPLE_RATE, elapsed=elapsed, frames=rows), indent=2))
        first = next((r for r in rows if r['rms'] >= 0.01), None)
        print(path, 'RTF', round(real_time_factor(elapsed, len(user), SAMPLE_RATE), 3),
              'first audible', first, flush=True)
        print(''.join(r['text'] for r in rows).strip(), flush=True)


if __name__ == '__main__':
    main()
