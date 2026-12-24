# StickYield AI Video Editor

A local AI video editor that turns a ZIP of scene images and one voiceover into a captioned MP4. It runs on your PC; it does not call a paid AI API or send media to a third-party service.

## What it does

- Transcribes MP3, WAV, or M4A voiceovers with faster-whisper, including word timestamps.
- Splits the transcript into timed scenes and matches scene text to image content with local CLIP embeddings. Image filenames do not control the match.
- Adds Ken Burns zoom/pan, dissolves, synchronized white-and-gold captions, a progress line, and synthesized transition sounds.
- Normalizes and mixes audio in FFmpeg without loading the complete voiceover into memory.
- Exports MP4/H.264/AAC/yuv420p at 30 FPS in portrait 1080 × 1920, landscape 1920 × 1080, or square 1080 × 1080.
- Shows actual job progress and supports canceling queued and active renders.
- Keeps one render active at a time to limit CPU and memory use on an 8 GB PC.

The first render downloads the faster-whisper and CLIP model files to the local Hugging Face cache. This can take a while and requires an internet connection once. All transcription, image matching, and rendering then run locally. The default Whisper model is multilingual `base`; override it with `STICKYIELD_WHISPER_MODEL` if needed. Override the CLIP model with `STICKYIELD_CLIP_MODEL`. Models use CPU inference; no dedicated GPU is needed.

## Windows 11 setup

1. Install Python 3.10 or later, Node.js 20 or later, and FFmpeg (including `ffprobe`). Make sure `python`, `node`, `npm`, `ffmpeg`, and `ffprobe` are available in PATH.
2. Double-click `RUN_WEBSITE.bat`. It creates a virtual environment and installs missing dependencies once, builds the frontend, waits for the API health check, and opens the website. The API console starts minimized; use Ctrl+C there to stop the server.
3. Open [http://127.0.0.1:8000](http://127.0.0.1:8000).
4. Upload one ZIP of scene images and one voiceover, then wait for the progress indicator to finish. Preview or download the MP4.

The website binds to `127.0.0.1` and is intended for local use. Uploaded ZIPs and voiceovers are retained in `uploads/`. Temporary render files are removed when each render completes or fails. Every completed MP4 is saved under `output/` and remains available after restarting the website.

## Manual setup

In PowerShell from this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
Set-Location frontend
npm install
npm run build
Set-Location ..
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

For frontend development, run `npm run dev` from `frontend`; Vite proxies `/api` requests to the local FastAPI server on port 8000.

## Run the renderer directly

```powershell
python make_finance_short.py --audio voiceover.mp3 --images scenes.zip --out final_short.mp4
```

ZIP archives may contain nested folders; supported images are PNG, JPEG, WebP, and BMP. Symbolic links and unsafe archive paths are rejected. Upload limits are 300 MB per ZIP, 150 MB per audio file, 100 images, and 40 megapixels per image.

## Pipeline verification

Run the focused checks from the project folder:

```powershell
python -m unittest discover -s tests -v
```

The tests cover generic scene timing, caption segmentation, safe archive handling, and API job behavior. A real render additionally requires the model downloads on first use and FFmpeg on PATH.
