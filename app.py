"""
AutoShorts AI — Streamlit Web UI
Run locally:   streamlit run app.py
Deploy:        Streamlit Community Cloud (needs packages.txt for ffmpeg + Korean fonts)
"""
import os
import asyncio

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

# --- Streamlit Cloud secrets → environment variables ---
# On Streamlit Cloud, keys live in st.secrets; locally they come from .env.
try:
    for key in ("HF_TOKEN", "HF_MODEL", "PEXELS_API_KEY"):
        if key in st.secrets:
            os.environ[key] = st.secrets[key]
except FileNotFoundError:
    pass  # no secrets.toml locally — .env is enough

st.set_page_config(page_title="AutoShorts AI", page_icon="🎬", layout="centered")

st.title("🎬 AutoShorts AI")
st.caption("주제 하나로 Faceless 유튜브 쇼츠를 자동 생성합니다 — Hugging Face LLM + edge-tts + Pexels + FFmpeg")

VOICES = {
    "한국어": ["ko-KR-SunHiNeural", "ko-KR-InJoonNeural", "ko-KR-HyunsuMultilingualNeural"],
    "English": ["en-US-AvaNeural", "en-US-AndrewNeural", "en-US-EmmaNeural", "en-GB-SoniaNeural"],
}

# LLM choices (Hugging Face Inference Providers). A "org/model:provider" suffix
# routes to a specific provider; a bare id uses HF auto-routing.
MODEL_CHOICES = [
    "google/gemma-4-31B-it:deepinfra",
    "google/gemma-4-31B-it:together",
    "google/gemma-4-26B-A4B-it:deepinfra",
    "google/gemma-4-26B-A4B-it:novita",
    "Qwen/Qwen2.5-72B-Instruct",
    "Qwen/Qwen3.5-9B:together",
    "Qwen/Qwen2.5-7B-Instruct:together",
    "meta-llama/Llama-3.3-70B-Instruct",
]
AVATAR_DIR = os.path.join("assets", "avatar")
DEFAULT_AVATAR = os.path.join(AVATAR_DIR, "avatars.mp4")
FINAL_VIDEO = os.path.join("assets", "final", "final_short.mp4")

# ---------------- Sidebar: settings ----------------
with st.sidebar:
    st.header("⚙️ 설정")

    hf_token = st.text_input(
        "Hugging Face Token",
        value=os.getenv("HF_TOKEN", ""),
        type="password",
        help="https://huggingface.co/settings/tokens 에서 발급 (Read 권한이면 충분)",
    )
    pexels_key = st.text_input(
        "Pexels API Key",
        value=os.getenv("PEXELS_API_KEY", ""),
        type="password",
        help="https://www.pexels.com/api/ 에서 무료 발급",
    )

    hf_model = st.selectbox(
        "LLM 모델 (Hugging Face)",
        MODEL_CHOICES,
        index=0,
        help="'모델:프로바이더' 형식은 해당 프로바이더(deepinfra/novita/together 등)로 라우팅됩니다. "
             "선택한 프로바이더가 본인 HF 계정에서 활성화되어 있어야 합니다.",
    )

    st.divider()
    st.subheader("🗣️ 나레이션")

    narration_lang = st.radio("언어", ["한국어", "English"], horizontal=True)
    lang_code = "ko" if narration_lang == "한국어" else "en"

    voice = st.selectbox("보이스 (edge-tts)", VOICES[narration_lang])

    burn_subtitles = st.checkbox("💬 자막 넣기 (영상에 나레이션 자막 표시)", value=True)

    st.divider()
    st.subheader("🤖 아바타")

    avatar_file = st.file_uploader(
        "아바타 이미지/영상 업로드 (선택)",
        type=["png", "jpg", "jpeg", "webp", "mp4", "mov", "webm"],
        help="이미지를 올리면 자동으로 줌 효과가 있는 아바타 클립으로 변환됩니다. "
             "비워두면 기본 아바타(assets/avatar/avatars.mp4)를 사용합니다.",
    )

    talking_avatar_on = False
    talking_hd = False
    if avatar_file is not None:
        is_image = avatar_file.type.startswith("image")
        if is_image:
            st.image(avatar_file, caption="업로드된 아바타 이미지", use_container_width=True)
        else:
            st.video(avatar_file)
            st.caption(
                "🖐️ 손·몸이 움직이는 영상은 아바타 씬에서 그대로 루프 재생됩니다. "
                "9:16(세로) 영상을 권장합니다. (입 모양은 나레이션과 정확히 맞지 않습니다.)"
            )

        # Lip-sync is only possible from a still image (SadTalker animates a face).
        from modules import talking_avatar as _ta
        if is_image and _ta.is_available():
            talking_avatar_on = st.checkbox(
                "🗣️ 말하는 아바타 (립싱크)",
                value=False,
                help="아바타 이미지가 나레이션에 맞춰 입을 움직입니다 (SadTalker, 로컬 GPU). "
                     "아바타 씬 1개당 약 1~3분 추가 소요됩니다.",
            )
            if talking_avatar_on:
                talking_hd = st.checkbox(
                    "고화질 얼굴 보정 (GFPGAN, 약 2배 느림)", value=False
                )
                st.caption("⏳ 립싱크는 GPU에서 씬당 시간이 걸립니다. 전체 렌더링이 길어집니다.")
        elif is_image and not _ta.is_available():
            st.caption("ℹ️ 말하는 아바타(SadTalker)가 설치되어 있지 않습니다.")

