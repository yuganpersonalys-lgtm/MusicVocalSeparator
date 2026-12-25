# VocalSplit Studio — Music & Vocal Separator

A local Streamlit app that uses Demucs to separate a song into vocal and instrumental stems.

## Features
- Upload MP3, WAV, FLAC, OGG, M4A and AIFF files
- 2-stem separation: vocals + instrumental (`no_vocals`)
- 4-stem separation: vocals, drums, bass and other
- Listen to each output in the browser
- Download individual WAV stems or all stems as a ZIP
- Local processing; files stay on this machine
- Input size limit and processing timeout
- Error messages with Demucs logs

## Requirements
- Ubuntu/Linux
- Python 3.10–3.12 (your current Python 3.12 setup is suitable)
- FFmpeg
- Internet connection for the first model download
- Enough free disk space for input and output WAV files

## Install
```bash
chmod +x setup_ubuntu.sh run_app.sh
./setup_ubuntu.sh
```

## Run
```bash
./run_app.sh
```
Then open the local Streamlit URL shown in the terminal (usually http://localhost:8501).

## Important for a 4 GB RAM laptop
- Begin with a short audio file (30–60 seconds) to test.
- Close other memory-heavy applications.
- Keep Quality / speed at 0.
- CPU processing may be slow. Do not repeatedly start multiple separation jobs.
- The first run downloads the Demucs model and can take longer.
- If the system becomes unresponsive, stop the app with Ctrl+C and try a shorter file.

## Output
Files are saved under `outputs/<job>/<model>/<track>/` and uploads under `uploads/`.
The app creates WAV stems and a ZIP download.

## Troubleshooting
- `demucs: command not found`: activate `venv` and run `python -m pip install -r requirements.txt`.
- FFmpeg / decoding errors: install it with `sudo apt install ffmpeg`.
- Out of memory: use shorter audio, close other applications, and keep shifts at 0.
- Slow processing: CPU separation can take significantly longer than the duration of the song.

## Current scope / future enhancements
This version provides local upload, Demucs separation, preview, and downloads. Optional future work includes waveform visualization, a job history screen, cancellation, batch processing, and GPU acceleration detection.
