import os
import glob
import random
import re
import shutil
import textwrap
import ffmpeg


def _find_subtitle_font():
    """
    Finds a font file that supports both Korean and Latin glyphs.
    Windows: Malgun Gothic. Linux (Streamlit Cloud): Nanum/DejaVu.
    """
    candidates = [
        r"C:\Windows\Fonts\malgunbd.ttf",   # Malgun Gothic Bold
        r"C:\Windows\Fonts\malgun.ttf",     # Malgun Gothic
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _ensure_ffmpeg_on_path():
    """
    ffmpeg-python launches the `ffmpeg`/`ffprobe` executables via PATH.
    Terminals opened before FFmpeg was installed (e.g. via winget) don't have
    the updated PATH, so locate the winget install and prepend it at runtime.
    """
    if shutil.which("ffmpeg"):
        return

    local_appdata = os.environ.get("LOCALAPPDATA", "")
    candidates = glob.glob(os.path.join(
        local_appdata, "Microsoft", "WinGet", "Packages",
        "Gyan.FFmpeg*", "ffmpeg-*", "bin"
    ))
    candidates.append(os.path.join(local_appdata, "Microsoft", "WinGet", "Links"))

    for bin_dir in candidates:
        if os.path.isfile(os.path.join(bin_dir, "ffmpeg.exe")):
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]
            print(f"[ffmpeg] auto-detected at: {bin_dir}")
            return

    raise RuntimeError(
        "FFmpeg not found on PATH. Install it with `winget install ffmpeg` "
        "and restart your terminal."
    )


def image_to_avatar_video(image_path, output_path, duration=10):
    """
    Turns a still image into a 9:16 looping avatar clip with a slow Ken Burns
    zoom, so an uploaded photo can be used wherever an avatar video is expected.
    """
    _ensure_ffmpeg_on_path()
    frames = duration * 30
    (
        ffmpeg.input(image_path, loop=1, t=duration, framerate=30)
        # oversample before zoompan to avoid jitter on the slow zoom
        .filter('scale', 2160, 3840, force_original_aspect_ratio='increase')
        .filter('crop', 2160, 3840)
        .filter('zoompan', z=f'min(zoom+0.0006,1.15)', d=frames,
                x='iw/2-(iw/zoom/2)', y='ih/2-(ih/zoom/2)', s='1080x1920', fps=30)
        .output(output_path, vcodec='libx264', pix_fmt='yuv420p', r=30, t=duration)
        .run(overwrite_output=True, quiet=True)
    )
    return output_path


