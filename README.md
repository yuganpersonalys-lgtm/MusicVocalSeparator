
# VocalSplit Studio — Music & Vocal Separator

A Streamlit-based application that uses Demucs to separate vocals and instrumentals from audio files.

## Features

- Upload MP3, WAV, FLAC, OGG, M4A and AIFF files.
- 2-stem separation: vocals and instrumental (`no_vocals`).
- 4-stem separation: vocals, drums, bass and other.
- Listen to separated audio directly in the browser.
- Download individual WAV stems.
- Download all separated stems as a ZIP file.
- Audio processing using the Demucs model.
- Input size limit and processing timeout.
- Error messages with processing logs.

## Requirements

- Ubuntu/Linux
- Python 3.10–3.12
- FFmpeg
- Internet connection for the first model download
- Sufficient disk space for uploaded and processed audio files

## Installation

Run the following commands:

```bash
chmod +x setup_ubuntu.sh run_app.sh
./setup_ubuntu.sh
```

## Run the Application

```bash
./run_app.sh
```

Open the local Streamlit URL displayed in the terminal. Usually:

```text
http://localhost:8501
```

## Performance Notes

- Start by testing with a short audio file (30–60 seconds).
- Close unnecessary applications before processing.
- Keep the quality/speed setting at 0 on low-memory systems.
- CPU processing may take considerable time.
- The first run may take longer because the Demucs model needs to be downloaded.
- Avoid starting multiple separation jobs simultaneously.

## Output

Uploaded audio files are stored in the `uploads/` directory.

Separated audio files are stored in:

```text
outputs/<job>/<model>/<track>/
```

The application generates WAV audio stems and a ZIP file containing the separated outputs.

## Troubleshooting

- **Demucs command not found:** Activate the virtual environment and install the requirements.
- **FFmpeg or decoding errors:** Install FFmpeg using `sudo apt install ffmpeg`.
- **Out of memory:** Try shorter audio files and close other applications.
- **Slow processing:** CPU-based audio separation may take longer than the original audio duration.

## Future Enhancements

- Waveform visualization.
- Audio processing history.
- Processing cancellation.
- Batch audio separation.
- GPU acceleration support.
