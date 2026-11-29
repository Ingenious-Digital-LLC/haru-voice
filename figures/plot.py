"""Render Phase 0 CSV metrics as SVG, or extract numeric VRAM samples."""
import argparse
import csv
from html import escape
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent


def write_svg(path, title, height, elements):
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 {height}" '
        f'role="img" aria-label="{escape(title)}">\n'
        f'<g font-family="sans-serif" font-size="13" fill="currentColor">\n'
        f'<text x="16" y="25" font-size="16">{escape(title)}</text>\n'
        + '\n'.join(elements) + '\n</g>\n</svg>\n', encoding='utf-8')


def first_audio(rows, output):
    values = [(row['turn'], int(row['offset_ms'])) for row in rows]
    height = 96 + 28 * len(values)
    low = min(-100, *(value for _, value in values))
    high = max(1000, *(value for _, value in values))

    def x(value):
        return 265 + (value - low) * 395 / (high - low)

    baseline = x(0)
    elements = [
        '<text x="16" y="47">Opening: from dialogue submit. Caller turns: from caller end-frame submit.</text>',
        f'<path d="M {baseline:.2f} 56 V {height - 30}" stroke="currentColor"/>',
    ]
    for index, (turn, value) in enumerate(values):
        y = 72 + index * 28
        end = x(value)
        elements.extend((
            f'<text x="16" y="{y + 4}">{escape(turn)}</text>',
            f'<path d="M {baseline:.2f} {y} H {end:.2f}" stroke="currentColor" stroke-width="8"/>',
            f'<text x="{max(baseline, end) + 6:.2f}" y="{y + 4}">{value} ms</text>',
        ))
    elements.append(f'<text x="16" y="{height - 12}">Negative offsets indicate overlap.</text>')
    write_svg(output, 'Offline first-audio offset by turn', height, elements)


def vram(rows, output):
    points = [(float(row['elapsed_seconds']), int(row['used_mib'])) for row in rows]
    if not points:
        raise ValueError('no VRAM samples')
    stop = max(points[-1][0], 0.001)
    peak = max(1, max(used for _, used in points))
    coords = ' '.join(f'{85 + 585 * t / stop:.2f},{220 - 165 * used / peak:.2f}' for t, used in points)
    write_svg(output, 'Sampled device-wide VRAM', 270, [
        '<path d="M 85 55 V 220 H 670" fill="none" stroke="currentColor"/>',
        f'<polyline points="{coords}" fill="none" stroke="currentColor" stroke-width="2"/>',
        f'<text x="79" y="60" text-anchor="end">{peak} MiB</text>',
        '<text x="79" y="224" text-anchor="end">0 MiB</text>',
        '<text x="85" y="240">0 s</text>',
        f'<text x="670" y="240" text-anchor="end">{points[-1][0]:.2f} s</text>',
        '<text x="377" y="258" text-anchor="middle">Time since first sample</text>',
    ])


def extract_vram(source, output):
    samples = json.loads(source.read_text(encoding='utf-8'))['samples']
    if not samples:
        raise ValueError('no VRAM samples')
    start = samples[0]['monotonic_ns']
    with output.open('w', encoding='utf-8', newline='') as target:
        writer = csv.writer(target, lineterminator='\n')
        writer.writerow(('elapsed_seconds', 'used_mib'))
        writer.writerows((f"{(sample['monotonic_ns'] - start) / 1e9:.9f}", sample['used_mib'])
                         for sample in samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    latency = commands.add_parser('first-audio')
    latency.add_argument('source', nargs='?', type=Path, default=HERE / 'first-audio.csv')
    latency.add_argument('output', nargs='?', type=Path, default=HERE / 'first-audio.svg')
    for name in ('vram', 'extract-vram'):
        command = commands.add_parser(name)
        command.add_argument('source', type=Path)
        command.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.command == 'extract-vram':
        extract_vram(args.source, args.output)
    else:
        with args.source.open(encoding='utf-8', newline='') as source:
            plot = first_audio if args.command == 'first-audio' else vram
            plot(csv.DictReader(source), args.output)


if __name__ == '__main__':
    main()
