"""Render the Studio SVG as a transparent desktop icon and documentation image."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFilter
from resvg_py import svg_to_bytes

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'converter' / 'assets'
MARK = ROOT / 'converter' / 'web' / 'lumet-mark.svg'


def main():
    mark = Image.open(BytesIO(svg_to_bytes(svg_path=str(MARK), width=1920)))
    canvas = Image.new('RGBA', (2048, 2048))
    shadow = mark.getchannel('A').filter(ImageFilter.GaussianBlur(26))
    canvas.paste((13, 10, 18, 100), (64, 92, 1984, 2012), shadow)
    canvas.alpha_composite(mark, (64, 56))
    icon = canvas.resize((1024, 1024), Image.Resampling.LANCZOS)
    icon.save(ASSETS / 'icon.png')
    (ROOT / 'docs' / 'assets' / 'icon.png').write_bytes((ASSETS / 'icon.png').read_bytes())


if __name__ == '__main__':
    main()
