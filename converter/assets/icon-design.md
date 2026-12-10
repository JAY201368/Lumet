# Lumet identity

The Lumet mark is a folded path of light forming an L. A cool leading plane suggests sensor data; the warm diamond is the light captured and shaped in the photographic workbench. The simple, open geometry remains recognizable at small sizes.

The mark uses sea glass `#6bd8ce`, warm ivory `#f4f0df`, and amber `#ffb879`. The desktop icon places it on a subtly shaded deep slate rounded square with transparent outer corners. The standalone SVG uses the same geometry and colors on a transparent background for the Studio header and browser favicon.

From the repository root, regenerate the master and SVG, package macOS and Windows icons, and update the documentation copy:

```sh
python3 converter/assets/generate_logo.py
python3 converter/build_icons.py
cp converter/assets/icon.png docs/assets/icon.png
```

Both Python commands require Pillow. Outputs are `converter/assets/icon.png`, `icon.icns`, `icon.ico`, `converter/web/lumet-mark.svg`, and the byte-identical `docs/assets/icon.png`.