# ---------------- Main: topic input ----------------
topic_mode = st.radio("주제 선택 방식", ["직접 입력", "AI 자동 선정"], horizontal=True)
topic = ""
if topic_mode == "직접 입력":
    topic = st.text_input("영상 주제", placeholder="예: 피라미드의 미스터리 / The Mystery of the Pyramids")

generate = st.button("🚀 쇼츠 생성", type="primary", use_container_width=True)


def prepare_avatar(uploaded, talking: bool):
    """
    Saves the uploaded avatar and returns (avatar_video, talking_image).

    - talking_image is the still-image path when lip-sync is on (SadTalker needs
      the image, not a video); otherwise None.
    - avatar_video is the looping Ken Burns clip for the static-avatar path, or
      None when talking mode will drive the avatar scenes instead.
    """
    if uploaded is None:
        return None, None

    from modules.composer import image_to_avatar_video

    os.makedirs(AVATAR_DIR, exist_ok=True)
    ext = uploaded.name.rsplit(".", 1)[-1].lower()
    out_path = os.path.join(AVATAR_DIR, "custom_avatar.mp4")

    if ext in ("mp4", "mov", "webm"):
        with open(out_path, "wb") as f:
            f.write(uploaded.getbuffer())
        return out_path, None  # video upload can't be lip-synced

    # image upload
    src_path = os.path.join(AVATAR_DIR, f"custom_avatar_src.{ext}")
    with open(src_path, "wb") as f:
        f.write(uploaded.getbuffer())

    if talking:
        # SadTalker will animate the still image per scene; no Ken Burns clip needed
        return None, src_path
    return image_to_avatar_video(src_path, out_path), None


