"""Generate the Lumet master icon and its matching standalone SVG mark."""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'converter' / 'assets'
WEB = ROOT / 'converter' / 'web'
SCALE = 4
SIZE = 1024

# A folded light path: the cool leading edge and warm light point are
# deliberately large enough to survive reduction to a 16 px favicon.
SHAPES = (
    ('#6bd8ce', 'M20 27 L36 18 L36 66 L20 76 Z',
     [(20, 27), (36, 18), (36, 66), (20, 76)]),
    ('#f4f0df', 'M36 18 L45 23 L45 63 L79 63 L70 80 L20 80 L20 76 L36 66 Z',
     [(36, 18), (45, 23), (45, 63), (79, 63), (70, 80), (20, 80), (20, 76), (36, 66)]),
    ('#ffb879', 'M69 20 L81 32 L69 44 L57 32 Z',
     [(69, 20), (81, 32), (69, 44), (57, 32)]),
)


def main():
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">']
    svg.extend(f'  <path fill="{color}" d="{path}"/>' for color, path, _ in SHAPES)
    svg.append('</svg>')
    (WEB / 'lumet-mark.svg').write_text('\n'.join(svg) + '\n', encoding='utf-8')

    n = SIZE * SCALE
    # Supersampled rounded tile, with a quiet vertical tonal shift.
    mask = Image.new('L', (n, n))
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle((64*SCALE, 64*SCALE, 960*SCALE, 960*SCALE),
                         radius=215*SCALE, fill=255)
    tile = Image.new('RGBA', (n, n))
    for y in range(64*SCALE, 961*SCALE):
        t = (y / SCALE - 64) / 896
        color = (round(39 - 18*t), round(52 - 22*t), round(58 - 21*t), 255)
        # The stripe is clipped to the rounded silhouette by the mask below.
        ImageDraw.Draw(tile).line((64*SCALE, y, 960*SCALE, y), fill=color)
    tile.putalpha(mask)
    draw = ImageDraw.Draw(tile)
    # Fine inset keyline gives the dark tile definition against dark docks.
    draw.rounded_rectangle((68*SCALE, 68*SCALE, 956*SCALE, 956*SCALE),
                           radius=211*SCALE, outline=(91, 113, 115, 255), width=2*SCALE)
    # Mark fills the tile while keeping comfortable optical breathing room.
    for color, _, points in SHAPES:
        xy = [((162 + x * 7) * SCALE, (162 + y * 7) * SCALE) for x, y in points]
        draw.polygon(xy, fill=color)
    tile.resize((SIZE, SIZE), Image.Resampling.LANCZOS).save(ASSETS / 'icon.png')


if __name__ == '__main__':
    main()
