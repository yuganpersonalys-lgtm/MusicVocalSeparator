import io
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
UPLOAD_DIR = ROOT / "uploads"
OUTPUT_DIR = ROOT / "outputs"

SUPPORTED = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aiff", ".aif"}
MAX_UPLOAD_MB = 200

st.set_page_config(
    page_title="splitperf",
    page_icon="🎧",
    layout="wide",
)


def safe_name(name: str) -> str:
    stem = Path(name).stem
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")
    return (stem or "audio")[:80]


def find_demucs():
    exe = shutil.which("demucs")
    if exe:
        return exe

    candidate = Path(sys.executable).parent / "demucs"
    return str(candidate) if candidate.exists() else None


def get_stems(output_folder: Path):
    if not output_folder.exists():
        return []

    return sorted(
        path
        for path in output_folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".wav"
    )


def make_zip(files, zip_path: Path):
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in files:
            archive.write(file_path, arcname=file_path.name)


def load_stems(stem_paths):
    """Load stems and align their sample rate, frame count, and channel count."""
    audio_data = []
    sample_rate = None

    for path in stem_paths:
        audio, current_rate = sf.read(
            path,
            dtype="float32",
            always_2d=True,
        )

        if sample_rate is None:
            sample_rate = current_rate
        elif current_rate != sample_rate:
            raise ValueError("The separated stems have different sample rates.")

        audio_data.append(audio)

    if not audio_data:
        raise ValueError("No separated audio tracks were found.")

    min_frames = min(audio.shape[0] for audio in audio_data)
    min_channels = min(audio.shape[1] for audio in audio_data)

    audio_data = [
        audio[:min_frames, :min_channels]
        for audio in audio_data
    ]

    return audio_data, sample_rate


