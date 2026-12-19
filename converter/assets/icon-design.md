# Lumet identity

The silver-edged photo in `converter/web/lumet-mark.svg` shows Mount Fuji above the Kawaguchiko Lawson storefront before and after color grading. The angled glass filter reveals a deep blue twilight sky, cool snow and warmly lit shop windows. The muted left side represents the starting image. The hand-drawn script in `converter/web/lumet-wordmark.svg` keeps the Studio lettering consistent offline across platforms.

Edit the SVG directly. From the repository root, render the master and documentation copy, then package the macOS and Windows icons with Pillow and resvg-py.

```sh
uv run --with pillow --with resvg-py converter/assets/generate_logo.py
uv run --with pillow converter/build_icons.py
```