class Composer:
    def __init__(self, avatar_path=None, subtitles=False,
                 talking_avatar_image=None, talking_hd=False):
        """
        avatar_path:          custom avatar video (user-uploaded). Defaults to
                              assets/avatar/avatars.mp4. The 150px logo-removal
                              crop only applies to the default avatar.
        subtitles:            burn the scene narration text into the video.
        talking_avatar_image: if set (a still image path), avatar scenes are
                              lip-synced to that scene's narration via SadTalker
                              instead of looping a static avatar video.
        talking_hd:           run the GFPGAN face enhancer on talking clips
                              (sharper face, ~2x slower).
        """
        _ensure_ffmpeg_on_path()
        self.temp_dir = os.path.join(os.getcwd(), "assets", "temp")
        self.final_dir = os.path.join(os.getcwd(), "assets", "final")
        self.is_custom_avatar = avatar_path is not None
        self.avatar_path = avatar_path or os.path.join(os.getcwd(), "assets", "avatar", "avatars.mp4")
        self.talking_avatar_image = talking_avatar_image
        self.talking_enhancer = "gfpgan" if talking_hd else None
        self.subtitles = subtitles
        self.font_path = _find_subtitle_font() if subtitles else None
        if subtitles and not self.font_path:
            print("⚠️ No subtitle font found — subtitles disabled.")
            self.subtitles = False

        os.makedirs(self.temp_dir, exist_ok=True)
        os.makedirs(self.final_dir, exist_ok=True)
        self.transitions = ['fade', 'diagbr', 'diagtl']

    def _add_subtitle(self, video_stream, text, scene_id):
        """
        Burns wrapped narration text onto the video via drawtext.
        Uses a textfile= so we never have to escape quotes/colons in the text itself.
        """
        # Korean glyphs are ~2x wider than Latin — wrap tighter
        is_korean = bool(re.search(r"[가-힣]", text))
        wrap_width = 16 if is_korean else 32
        wrapped = "\n".join(textwrap.wrap(text, width=wrap_width))

        textfile = os.path.join(self.temp_dir, f"sub_{scene_id}.txt")
        # newline="\n": Windows text mode would write \r\n, which drawtext
        # renders as an extra blank line (double spacing)
        with open(textfile, "w", encoding="utf-8", newline="\n") as f:
            f.write(wrapped)

        return video_stream.filter(
            'drawtext',
            fontfile=self.font_path,
            textfile=textfile,
            fontsize=58,
            fontcolor='white',
            borderw=6,
            bordercolor='black',
            line_spacing=14,
            x='(w-text_w)/2',
            y='h*0.72',
        )

    def get_duration(self, filepath):
        try:
            probe = ffmpeg.probe(filepath)
            return float(probe['format']['duration'])
        except:
            return 0.0

    def process_scene(self, scene, video_pair, is_avatar=False):
        """
        Combines Audio with Visuals.
        - If Avatar: Loop single video + CROP LOGO.
        - If Stock: Split duration 50/50 between Video A and Video B.
        """
        scene_id = scene['id']
        audio_path = scene['audio_path']
        total_duration = scene['duration']
        output_path = os.path.join(self.temp_dir, f"scene_{scene_id}.mp4")

        try:
            input_audio = ffmpeg.input(audio_path)

            if is_avatar:
                # --- AVATAR MODE (Single Loop + CROP) ---
                print(f"   ⚙️ Processing Scene {scene_id}: 🤖 Avatar Mode")

                video_stream = (
                    ffmpeg.input(video_pair[0], stream_loop=-1)
                    .trim(duration=total_duration + 0.5)
                    .setpts('PTS-STARTPTS')
                )

                # ✂️ LOGO REMOVAL CROP (150px from bottom) — only the bundled
                # default avatar has a watermark; user uploads are shown as-is.
                if not self.is_custom_avatar:
                    video_stream = video_stream.filter('crop', 'iw', 'ih-150', 0, 0)

                video_stream = (
                    video_stream
                    # 📏 RESIZE & CENTER
                    .filter('scale', 1080, 1920, force_original_aspect_ratio='increase')
                    .filter('crop', 1080, 1920)
                    .filter('fps', fps=30, round='up')
                )
            else:
                # --- DUAL VIDEO MODE (50/50 Split) ---
                print(f"   ⚙️ Processing Scene {scene_id}: 🎞️ A/B Split Mode")
                path_a, path_b = video_pair
                
                duration_a = total_duration / 2
                duration_b = (total_duration / 2) + 0.5 

                stream_a = (
                    ffmpeg.input(path_a, stream_loop=-1)
                    .trim(duration=duration_a)
                    .setpts('PTS-STARTPTS')
                    .filter('scale', 1080, 1920).filter('crop', 1080, 1920)
                    .filter('fps', fps=30, round='up')
                )

                stream_b = (
                    ffmpeg.input(path_b, stream_loop=-1)
                    .trim(duration=duration_b)
                    .setpts('PTS-STARTPTS')
                    .filter('scale', 1080, 1920).filter('crop', 1080, 1920)
                    .filter('fps', fps=30, round='up')
                )

                video_stream = ffmpeg.concat(stream_a, stream_b, v=1, a=0)

            # 💬 SUBTITLES (burned-in narration text)
            if self.subtitles and scene.get('text'):
                video_stream = self._add_subtitle(video_stream, scene['text'], scene_id)

            # Combine Video + Audio
            runner = ffmpeg.output(
                video_stream, 
                input_audio, 
                output_path, 
                vcodec='libx264', 
                acodec='aac', 
                pix_fmt='yuv420p',
                shortest=None
            )
            
            runner.run(overwrite_output=True, quiet=True)
            return output_path

        except ffmpeg.Error as e:
            print(f"❌ Render Fail Scene {scene_id}: {e.stderr.decode('utf8') if e.stderr else str(e)}")
            return None

    def render_all_scenes(self, script_data, video_pairs):
        """
        Iterates script, handles Avatar injection logic (TWICE), and renders individual scenes.
        """
        rendered_paths = []
        
        # 1. Randomly pick TWO distinct middle scenes for the Avatar
        # We pick from range [1, len-2] to avoid the Hook (0) and Outro (last)
        avatar_indices = []
        
        talking_mode = bool(self.talking_avatar_image)
        avatar_source_ok = talking_mode or os.path.exists(self.avatar_path)

        # Only inject if we have enough scenes (need at least 4 scenes to safely pick 2 middle ones)
        if len(script_data) >= 4 and avatar_source_ok:
            valid_range = list(range(1, len(script_data) - 1)) # All valid middle indices

            # Pick 2 unique indices if possible, otherwise just 1
            count_to_pick = 2 if len(valid_range) >= 2 else 1
            avatar_indices = random.sample(valid_range, count_to_pick)

            # Sort them just for cleaner logging
            avatar_indices.sort()
            human_readable_indices = [i + 1 for i in avatar_indices]
            mode = "🗣️ Talking" if talking_mode else "🤖 Static"
            print(f"🎲 Avatar ({mode}) set for Scenes: {human_readable_indices}")

        # 2. Render Loop
        for i, scene in enumerate(script_data):
            current_pair = video_pairs[i]
            is_avatar = False

            # Injection Logic: Check if current index is in our chosen list
            if i in avatar_indices:
                is_avatar = True
                if talking_mode:
                    # Lip-sync the avatar image to THIS scene's narration.
                    clip = self._make_talking_clip(scene)
                    if clip:
                        current_pair = (clip, None)
                    else:
                        # SadTalker failed — fall back to stock footage if we have it
                        is_avatar = False
                        current_pair = video_pairs[i]
                        if current_pair is None:
                            continue
                else:
                    current_pair = (self.avatar_path, None)
            elif current_pair is None:
                continue

            output_path = self.process_scene(scene, current_pair, is_avatar)
            if output_path:
                rendered_paths.append(output_path)

        return rendered_paths

    def _make_talking_clip(self, scene):
        """Generates a lip-synced avatar clip for one scene; None on failure."""
        from modules import talking_avatar
        out_path = os.path.join(self.temp_dir, f"talking_{scene['id']}.mp4")
        try:
            return talking_avatar.generate_talking_clip(
                self.talking_avatar_image, scene['audio_path'], out_path,
                enhancer=self.talking_enhancer,
            )
        except Exception as e:
            print(f"   ⚠️ Talking-avatar generation failed for scene {scene['id']}: {e}")
            return None

    def _xfade_pair(self, clip_a, clip_b, out_path, effect, trans_dur, final):
        """
        Crossfades exactly TWO clips (a -> b) into out_path.
        Only two inputs are ever open, so peak memory stays low — this is what
        lets the stitch fit inside a 1GB Streamlit Cloud container.
        """
        dur_a = self.get_duration(clip_a)
        offset = max(dur_a - trans_dur, 0)

        in_a = ffmpeg.input(clip_a)
        in_b = ffmpeg.input(clip_b)
        v = ffmpeg.filter([in_a.video, in_b.video], 'xfade',
                          transition=effect, duration=trans_dur, offset=offset)
        a = ffmpeg.filter([in_a.audio, in_b.audio], 'acrossfade', d=trans_dur)

        kwargs = dict(vcodec='libx264', acodec='aac', pix_fmt='yuv420p',
                      preset='veryfast', crf=20, threads=2)
        if final:
            kwargs['movflags'] = 'faststart'  # Windows/streaming compatibility
        ffmpeg.output(v, a, out_path, **kwargs).run(overwrite_output=True, quiet=True)

    def concatenate_with_transitions(self, video_paths, output_filename="final_short.mp4"):
        """
        Stitches rendered scenes together with xfade transitions.

        DEPLOY BUILD: uses INCREMENTAL PAIRWISE stitching (two clips at a time,
        writing an intermediate each step) instead of one giant N-input
        filtergraph. The single-graph approach opens every scene's decoder at
        once and OOM-kills on low-RAM hosts (Streamlit Cloud free tier = 1GB);
        pairwise keeps only two clips in memory. Transitions are preserved.
        """
        print("🎬 Stitching final video (low-memory pairwise)...")
        output_path = os.path.join(self.final_dir, output_filename)

        if os.path.exists(output_path):
            try:
                os.remove(output_path)
            except Exception:
                print("⚠️ Warning: Could not delete old file. It might be open in a player.")

        video_paths = [p for p in video_paths if p]
        if not video_paths:
            return None

        # Single scene: just normalise it into the final container.
        if len(video_paths) == 1:
            try:
                ffmpeg.input(video_paths[0]).output(
                    output_path, vcodec='libx264', acodec='aac',
                    pix_fmt='yuv420p', preset='veryfast', crf=20,
                    movflags='faststart',
                ).run(overwrite_output=True, quiet=True)
                print(f"✅ FINAL VIDEO SAVED: {output_path}")
                return output_path
            except ffmpeg.Error as e:
                print(f"❌ Stitching Error: {e.stderr.decode('utf8') if e.stderr else e}")
                return None

        trans_dur = 0.5
        accum = video_paths[0]
        accum_is_temp = False
        try:
            for i in range(1, len(video_paths)):
                is_last = (i == len(video_paths) - 1)
                step_out = output_path if is_last else os.path.join(self.temp_dir, f"_stitch_{i}.mp4")
                effect = random.choice(self.transitions)
                print(f"   ✨ Transition {i}/{len(video_paths) - 1}: '{effect}'")

                self._xfade_pair(accum, video_paths[i], step_out, effect, trans_dur, final=is_last)

                # drop the previous intermediate to free disk
                if accum_is_temp:
                    try:
                        os.remove(accum)
                    except Exception:
                        pass
                accum = step_out
                accum_is_temp = not is_last

            print(f"✅ FINAL VIDEO SAVED: {output_path}")
            return output_path

        except ffmpeg.Error as e:
            error_log = e.stderr.decode('utf8') if e.stderr else str(e)
            print(f"❌ Stitching Error: {error_log}")
            return None