def wav_bytes(audio, sample_rate):
    """Convert a float audio array to downloadable WAV bytes."""
    buffer = io.BytesIO()
    safe_audio = np.clip(audio, -1.0, 1.0)
    sf.write(buffer, safe_audio, sample_rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def build_custom_mix(stem_paths, volumes, separation_strength):
    """
    Mix the separated stems using their individual volume settings.

    At 0% separation strength, play the reconstructed original mix.
    At 100%, play the custom stem mix.
    """
    audio_data, sample_rate = load_stems(stem_paths)

    original_mix = np.zeros_like(audio_data[0], dtype=np.float32)
    custom_mix = np.zeros_like(audio_data[0], dtype=np.float32)

    for path, stem_audio in zip(stem_paths, audio_data):
        original_mix += stem_audio

        volume = volumes.get(path.stem, 100) / 100.0
        custom_mix += stem_audio * volume

    strength = separation_strength / 100.0
    final_mix = (
        original_mix * (1.0 - strength)
        + custom_mix * strength
    )

    # Apply peak protection only when the combined mix would clip.
    peak = float(np.max(np.abs(final_mix))) if final_mix.size else 0.0
    if peak > 1.0:
        final_mix = final_mix / peak

    return final_mix, sample_rate


def create_adjusted_stems(stem_paths, volumes, output_folder):
    """Create separately downloadable stems with the selected volume levels."""
    audio_data, sample_rate = load_stems(stem_paths)
    output_folder.mkdir(parents=True, exist_ok=True)

    adjusted_files = []

    for path, audio in zip(stem_paths, audio_data):
        volume = volumes.get(path.stem, 100) / 100.0
        adjusted = audio * volume

        peak = float(np.max(np.abs(adjusted))) if adjusted.size else 0.0
        if peak > 1.0:
            adjusted = adjusted / peak

        output_path = output_folder / f"{path.stem}_adjusted.wav"
        sf.write(
            output_path,
            np.clip(adjusted, -1.0, 1.0),
            sample_rate,
            subtype="PCM_16",
        )
        adjusted_files.append(output_path)

    return adjusted_files


if "results" not in st.session_state:
    st.session_state.results = None

st.markdown(
    """
    <style>
    .stApp {
        background: linear-gradient(145deg, #101426 0%, #111827 55%, #0b1020 100%);
    }
    .block-container {
        max-width: 1100px;
        padding-top: 2rem;
        padding-bottom: 3rem;
    }
    .hero {
        padding: 1.5rem 1.7rem;
        border: 1px solid #303b5c;
        border-radius: 18px;
        background: linear-gradient(120deg, #202c50, #172033);
        margin-bottom: 1.5rem;
    }
    .hero h1 {
        margin: 0;
        font-size: 2.25rem;
    }
    .muted {
        color: #b5bfd7;
    }
    div.stButton > button,
    div.stDownloadButton > button {
        border-radius: 10px;
        font-weight: 600;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="hero">
        <div class="muted">YOUR PERSONAL AUDIO WORKSPACE</div>
        <h1>🎧 VocalSplit Studio</h1>
        <p class="muted">
            Separate vocals and instruments, build your own mix,
            preview it, and download your audio.
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("⚙️ Separation settings")

    mode = st.radio(
        "Separation mode",
        [
            "2 stems — Vocals + Instrumental",
            "4 stems — Vocals, Drums, Bass, Other",
        ],
    )

    model = st.selectbox(
        "Demucs model",
        ["htdemucs"],
        help="The standard Demucs model.",
    )

    shifts = st.select_slider(
        "Quality / speed",
        options=[0, 1, 2],
        value=0,
        help="Higher values can take longer. Use 0 for the quickest setting.",
    )

    st.divider()
    st.caption("Audio processing runs wherever this app is hosted.")

st.subheader("1. Upload your song")

uploaded = st.file_uploader(
    "Choose an audio file",
    type=["mp3", "wav", "flac", "ogg", "m4a", "aiff", "aif"],
)

if uploaded:
    extension = Path(uploaded.name).suffix.lower()

    if extension not in SUPPORTED:
        st.error("Unsupported audio format.")
        uploaded = None
    elif uploaded.size > MAX_UPLOAD_MB * 1024 * 1024:
        st.error(f"File is larger than the {MAX_UPLOAD_MB} MB upload limit.")
        uploaded = None
    else:
        st.audio(uploaded)
        st.caption(
            f"{uploaded.name} · {uploaded.size / (1024 * 1024):.1f} MB"
        )

st.subheader("2. Separate audio")
st.caption("Processing time depends on the song length and the computer running the app.")

run = st.button(
    "✨ Start separation",
    type="primary",
    disabled=uploaded is None,
    use_container_width=True,
)

if run and uploaded:
    demucs = find_demucs()

    if not demucs:
        st.error("Demucs was not found in this Python environment.")
        st.code(
            "source venv/bin/activate\n"
            "python -m pip install -r requirements.txt"
        )
    else:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        base = safe_name(uploaded.name)
        job_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        input_path = (
            UPLOAD_DIR
            / f"{job_id}_{base}{Path(uploaded.name).suffix.lower()}"
        )
        job_output = OUTPUT_DIR / f"{job_id}_{base}"

        input_path.write_bytes(uploaded.getbuffer())
        job_output.mkdir(parents=True, exist_ok=True)

        command = [
            demucs,
            "-n",
            model,
            "-o",
            str(job_output),
        ]

        if mode.startswith("2 stems"):
            command += ["--two-stems", "vocals"]

        command += ["--shifts", str(shifts), str(input_path)]

        with st.status(
            "Demucs is separating your song… Keep this page open.",
            expanded=True,
        ) as status:
            st.write("Loading the AI model and preparing the audio.")
            st.write("Processing time varies with audio length and available resources.")

            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=60 * 60 * 4,
                )

                if result.returncode != 0:
                    status.update(label="Separation failed", state="error")
                    st.error("Demucs could not finish this file.")

                    with st.expander("Technical details"):
                        st.code(
                            (result.stderr or result.stdout or "No error output")[-12000:]
                        )

                else:
                    model_folder = job_output / model
                    track_dir = model_folder / safe_name(input_path.name)

                    if not track_dir.exists():
                        candidates = (
                            [path for path in model_folder.glob("*") if path.is_dir()]
                            if model_folder.exists()
                            else []
                        )
                        track_dir = candidates[0] if candidates else track_dir

                    stems = get_stems(track_dir)

                    if not stems:
                        status.update(label="No stem files found", state="error")
                        st.error("Demucs finished, but no output WAV files were found.")

                        with st.expander("Demucs output"):
                            st.code((result.stdout or "")[-12000:])
                    else:
                        status.update(label="Separation complete", state="complete")

                        st.session_state.results = {
                            "folder": str(track_dir),
                            "stems": [str(path) for path in stems],
                            "source": uploaded.name,
                        }

                        st.success("Your song has been separated successfully.")

            except subprocess.TimeoutExpired:
                status.update(label="Processing timed out", state="error")
                st.error("The processing time limit was reached. Try a shorter audio file.")

            except Exception as exc:
                status.update(label="Unexpected error", state="error")
                st.exception(exc)

st.divider()
st.subheader("3. Audio mixer")

if st.session_state.results:
    result = st.session_state.results
    stem_paths = [
        Path(path)
        for path in result["stems"]
        if Path(path).exists()
    ]

    st.caption(f"Song: {result['source']}")

    if stem_paths:
        st.markdown("### 🎚️ Adjust your tracks")
        st.caption(
            "Change each track's volume, or mute it. "
            "The custom mix below updates when you change a control."
        )

        volumes = {}
        muted_stems = []

        for path in stem_paths:
            stem_name = path.stem.replace("_", " ").title()

            with st.container(border=True):
                left, right = st.columns([4, 1])

                with left:
                    st.markdown(f"**{stem_name}**")

                with right:
                    is_muted = st.checkbox(
                        "Mute",
                        value=False,
                        key=f"mute_{path.stem}",
                    )

                volume = st.slider(
                    f"{stem_name} volume",
                    min_value=0,
                    max_value=200,
                    value=100,
                    step=5,
                    key=f"volume_{path.stem}",
                    disabled=is_muted,
                )

                volumes[path.stem] = 0 if is_muted else volume

        st.markdown("### Separation strength")

        separation_strength = st.slider(
            "Original mix ↔ Custom stem mix",
            min_value=0,
            max_value=100,
            value=100,
            step=5,
            help=(
                "0% plays the reconstructed original mix. "
                "100% plays the mix made from your volume and mute settings."
            ),
        )

        try:
            final_mix, sample_rate = build_custom_mix(
                stem_paths,
                volumes,
                separation_strength,
            )

            final_mix_data = wav_bytes(final_mix, sample_rate)

            st.markdown("### 🎧 Your custom mix")
            st.audio(final_mix_data, format="audio/wav")

            mix_name = f"{safe_name(Path(result['source']).stem)}_custom_mix.wav"

            st.download_button(
                "⬇️ Download custom mix (WAV)",
                data=final_mix_data,
                file_name=mix_name,
                mime="audio/wav",
                type="primary",
                use_container_width=True,
            )

            adjusted_folder = Path(result["folder"]).parent / "adjusted"

            adjusted_files = create_adjusted_stems(
                stem_paths,
                volumes,
                adjusted_folder,
            )

            with st.expander("Download individual adjusted tracks"):
                columns = st.columns(2)

                for index, adjusted_path in enumerate(adjusted_files):
                    with columns[index % 2]:
                        st.markdown(
                            f"**{adjusted_path.stem.replace('_adjusted', '').replace('_', ' ').title()}**"
                        )

                        st.download_button(
                            f"Download {adjusted_path.name}",
                            data=adjusted_path.read_bytes(),
                            file_name=adjusted_path.name,
                            mime="audio/wav",
                            key=f"adjusted_download_{adjusted_path.name}",
                        )

            zip_path = adjusted_folder / "adjusted_stems.zip"
            make_zip(adjusted_files, zip_path)

            st.download_button(
                "📦 Download all adjusted tracks (ZIP)",
                data=zip_path.read_bytes(),
                file_name="adjusted_stems.zip",
                mime="application/zip",
                use_container_width=True,
            )

            with st.expander("Original separated tracks"):
                original_columns = st.columns(2)

                for index, path in enumerate(stem_paths):
                    with original_columns[index % 2]:
                        st.markdown(f"**{path.stem.replace('_', ' ').title()}**")
                        st.audio(path.read_bytes(), format="audio/wav")

                        st.download_button(
                            f"Download original {path.name}",
                            data=path.read_bytes(),
                            file_name=path.name,
                            mime="audio/wav",
                            key=f"original_download_{path.name}",
                        )

        except Exception as exc:
            st.error("Could not build the custom audio mix.")
            st.exception(exc)

    else:
        st.warning("The previous output files are no longer available. Run separation again.")

else:
    st.info("Upload a song and run separation to open the mixer.")

with st.expander("ℹ️ Supported formats and notes"):
    st.write(
        "Input formats: MP3, WAV, FLAC, OGG, M4A and AIFF. "
        "Some formats may require FFmpeg in the environment."
    )
    st.write(
        "2-stem mode creates vocals and instrumental tracks. "
        "4-stem mode creates vocals, drums, bass and other."
    )
    st.write(
        "The mixer combines the already-separated WAV stems. "
        "Changing a mixer control does not run Demucs again."
    )
    st.write(
        "The audio player supports play, pause and seeking. "
        "Changing a slider causes the app to rebuild the preview, so playback may restart."
    )