# Lithophane Studio

**English** · [中文](README.zh-CN.md)

Turn a photo into a **3D-printable lithophane 3MF file**. Print it, put it in front of a light, and the photo glows through — the same idea as MakerWorld's makeMyLithophane, but with **three previews**, **four build modes**, full parameter control, one-click best settings, and a red **Advanced** panel.

**Private by design:** everything runs locally. Photos are never uploaded, and there is no server or CDN dependency.

| Build | File | Best for | Status |
| --- | --- | --- | --- |
| 🐍 Python desktop (recommended) | `lithophane_studio.py` | fine control, CLI and batch jobs | 186 automated tests passing |
| 🌐 Web app, single file | `web/lithophane_studio.html` (中文) · `web/lithophane_studio_en.html` (English) | no install, open and use | 49 + 34 tests passing; its 3MF output is cross-checked against the Python implementation |

---

## Download: pick a build

### Desktop (Windows, portable zip, no installer)

| UI language | Download | Start |
| --- | --- | --- |
| 中文 | [`lithophane-studio-v1.2.0-zh.zip`](https://github.com/shito666/lithophane-studio/releases/latest) | unzip, then double-click `启动_图形界面.bat` |
| English | [`lithophane-studio-v1.2.0-en.zip`](https://github.com/shito666/lithophane-studio/releases/latest) | unzip, then double-click `Start_App_EN.bat` |

Unzip anywhere and double-click the launcher; it checks dependencies and opens the GUI. You need Python 3.9+ with numpy and Pillow (`pip install -r requirements.txt`).
Both zips ship the same files — both launchers, both web builds, and the tests. They differ only in the language of `START_HERE.txt` and the entry point they recommend.

### Web (single HTML file, no install)

Both zips include the web build at the package root. You can also open it straight from the repo:

| UI language | In the zip | In the repo |
| --- | --- | --- |
| 中文 | `lithophane_studio_zh.html` | [`web/lithophane_studio.html`](web/lithophane_studio.html) |
| English | `lithophane_studio_en.html` | [`web/lithophane_studio_en.html`](web/lithophane_studio_en.html) |

Open the file in Chrome, Edge, or Firefox. It runs fully offline; the photo never leaves your browser.

### From source

```bat
git clone https://github.com/shito666/lithophane-studio.git
cd lithophane-studio
:: Chinese UI (default)
python lithophane_studio.py
:: English UI
python lithophane_studio.py --lang en
```

`--lang` accepts `zh` or `en` (`--lang=en` works too). Without the flag, the app uses `LITHO_LANG` if set and otherwise starts in Chinese, so existing shortcuts keep working. The web build lives at `web/lithophane_studio.html` (Chinese) and `web/lithophane_studio_en.html` (English, generated — do not edit by hand).

---

## Quick start

### Option A: Python desktop (recommended)

> Double-click **`启动_图形界面.bat`** (Chinese) or **`Start_App_EN.bat`** (English). The launcher checks dependencies and opens the GUI.
> To check quality, double-click **`运行_全部测试.bat`**; it runs the Python suite, the web tests, and the cross-language check in sequence.

```bat
:: 1) Install dependencies (Python 3.9+, numpy and Pillow)
pip install -r requirements.txt

:: 2) Open the GUI
python lithophane_studio.py

:: ...or open the GUI with an image preloaded
python lithophane_studio.py my_photo.jpg
```

In the GUI, the flow is: **Load image** → adjust parameters → inspect previews → **Generate 3MF**.

The same engine also has a CLI, which is handy for batches:

```bat
:: flat | curved | circular | cylinder   (cylinder = lampshade)
python lithophane_studio.py photo.jpg -o out.3mf --mode curved --preview-dir previews
python lithophane_studio.py photo.jpg -o out.3mf --mode cylinder --set height_mm=90
:: keep a region of the image, as fractions of width/height
python lithophane_studio.py photo.jpg -o out.3mf --crop 0.25,0.15,0.5,0.5
:: one-click best settings
python lithophane_studio.py photo.jpg -o out.3mf --best
python lithophane_studio.py photo.jpg -o out.3mf --set min_thickness=0.6 --set px_per_mm=3
:: list every parameter
python lithophane_studio.py --list-params
:: validate an existing 3MF
python lithophane_studio.py --check out.3mf
:: run the full automated suite
python lithophane_studio.py --selftest
```

### Option B: single-file web app

Open `web/lithophane_studio.html` (or `web/lithophane_studio_en.html`) in any modern browser. The app is **fully offline**: the image is processed in your browser and never uploaded. Load image → adjust parameters → inspect previews → **Generate & download 3MF**.

Web app tips:

* **Size cap: 256 × 256 mm** (a common print-bed size); larger values are clamped to 256.
* **Mouse controls**: solid preview — drag to rotate, wheel to zoom. Flat and backlight previews — drag to pan, wheel to zoom. **Double-click the canvas or click "Reset view"** to restore the default camera.
* **Higher preview resolution**: 3D mesh sampling up to 120/200/300 (low/medium/high), 2D sampling up to 768/1280/2048. 2D previews use bilinear resampling, so zooming in no longer looks blocky; the canvas also scales with the window and high-DPI screens.
* While dragging, quality drops one step to stay smooth; on release it re-renders at full quality.

---

## Which build should I use?

| | 🐍 Python desktop | 🌐 Single-file web app |
| --- | --- | --- |
| Install | Python + numpy + Pillow | none — just open the HTML |
| Startup | fast | opens in your browser |
| Maximum size | 400 mm (adjustable) | **256 mm** (matches common print beds) |
| Detail density cap | 16 px/mm | 16 px/mm |
| Mesh cap | **12 million triangles** (6 million by default) | **6 million triangles** (3 million by default; browser memory limit) |
| Preview interaction | drag to rotate/pan, wheel to zoom | same |
| Preview rendering | per-pixel continuous surface (numpy) | per-pixel continuous surface (JS; a little slower but smooth) |
| Batch / scripting | ✅ CLI, scriptable | ❌ manual only |
| 3MF self-check | ✅ re-read and validated after writing: watertightness, normals, volume | ✅ structure checked after packing |
| Large exports | faster (native zip compression) | slower (browser compression), but no install |
| Best for | fine control, batches, largest sizes | a quick one-off without installing anything |

> Rule of thumb: **best results and batch work → Python desktop**; **zero setup and quick experiments → web app**. Both use the same algorithm and produce geometrically consistent 3MF files.

## How it compares to MakerWorld's generator

We dissected a `lithophane.3mf` exported from MakerWorld (`python tools/inspect_bambu.py file`):

| Item | MakerWorld export | This tool (matched) |
| --- | --- | --- |
| Outer size | 152 × 152 × 3.20 mm | 152 × 152 × 3.20 mm ✅ |
| Thickness range | about 0.8–3.2 mm | 0.8–3.2 mm ✅ |
| Vertices / triangles | 1,428,198 / 2,856,360 | 3,999,996 triangles at 100×100 mm and 10 px/mm (up to 16 px/mm) |
| Sampling density | about 5.5 points/mm (one point every 0.18 mm) | **10 points/mm by default (0.1 mm cells)** — finer than a 0.4 mm nozzle |
| Orientation | **already standing** (thickness along X/Y, printable as-is) | new **"standing"** advanced parameter gives the same result |
| File format | Bambu project file (slice settings + thumbnails, 24 MB) | clean model 3MF (36.8 MB at the same size), importable by any slicer |
| Preview | smooth continuous surface | per-pixel continuous surface shading (same approach) |

So the current state is: **per-pixel continuous-surface previews** (no more visible facets), **10 points/mm default detail density**, a **6-million-triangle cap (12 million maximum)**, **image size auto-matched on import**, a **proportional scale slider at the top**, and a **"standing"** toggle.

---

## Features (requirement → implementation)

| Requirement | Implementation |
| --- | --- |
| Image in → lithophane 3MF out | `lithophane/pipeline.py` and the web build's `pack3mf()`; output is a standard 3MF (OPC package) that opens directly in Bambu Studio, OrcaSlicer, PrusaSlicer, and Cura |
| Match MakerWorld's generator | parameter system aligned with it: thickness range, detail density, positive/negative, border, curve radius, center hole, … |
| **Three previews: solid / flat / backlight** | three buttons at the top right. Solid = software-rasterized 3D shading; Flat = thickness grayscale; Backlight = simulated light transmission by thickness |
| **Four modes: flat / curved / circular / cylindrical lampshade** | "Output mode" dropdown. Flat = classic plaque; Curved = cylindrical arc; Circular = disc (optional center hole); **Cylindrical lampshade = image wrapped around a tube** (smooth inside, image relief outside, light from within; the **taper** advanced parameter makes a cone) |
| Adjustable values | every parameter has a slider, a numeric input, and a visible range hint |
| **Image size auto-matched on import** (no over-cropping, no big white margins) | on load, width/height are set from the **source aspect ratio** (long edge fixed) and "Fit" is set to "Contain" — no crop and no margin. If you later change the size to a different ratio, the app warns "about X% will be cropped" / "about X% margin will remain" before generating |
| **Proportional scale slider at the very top**, linked to the size fields | the top slider sets the model's long edge in mm. Drag it and width/height change proportionally using the **original ratio**; edit width/height below and the slider follows. The current "long edge × model size × ratio" is shown next to it |
| **Selection crop (local zoom)**: use only part of the image | top-bar **"Selection (zoom)"**. Drag a box on the image (eight handles to fine-tune, drag the whole box, ratio presets Free/1:1/4:3/3:2/16:9), and "Whole image (auto-fill)" restores everything. The smaller the selection, the higher the magnification at the same model size. On apply, model size is matched to the **selection ratio** with the **long edge unchanged**, and the top slider still works |
| **Red Advanced button** revealing deeper options | top-bar red **"Advanced"** button; it reveals 21 advanced parameters (curvature, center hole, coordinate precision, compression, gamma, sharpening, …) |
| **Restore all settings** and **one-click best settings** at the top | two top-bar buttons. Restore returns everything to defaults (with an image loaded, size goes back to the aspect-matched state); one-click best analyses the image (aspect, brightness, contrast, detail) and sets parameters, showing the reasons |
| Tested until it holds up | `python lithophane_studio.py --selftest` (186 cases) + `node web/tests/test_core.js` (49) + `node web/tests/test_ui_dom.js` (34) + Python cross-validation of 3MF files generated by the web build (including a cropped one) |
| A dedicated place for error codes | `debug/`: `error_log.md` (human ledger: symptom → root cause → fix → verification), `errors.jsonl` (runtime exceptions written automatically), `errlog.py` (tooling) |

---

## Parameters

29 parameters in all: 8 basic ones below, 21 advanced ones behind the red button, plus the top proportional-size slider. Every parameter has a slider, a numeric input, and a visible range hint.

### Basic parameters

| Parameter | Default | Description |
| --- | --- | --- |
| Overall size (top slider) | long edge 100 mm | proportional scale using the **source ratio**, linked to width/height below. 10–400 mm (web app 10–256 mm) |
| Output mode | flat | flat / curved / circular / cylindrical lampshade |
| Width / disc diameter | 100 mm | set automatically from the image ratio on load; in circular mode this is the disc diameter |
| Height | 100 mm | set automatically from the image ratio on load; ignored in circular mode (diameter is used) |
| Detail density | 10 px/mm | higher = finer, larger 3MF. 0.1 mm cells, already finer than a 0.4 mm nozzle |
| Minimum thickness | 0.8 mm | white/highlight areas. For FDM use ≥ 0.6 mm; resin can go down to 0.3 mm |
| Maximum thickness | 3.0 mm | black/dark areas. Too thick looks noticeably dark; around 3 mm is usually the most translucent |
| Invert (negative) | off | bright areas become thick, dark areas become thin |
| Fit | contain | contain (letterbox) / cover (crop to fill) / stretch (fill). When the size already matches the image ratio, "contain" means no crop and no margin |

### Advanced parameters (revealed by the red button)

| Parameter | Default | Range | Notes |
| --- | --- | --- | --- |
| Flat border width | 0.0 mm | 0–20 mm | fixed-thickness border around the edge; prevents thin, warping edges |
| Brightness | 0.0 | −100–100 | |
| Contrast | 0.0 | −100–100 | |
| Gamma | 1.0 | 0.2–3.0 | > 1 brightens midtones, < 1 darkens them |
| Blur | 0.0 | 0–6 sample px | |
| Sharpen | 0.0 | 0–2 | |
| Rotate 180° | off | on/off | |
| Curve radius | 80 mm | 15–500 mm | smaller = tighter curve |
| Curve angle | 0° | 0–170° | 0 = derive from width ÷ radius; > 0 = derive radius from the angle (width is then constrained by the angle) |
| Curve direction | out | out (convex) / in (concave) | |
| Lampshade taper | 1.0 | 0.4–1.6 | top diameter ÷ bottom diameter; 1 = straight tube, > 1 = flared |
| Center hole diameter (circular) | 0.0 mm | 0–120 mm | 0 = no hole; lets a lamp socket or cord through |
| Coordinate precision | 4 | 2–6 decimals | |
| Max triangles | 6,000,000 | 10,000–12,000,000 | exceeding the cap lowers sampling density (coarser cells). MakerWorld's lithophane is about 2.86 million faces |
| Standing | off | on/off | model stands upright on the print bed, like MakerWorld's export — no rotation in the slicer |
| Compress 3MF package | on | on/off | |
| Compression level | 6 | 0–9 | |
| Model title | — | text | stored in the 3MF metadata |
| Author | — | text | stored in the 3MF metadata |
| Backlight intensity | 1.0 | 0.2–2.0 | affects the backlight preview only |
| Preview quality | medium | low / medium / high | |

**How to use the cylindrical lampshade**

* Set "Output mode" to **cylinder**. "Width / disc diameter" is the **inner diameter** (the fit over the lamp), and "Height" is the shade height.
* "Fit" should usually be **stretch**: the whole image wraps exactly once. "Cover" keeps only a middle strip.
* Advanced **taper**: 1 = straight tube, 1.2–1.4 = flared shade (wider at the top).
* The left and right edges meet at a seam (unavoidable when wrapping); the seam is cross-faded. For a perfectly seamless result, use a pattern that tiles horizontally, or turn the seam to the back.
* Printing: no extra setup (the model is already upright). A brim is recommended for stability.

**Printing tips (beginner-friendly)**

* Up to 100 mm, 0.8–3.0 mm thickness works; above 150 mm keep the minimum at ≥ 1.0 mm or thin areas may break.
* Print vertically (relief plane perpendicular to the bed) for the best result — layer lines become the pixels.
* White/clear PLA is the most translucent; black PLA blocks almost all light.
* For a lampshade, use the cylinder mode above. For a single curved panel, use curved mode with radius = half the target shade diameter (e.g. a 100 mm shade → 50 mm radius).
  Note: in curved mode, "width" means **arc length** (the printed image width on the curved surface, so the picture is not stretched); the model's X bounding box is therefore somewhat smaller — that is expected.
* Disc + center hole = mounts directly on a lamp socket.

---

## Repository layout

```
lithophane-studio/
├─ lithophane_studio.py        entry point: GUI / CLI / selftest
├─ lithophane/                 core engine
│  ├─ image_ops.py             image loading, fit, brightness/gamma/blur/sharpen
│  ├─ params.py                parameter specs, defaults, one-click best fit
│  ├─ geometry.py              mesh generation for the four modes (watertight, manifold)
│  ├─ threemf.py               3MF writer + strict validator
│  ├─ preview.py               solid / flat / backlight rendering
│  ├─ pipeline.py              end-to-end pipeline
│  └─ app.py                   Tkinter GUI
├─ web/
│  ├─ lithophane_studio.html        Chinese single-file build (offline)
│  ├─ lithophane_studio_en.html     English single-file build (generated)
│  └─ tests/                        Node core tests / UI tests / cross-language check
├─ tools/                     dev scripts: smoke test, 3MF inspectors, demo generation, i18n scan/build, UI capture
├─ tests/                     Python automated tests (unittest)
├─ examples/                  demo photo, demo 3MF files, preview renders
├─ debug/                     "error code storage": error ledger, runtime error log, artifacts
├─ requirements.txt           numpy + Pillow
├─ 启动_图形界面.bat / Start_App_EN.bat   one-click GUI launchers
├─ 运行_全部测试.bat           run the full test suite
├─ LICENSE                    MIT
├─ README.md                  this file (English)
└─ README.zh-CN.md            Chinese version
```

---

## Tests (all reproducible)

```bat
:: Full Python suite (186 cases: image ops / mesh geometry / 3MF read-write and validation / params / pipeline / GUI / CLI)
python lithophane_studio.py --selftest

:: Smoke test: run all four modes and export previews to debug/artifacts/
python tools\smoke.py --fast

:: Web core logic (Node, executes the code embedded in the HTML)
node web\tests\test_core.js
:: Web UI (Node + minimal DOM stub; simulates load → preview → best fit → restore → advanced → generate & download)
node web\tests\test_ui_dom.js
:: Validate 3MF files generated by the web build using the Python implementation (cross-language check)
python web\tests\cross_check.py
```

What the tests cover:

* **Meshes**: all four modes must be watertight, manifold, outward-facing, free of degenerate faces, with positive signed volume and not sinking into the print bed. Flat/solid discs are checked with Euler characteristic V−E+F=2; a disc with a through-hole with V−E+F=0.
* **Negative tests**: deliberately flipped normals / deleted faces / degenerate triangles / tampered indices must make the self-check fail — otherwise the check is meaningless.
* **3MF**: complete ZIP parts, `[Content_Types].xml` must be the first part, namespaces and units, indices in range, mesh geometry, compressed and uncompressed paths, special-character escaping, and corrupted files must be detected.
* **Boundary cases**: 1×1, a 600×3 strip, all black, all white, alpha channel, a 4000×4000 image, extreme thicknesses of 0.2 mm and 8 mm, curve angle above 170°, oversized center hole, and 200 randomized fuzz cases.
* **UI**: the red Advanced button really toggles visibility (and row counts prevent duplicate widgets), restore really returns to defaults, best fit really changes parameters, the three previews differ from each other, and the exported file passes the self-check.

Latest result: **Python 186/186 passing; web core 49/49; web UI 34/34; cross-language 3MF validation 5/5 passing.**

---

## FAQ

**Q: After importing, the image got cropped / has wide white margins.**
Normally it doesn't. On load, the app **sets the model size from the image ratio** (e.g. a 3:2 photo → 100×66.7 mm) and switches "Fit" to "Contain", so there is neither cropping nor margin. If you later change width or height manually, the ratio no longer matches — the status bar will warn "about X% will be cropped" or "about X% margin will remain". Set the size back to the original ratio, or reload the image. To scale everything up, drag the **top** "Overall size (proportional)" slider; it always preserves the original ratio.

**Q: I only want a small part of the image (e.g. a face), enlarged.**
Click **"Selection (zoom)"** in the top bar, drag a box on the image (eight handles to fine-tune, drag the box as a whole, ratio presets 1:1 / 4:3 / 3:2 / 16:9), then click "OK (use this region)". Only that region is used for the relief, and the model size is matched to its ratio — **the overall long edge (top slider) is unchanged**, so you can still scale proportionally. The smaller the selection, the higher the magnification (the info panel shows "zoom N× wide / M× high"). "Whole image (auto-fill)" or "Restore all settings" returns to the full image.

**Q: The generated 3MF is too large.**
Lower "Detail density" or "Max triangles"; ZIP compression is on by default. At 100×100 mm and 2.5 px/mm, about 300k faces and ~5 MB compressed is normal; at the default 10 px/mm it is 4 million faces / 36.8 MB (the finest print).

**Q: The slicer says "model is not watertight".**
Every mesh this project produces is watertight and manifold, and is self-checked on export. If a manual code change breaks the check, the status bar reports it and the failure is written to `debug/errors.jsonl`. Validate any file separately with `python lithophane_studio.py --check file.3mf`.

**Q: The print is too dark / too blurry.**
Too dark → reduce "Maximum thickness" (every 0.5 mm makes a visible difference). Too blurry → raise "Detail density", lower "Minimum thickness"; with a 0.4 mm nozzle do not go below 0.6 mm.

**Q: The GUI reports an error.**
All exceptions (including Tkinter callback errors) are written to `debug/errors.jsonl`. View recent records with `python debug\errlog.py`. `debug/error_log.md` documents every defect found and fixed during development, which makes troubleshooting easier.

**Q: Does it need an internet connection?**
No. Both builds run completely offline (the web build has no CDN dependencies), and photos never leave your machine.

---

## Previews

Three previews of the same photo (`examples/demo_photo.png`, generated by the app):

| Solid preview | Flat preview (thickness grayscale) | Backlight preview (simulated transmission) |
| --- | --- | --- |
| ![solid](examples/final_previews/preview_solid.png) | ![flat](examples/final_previews/preview_flat.png) | ![backlight](examples/final_previews/preview_backlight.png) |

Curved mode and cylindrical lampshade mode (previews generated by `tools/smoke.py --fast`):

![curved](examples/preview_curved_solid.png)
![circular](examples/preview_circular_solid.png)

---

## License

[MIT License](LICENSE) © 2026 shito666

Free to use, modify, sell, and redistribute, as long as the copyright notice is kept.
The demo images and previews in `examples/` are for demonstration only and are not covered by the MIT license.