def run_pipeline(topic_text: str):
    """Runs the full generation pipeline with step-by-step status UI."""
    # Env vars must be set BEFORE importing/instantiating the modules
    os.environ["HF_TOKEN"] = hf_token
    os.environ["PEXELS_API_KEY"] = pexels_key
    os.environ["HF_MODEL"] = hf_model

    from modules.brain import ContentBrain
    from modules.asset_manager import AssetManager
    from modules.audio import AudioEngine
    from modules.composer import Composer
    from main import clean_cache

    # 0. Avatar
    avatar_path = None
    talking_image = None
    if avatar_file is not None:
        with st.status("🤖 아바타 준비 중...", expanded=False) as status:
            avatar_path, talking_image = prepare_avatar(avatar_file, talking_avatar_on)
            mode = "🗣️ 립싱크 모드" if talking_image else "🤖 정적 아바타"
            status.update(label=f"✅ 아바타 준비 완료 ({mode})", state="complete")

    # 1. Script
    with st.status("🧠 1/4 — 대본 생성 중...", expanded=False) as status:
        brain = ContentBrain(model=hf_model)
        final_topic = topic_text or brain.get_trending_topic(language=lang_code)
        st.write(f"**주제:** {final_topic}")
        script = brain.generate_script(final_topic, language=lang_code)
        if not script:
            status.update(label="❌ 대본 생성 실패", state="error")
            st.stop()
        status.update(label=f"✅ 1/4 — 대본 완성 ({len(script)}개 씬, {narration_lang})", state="complete")

    with st.expander("📜 생성된 대본 보기"):
        for scene in script:
            st.markdown(f"**Scene {scene['id']}:** {scene['text']}")
            st.caption(f"🎥 {scene.get('visual_1', '')} / {scene.get('visual_2', '')}")

    # 2. Voiceover
    with st.status("🎙️ 2/4 — 음성 생성 중...", expanded=False) as status:
        audio_engine = AudioEngine(voice=voice)
        script = asyncio.run(audio_engine.process_script(script))
        done = [s for s in script if s.get("audio_path")]
        if not done:
            status.update(label="❌ 음성 생성 실패", state="error")
            st.stop()
        status.update(label=f"✅ 2/4 — 음성 완성 ({len(done)}개 클립, {voice})", state="complete")

    # 3. Stock footage
    with st.status("🎥 3/4 — 스톡 영상 다운로드 중...", expanded=False) as status:
        asset_manager = AssetManager()
        assets_map = asset_manager.get_videos(script)
        ok = [p for p in assets_map if p]
        if not ok:
            status.update(label="❌ 스톡 영상을 찾지 못했습니다", state="error")
            st.stop()
        status.update(label=f"✅ 3/4 — 영상 다운로드 완료 ({len(ok)}개 씬)", state="complete")

    # 4. Render
    sub_label = "자막 포함" if burn_subtitles else "자막 없음"
    with st.status(f"✂️ 4/4 — FFmpeg 렌더링 중 ({sub_label})... (수 분 소요)", expanded=False) as status:
        composer = Composer(
            avatar_path=avatar_path,
            subtitles=burn_subtitles,
            talking_avatar_image=talking_image,
            talking_hd=talking_hd,
        )
        scene_paths = composer.render_all_scenes(script, assets_map)
        if not scene_paths:
            status.update(label="❌ 렌더링 실패", state="error")
            st.stop()
        result = composer.concatenate_with_transitions(scene_paths)
        if not result:
            status.update(label="❌ 최종 합성 실패", state="error")
            st.stop()
        clean_cache()
        status.update(label="✅ 4/4 — 렌더링 완료!", state="complete")

    return result


if generate:
    if not hf_token or not pexels_key:
        st.error("사이드바에 Hugging Face Token과 Pexels API Key를 입력하세요.")
    elif topic_mode == "직접 입력" and not topic.strip():
        st.error("영상 주제를 입력하세요.")
    else:
        result_path = run_pipeline(topic.strip())
        st.success("🏆 쇼츠 생성 완료!")
        st.video(result_path)
        with open(result_path, "rb") as f:
            st.download_button(
                "⬇️ 영상 다운로드 (MP4)",
                data=f,
                file_name="final_short.mp4",
                mime="video/mp4",
                use_container_width=True,
            )
elif os.path.exists(FINAL_VIDEO):
    st.info("이전에 생성된 영상이 있습니다.")
    st.video(FINAL_VIDEO)
