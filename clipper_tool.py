import os
import re
import json
import time
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext


def slugify_headline(text, idx):
    cleaned = re.sub(r'[\\/*?:"<>|]+', "", str(text or "")).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", cleaned).strip("_")[:45]
    return f"{idx:02d}_{cleaned or f'Clip_{idx:02d}'}"


def parse_time_token(token):
    parts = [float(p) for p in token.strip().split(":")]
    if len(parts) == 2:
        return parts[0] * 60.0 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600.0 + parts[1] * 60.0 + parts[2]
    raise ValueError(f"Invalid timestamp: {token}")


def clean_title_line(text):
    t = re.sub(r"[*#`\"“”]+", "", str(text or "")).strip()
    t = re.sub(r"^\d+[\).\-\s]+", "", t)
    t = re.sub(r"^(headline|title|hook|moment\s*\d*)\s*[:\-–—]\s*", "", t, flags=re.I)
    return t.strip(" :-–—[]()")


def parse_moments_txt(txt_path):
    clips = []
    prev_title = ""
    time_re = re.compile(r"\(?(\d{1,2}:\d{2}(?::\d{2})?)\s*[-–—to]+\s*(\d{1,2}:\d{2}(?::\d{2})?)\)?")
    with open(txt_path, "r", encoding="utf-8") as f:
        for line in f:
            raw = line.strip()
            m = time_re.search(raw)
            if not m:
                if raw:
                    cand = clean_title_line(raw)
                    if cand:
                        prev_title = cand
                continue
            s_sec, e_sec = parse_time_token(m.group(1)), parse_time_token(m.group(2))
            if e_sec <= s_sec:
                continue
            title = re.sub(r"^\d+[\).\-\s]+", "", raw[:m.start()].strip()).strip(" :-–—")
            if not title:
                title = raw[m.end():].strip(" :-–—") or prev_title or f"Moment {len(clips) + 1}"
            prev_title = ""
            clips.append({"headline": title, "start_time": s_sec, "end_time": e_sec})
    return clips


def title_to_lines(title, width=22, max_lines=3):
    # drawtext-safe title: only letters/digits/space/-.!? then wrapped in lines
    clean = re.sub(r"[^A-Za-z0-9 \-.!?]+", "", str(title or ""))
    clean = re.sub(r"\s+", " ", clean).strip()
    lines, cur = [], ""
    for w in clean.split(" "):
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines[:max_lines]


WHISPER_MODEL_SIZE = "small"  # "base" = fast, "small" = balanced, "medium" = most accurate but slow on 8GB/CPU
WHISPER_LANGUAGE = "en"  # English subtitles
ASR_PROMPT = "Hey guys, welcome back to the channel. Today we are playing GTA 6."
SUB_CENTER_Y = 1670  # subtitle centre inside the bottom blur area (1080x1920 frame)
LOGO_FILE = "like_subscribe.png"  # apni PNG isi naam se tool wale folder me rakh doge to wahi use hogi
LOGO_Y = 395  # logo ka top, upar ke blur hisse me (title ke neeche, video ke upar)
LOGO_LAST_SECONDS = 3  # logo har clip ke aakhri itne second hi dikhega


def ensure_logo_file():
    try:
        if not os.path.exists(LOGO_FILE):
            import base64
            with open(LOGO_FILE, "wb") as f:
                f.write(base64.b64decode(LIKE_SUB_PNG_B64))
        return LOGO_FILE
    except Exception:
        return None


def load_asr_model():
    try:
        from faster_whisper import WhisperModel
        return ("faster", WhisperModel(WHISPER_MODEL_SIZE, device="cpu", compute_type="int8"))
    except ImportError:
        pass
    try:
        import whisper
        return ("openai", whisper.load_model(WHISPER_MODEL_SIZE))
    except ImportError:
        raise RuntimeError("Whisper installed nahi hai. CMD me chalao: pip install faster-whisper")


def transcribe_words(asr, wav_path):
    kind, model = asr
    words = []
    if kind == "faster":
        # wav ko khud padh ke array dete hain, taaki faster-whisper ka av.open() use hi na ho
        import wave
        import numpy as np
        with wave.open(wav_path, "rb") as wf:
            audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        segs, _ = model.transcribe(
            audio, language=WHISPER_LANGUAGE, task="transcribe", beam_size=5, word_timestamps=True,
            condition_on_previous_text=False, initial_prompt=ASR_PROMPT, vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 300, "threshold": 0.3},
        )
        for sg in segs:
            for w in (sg.words or []):
                t = (w.word or "").strip()
                if t:
                    words.append((float(w.start), float(w.end), t))
    else:
        res = model.transcribe(
            wav_path, language=WHISPER_LANGUAGE, word_timestamps=True,
            condition_on_previous_text=False, initial_prompt=ASR_PROMPT, fp16=False,
        )
        for sg in res.get("segments", []):
            for w in sg.get("words", []):
                t = str(w.get("word", "")).strip()
                if t:
                    words.append((float(w["start"]), float(w["end"]), t))
    return words


def build_ass(words, path, center_y=SUB_CENTER_Y):
    def ts(t):
        cs = int(round(max(0.0, t) * 100))
        h, rem = divmod(cs, 360000)
        m, rem = divmod(rem, 6000)
        sec, c = divmod(rem, 100)
        return f"{h}:{m:02d}:{sec:02d}.{c:02d}"

    chunks, cur = [], []
    for w in words:
        if cur and (len(" ".join(x[2] for x in cur)) + 1 + len(w[2]) > 24 or len(cur) >= 5 or w[0] - cur[-1][1] > 0.7):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)

    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Sub,Arial,76,&H0000FFFF,&H0000FFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,7,0,5,40,40,0,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = [header]
    for k, ch in enumerate(chunks):
        st = ch[0][0]
        en = max(ch[-1][1], st + 0.3)
        if k + 1 < len(chunks):
            nxt = chunks[k + 1][0][0]
            if nxt - en < 0.25:
                en = max(nxt, st + 0.1)
        text = " ".join(x[2] for x in ch).replace("{", "(").replace("}", ")").replace("\\", "")
        lines.append(f"Dialogue: 0,{ts(st)},{ts(en)},Sub,,0,0,0,,{{\\an5\\pos(540,{center_y})}}{text}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(lines)
    return len(chunks)


def build_capcut_916_filter(scale_pct=136.0, pos_x=-384.0, pos_y=0.0, title=None, subs_file=None, logo=False, logo_start=0.0):
    # CapCut 9:16 (1080x1920) with solid black top/bottom, scale%, and X/Y pan
    s_factor = max(0.1, float(scale_pct) / 100.0)
    x_expr = f"(W-w)/2+({pos_x})"
    y_expr = f"(H-h)/2-({pos_y})"
    title_lines = []
    font_file = None
    if title:
        for cand in ("impact.ttf", "arialbd.ttf"):
            if os.path.exists("C:/Windows/Fonts/" + cand):
                font_file = cand
                break
    draw_chain = ""
    if font_file:
        up = str(title).upper()
        title_lines = title_to_lines(up, width=18, max_lines=99)
        if len(title_lines) > 3:
            title_lines = title_to_lines(up, width=26, max_lines=3)
            t_size = 72
        else:
            t_size = {1: 100, 2: 92, 3: 82}.get(len(title_lines), 82)
    if title_lines:
        line_h = int(t_size * 1.12)
        block = len(title_lines) * line_h
        y0 = 215 - block // 2
        ops = []
        for i, ln in enumerate(title_lines):
            d = round(0.12 * i, 2)
            p = f"min(1,max(0,(t-{d})/0.35))"
            ops.append(
                f"drawtext=fontfile='C\\:/Windows/Fonts/{font_file}':text='{ln}':"
                f"fontsize={t_size}:fontcolor=0xFFD60A:borderw=8:bordercolor=black:"
                f"shadowcolor=0xE11D48@0.9:shadowx=6:shadowy=6:"
                f"x=(w-text_w)/2:y='{y0 + i * line_h}-40*pow(1-{p},2)':alpha='min(1,max(0,(t-{d})/0.3))'"
            )
        bar_t = round(0.12 * len(title_lines) + 0.15, 2)
        ops.append(f"drawbox=x=(iw-300)/2:y={y0 + block + 10}:w=300:h=10:color=0xE11D48:t=fill:enable='gte(t,{bar_t})'")
        parts = []
        for k, op in enumerate(ops):
            src = "[vtmp]" if k == 0 else f"[vt{k}]"
            dst = "[vout]" if k == len(ops) - 1 else f"[vt{k + 1}]"
            parts.append(f"{src}{op}{dst}")
        draw_chain = ";".join(parts)
    fc_str = (
        f"[0:v]fps=30,split=2[a][b];"
        f"[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=8:2,scale=1080:1920[bg];"
        f"[b]scale=trunc(1080*{s_factor}/2)*2:-2[fg];"
        f"[bg][fg]overlay=x={x_expr}:y={y_expr}:shortest=1[vout]"
    ) if not title_lines else (
        f"[0:v]fps=30,split=2[a][b];"
        f"[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=8:2,scale=1080:1920[bg];"
        f"[b]scale=trunc(1080*{s_factor}/2)*2:-2[fg];"
        f"[bg][fg]overlay=x={x_expr}:y={y_expr}:shortest=1[vtmp];"
        + draw_chain
    )
    if logo:
        en = f":enable='gte(t,{max(0.0, float(logo_start)):.2f})'"
        fc_str = re.sub(
            r"shortest=1\[(vout|vtmp)\]",
            lambda mm: f"shortest=1[vlg];[vlg][1:v]overlay=x=(W-w)/2:y={LOGO_Y}:shortest=1{en}[{mm.group(1)}]",
            fc_str, count=1)
    if subs_file:
        fc_str = fc_str[:-len("[vout]")] + (
            f"[vpre];[vpre]subtitles=filename='{subs_file}':fontsdir='C\\:/Windows/Fonts'[vout]"
        )
    return fc_str


class ClipperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("9:16 Black + Scale/Pan Scene Cutter")
        self.root.geometry("960x680")
        self.root.configure(bg="#121212")

        self.max_slots = 10
        self.video_paths = [tk.StringVar() for _ in range(self.max_slots)]
        self.moments_txt_paths = [tk.StringVar() for _ in range(self.max_slots)]
        self.scale_var = tk.StringVar(value="136")
        self.pos_x_var = tk.StringVar(value="-200")
        self.pos_y_var = tk.StringVar(value="0")
        self.subs_var = tk.BooleanVar(value=True)
        self.logo_var = tk.BooleanVar(value=True)

        pad = {"padx": 10, "pady": 6}
        lbl = {"bg": "#121212", "fg": "#f3f4f6", "font": ("Segoe UI", 9)}
        ent = {"bg": "#252525", "fg": "#f3f4f6", "insertbackground": "#f3f4f6", "relief": "flat", "highlightthickness": 1, "highlightbackground": "#333333", "highlightcolor": "#e11d48"}
        btn = {"bg": "#2b2b2b", "fg": "#f3f4f6", "relief": "flat", "padx": 10, "pady": 2}

        slot_pad = {"padx": 6, "pady": 2}
        tk.Label(root, text="Video File", **lbl).grid(row=0, column=1, sticky="w", **slot_pad)
        tk.Label(root, text="Moments TXT", **lbl).grid(row=0, column=3, sticky="w", **slot_pad)
        for n in range(self.max_slots):
            tk.Label(root, text=f"Video {n + 1}:", **lbl).grid(row=n + 1, column=0, sticky="w", **slot_pad)
            tk.Entry(root, textvariable=self.video_paths[n], width=38, **ent).grid(row=n + 1, column=1, **slot_pad)
            tk.Button(root, text="Browse", command=lambda k=n: self.pick_video(k), **btn).grid(row=n + 1, column=2, **slot_pad)
            tk.Entry(root, textvariable=self.moments_txt_paths[n], width=38, **ent).grid(row=n + 1, column=3, **slot_pad)
            tk.Button(root, text="Browse", command=lambda k=n: self.pick_txt(k), **btn).grid(row=n + 1, column=4, **slot_pad)

        opts = tk.Frame(root, bg="#121212")
        opts.grid(row=11, column=0, columnspan=5, sticky="w", **pad)
        tk.Label(opts, text="Scale (%):", **lbl).pack(side="left")
        tk.Entry(opts, textvariable=self.scale_var, width=7, **ent).pack(side="left", padx=(4, 12))
        tk.Label(opts, text="Pos X:", **lbl).pack(side="left")
        tk.Entry(opts, textvariable=self.pos_x_var, width=8, **ent).pack(side="left", padx=(4, 12))
        tk.Label(opts, text="Pos Y:", **lbl).pack(side="left")
        tk.Entry(opts, textvariable=self.pos_y_var, width=8, **ent).pack(side="left", padx=(4, 12))
        tk.Checkbutton(opts, text="English Subtitles", variable=self.subs_var, bg="#121212", fg="#f3f4f6", selectcolor="#252525", activebackground="#121212", activeforeground="#f3f4f6", font=("Segoe UI", 9)).pack(side="left", padx=(4, 0))
        tk.Checkbutton(opts, text="Like/Subscribe", variable=self.logo_var, bg="#121212", fg="#f3f4f6", selectcolor="#252525", activebackground="#121212", activeforeground="#f3f4f6", font=("Segoe UI", 9)).pack(side="left", padx=(8, 0))

        self.start_btn = tk.Button(root, text="Cut 9:16 Clips", command=self.start_thread, bg="#e11d48", fg="white", relief="flat", padx=16, pady=5, font=("Segoe UI", 10, "bold"))
        self.start_btn.grid(row=12, column=0, columnspan=5, pady=6)

        self.log_box = scrolledtext.ScrolledText(root, width=120, height=8, state="disabled", bg="#0b0b0b", fg="#e5e7eb", relief="flat", highlightthickness=1, highlightbackground="#2a2a2a", font=("Consolas", 9))
        self.log_box.grid(row=13, column=0, columnspan=5, **pad)

    def log(self, msg):
        self.root.after(0, lambda m=msg: (
            self.log_box.config(state="normal"),
            self.log_box.insert(tk.END, m + "\n"),
            self.log_box.see(tk.END),
            self.log_box.config(state="disabled"),
        ))

    def pick_video(self, idx):
        p = filedialog.askopenfilename(filetypes=[("Video files", "*.mp4 *.mkv *.mov *.webm")])
        if p:
            self.video_paths[idx].set(p)

    def pick_txt(self, idx):
        p = filedialog.askopenfilename(filetypes=[("Text files", "*.txt")])
        if p:
            self.moments_txt_paths[idx].set(p)

    def get_pairs(self):
        pairs = []
        for n in range(self.max_slots):
            v = self.video_paths[n].get().strip()
            t = self.moments_txt_paths[n].get().strip()
            if not v and not t:
                continue
            if not os.path.exists(v):
                return None, f"Slot {n + 1}: pehle valid video file chuno."
            if not os.path.exists(t):
                return None, f"Slot {n + 1}: pehle Moments TXT file chuno."
            pairs.append((n + 1, v, t))
        if not pairs:
            return None, "Kam se kam ek video aur uska Moments TXT chuno."
        return pairs, None

    def start_thread(self):
        pairs, err = self.get_pairs()
        if err:
            messagebox.showerror("Error", err)
            return
        self.start_btn.config(state="disabled")
        threading.Thread(target=self.run_cut, daemon=True).start()

    def run_cut(self):
        try:
            pairs, err = self.get_pairs()
            if err:
                raise ValueError(err)
            scale_pct = float(self.scale_var.get().strip() or "136")
            pos_x = float(self.pos_x_var.get().strip() or "-200")
            pos_y = float(self.pos_y_var.get().strip() or "0")

            os.makedirs("output_clips", exist_ok=True)
            picked = []
            for slot, vid, txt in pairs:
                clips_here = parse_moments_txt(txt)
                if not clips_here:
                    self.log(f"Slot {slot}: TXT mein valid timestamp lines nahi mili, skip.")
                    continue
                for cl in clips_here:
                    cl["video"] = vid
                    cl["slot"] = slot
                    picked.append(cl)
                self.log(f"Slot {slot}: {len(clips_here)} moments mile.")
            if not picked:
                raise ValueError("Kisi bhi TXT mein valid timestamp lines nahi mili.")

            fc = build_capcut_916_filter(scale_pct=scale_pct, pos_x=pos_x, pos_y=pos_y)
            meta = []

            logo_path = ensure_logo_file() if self.logo_var.get() else None
            if self.logo_var.get() and not logo_path:
                self.log("Like/Subscribe PNG nahi ban payi, bina logo chalega.")

            use_subs = bool(self.subs_var.get())
            asr = None
            if use_subs:
                self.log("Whisper model load ho raha hai (pehli baar download hoga)...")
                try:
                    asr = load_asr_model()
                except Exception as e:
                    self.log(f"Subtitles off: {e}")
                    use_subs = False

            for i, c in enumerate(picked, start=1):
                in_video = c["video"]
                dur = c["end_time"] - c["start_time"]
                if dur <= 0.5:
                    continue
                out_video = os.path.join("output_clips", f"{slugify_headline(c['headline'], i)}.mp4")
                if os.path.exists(out_video):
                    os.remove(out_video)

                subs_name = None
                wav_name = f"temp_audio_{i}.wav"
                ass_name = f"temp_subs_{i}.ass"
                if use_subs:
                    try:
                        self.log(f"Subtitles bana raha hu {i}/{len(picked)}...")
                        subprocess.run(
                            ["ffmpeg", "-y", "-ss", str(c["start_time"]), "-i", in_video, "-t", str(dur),
                             "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav_name],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
                        words = transcribe_words(asr, wav_name)
                        if words:
                            n = build_ass(words, ass_name)
                            subs_name = ass_name
                            self.log(f"Subtitles ready: {len(words)} words, {n} lines")
                        else:
                            self.log("Is clip me bolti awaaz detect nahi hui, bina subtitles.")
                    except Exception as e:
                        self.log(f"Subtitle error (bina subtitles chalega): {e}")
                    finally:
                        if os.path.exists(wav_name):
                            os.remove(wav_name)

                def make_cmd(sub_file):
                    return [
                        "ffmpeg", "-y",
                        "-ss", str(c["start_time"]),
                        "-i", in_video,
                        *(["-loop", "1", "-i", logo_path] if logo_path else []),
                        "-t", str(dur),
                        "-filter_complex", build_capcut_916_filter(scale_pct=scale_pct, pos_x=pos_x, pos_y=pos_y, title=c["headline"], subs_file=sub_file, logo=bool(logo_path), logo_start=dur - LOGO_LAST_SECONDS),
                        "-map", "[vout]",
                        "-map", "0:a?",
                        "-c:v", "libx264", "-crf", "26", "-preset", "ultrafast",
                        "-maxrate", "8M", "-bufsize", "16M",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        "-c:a", "aac", "-b:a", "160k",
                        out_video,
                    ]

                t0 = time.time()
                self.log(f"Cutting {i}/{len(picked)} -> {os.path.basename(out_video)}")
                proc = subprocess.run(make_cmd(subs_name), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=600)
                if (proc.returncode != 0 or not os.path.exists(out_video) or os.path.getsize(out_video) == 0) and subs_name:
                    self.log(f"Subtitle render fail, bina subtitles retry: {(proc.stderr or '')[-200:].strip()}")
                    if os.path.exists(out_video):
                        os.remove(out_video)
                    proc = subprocess.run(make_cmd(None), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=600)
                if os.path.exists(ass_name):
                    os.remove(ass_name)
                if proc.returncode != 0 or not os.path.exists(out_video) or os.path.getsize(out_video) == 0:
                    if os.path.exists(out_video):
                        os.remove(out_video)
                    self.log(f"Fail {os.path.basename(out_video)}: {(proc.stderr or '')[-250:].strip()}")
                else:
                    self.log(f"Done {os.path.basename(out_video)} in {time.time() - t0:.1f}s")
                    meta.append({"clip": i, "slot": c["slot"], "video": in_video, "file": out_video, "start": c["start_time"], "end": c["end_time"], "headline": c["headline"]})

            with open(os.path.join("output_clips", "clips_info.json"), "w", encoding="utf-8") as mf:
                json.dump(meta, mf, ensure_ascii=False, indent=2)
            self.log(f"Complete! {len(meta)} clips ready in output_clips.")
            self.root.after(0, lambda n=len(meta): messagebox.showinfo("Complete", f"{n} clips ready!"))
        except Exception as e:
            self.log(f"Error: {e}")
            self.root.after(0, lambda m=str(e): messagebox.showerror("Error", m))
        finally:
            self.root.after(0, lambda: self.start_btn.config(state="normal"))


LIKE_SUB_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAkcAAABsCAYAAABgtxYrAADWIElEQVR42uz9d7Qnx5XfCX5uRKT5medfeVQVUCh4T4AwBA1AkE3fbDabzRa7pZ"
    "Y00ow0o5kjrZmWWprdM7NnV72as7PSnj07siONXBu11E2jpmeTTU+QIEAQ3pf39dzPZGZE3P0j8/d7v1dVKBRJsAmy362TFb+XPiMjI258773f"
    "C5uyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZuyKZvyQ4n81F9gUzZlU35sop"
    "tVsCmbsimbytGrd9KmUzWbVbwpm/LTrR8Z0LhZD5tyAemAmYNW5pzBA/V/AATndMm54dJw6Ddr6k9X5sCehfhnZX4zA5KTZCHNw6lytXo1zul+"
    "HEqRgrml05m+bmpqf7csO/3BwPiyrLUlY8Y6UySi3hObNaMOePR7ct2rORWOl6IS6oX0utG6iCHW9/YqqJevas9hTF13EaJZL5lYR5h4WTIBEU"
    "yuu0S19pXejwHixD1cbL9Lu96r1CLiy97tuIw/wF29YhckP1o9nvOKX7E9xUs850W+OR2KDo95nj8Mp37GO9lNgOyHlD2w64505r+5yrV3aVhT"
    "1UoMESOGk4ntPZvyB48OedBAuZQzXBqyqSj9mGSRNGnjkilLe6+xt5wM8bmXbHnsRFUVP+42Pg/WQloBBZSDepT50xDZmiTZNSHZdV3S+sD8tr"
    "ljHz8lnzreHy6fovyRlCT3Kvcw5qZOZ3YX7L4+ze7eG/hgpwo7fFBTikEQHAYRQbXuxJ3LLkE5evUAroiiL9tO5OJVM1KYpD5H1ADyI46KzT29"
    "GhKAgKCmvi2V9bK5bVRARcfbJpWjc/e/pGpXfYU2IWBdc85zvxfbrLNo9C8zZk1obObV+8LDJZwo6qVdTS9pP33FrSqX9nyyYSpyvparQIm84r"
    "n0InsYiAW6tJzYj50W/bKJce1H//bsJbThcE7L2FiOFTp7iR+E3fh3aHoUaw3RJFq6tDpYhWMHhmurm0rSDy7bcdNXYd5zd9a6tm2zKEXfWO+j"
    "N2qOxspvL4q7rmqZZ5bVnjlo3X96xpbfWknC2tlNJelVVIpIZrAzd0r2rmvbs69PQ5w2Plx7NjfPPGaq33+I3mcOV/3Bj0MhckmS2KpKr3X5zT"
    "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"
    "MXhxoRLAGFJrEUzQxqK00d6Aq2LmlVWikUbmYKaThTN72m25D3I607OJjqSpNGtCdbPViqdZWpxuPzPddEaAFJzMMNPbKttqpZCsxfF8HAbBDz"
    "f6/e+uV9UhnPu5kd/7WYV2qwg4q88/9vi3XtXr/f1b0/R/vFKrtypTacoyiPPYIHrC8pXOMcAxBryywXbmGKUJA1+5NZt889So+HufeOSBu4Dq"
    "YqbxfmxwVMSf4uvPPv89f9ll/9+b+73j+7LWy02e38JgvFiVlc7EY8SSiqBcoKn/PiMdE8L50TjTcm1Rja7N1tfN3e/Zjim8UtRqUzr9x51UZ3"
    "NeVFDYs6xi2+u1ttPAk/dsRusn5bHnQ2O9dBYjnAc2V1OtmnM9oOeTu6NfJIgyqyxzbqYnnM85nQdNc8EYNi7MTmeLcsJLPK8wLY19iShrWgp+"
    "5vPdmh4rU0+k2Q/Yqhd1Og8gp71DnUd/N4m829jlzXPmRY/pZmPiFeg0Q0zLrTv3/LoKT1U2HQ4S/fjh2n/ixPryobzVGo7qur5Yp29v8ZXSlE"
    "pQQeEDwaKmfikpkTHSkjYJsQk6bYdazPOPHj754PiFE3NBmVd6kp7XokHjAqFq6uxLma0O2nqvJnfMSzhtrhAUNZp6m97IrAVfkJi0jZwp3UHh"
    "lOD11u8SFTXFggK3qdIcApu/B/BKMzR644hOHhh3+nc/Ufv/32Oj0Y5q50/YHHBkMKjWi/Ctdtv8YeLdLVLV+7xzri1MNVJpdF7HSgVvEiqTUP"
    "hKrzspTmTZXU+56u9985EH7hKo6ov8mu1P+oerdV3cu7Jy74m6fvoKpa65qdP51b53d1gJrX5d790T1IFF1bJGwrYJb5sGjrjzmqWni+fszmPm"
    "VQHopiheqa2vADoCJZGYiX8+i9XZwBEC1qupeeXZ2AHZxoKpM8KC2UXsfKAanJ55paagIH5nQImeVpxshk4UokKzI5SpwukmGJr9nd4WctkKOm"
    "lKLDeT32f/fus1ahWFA7XoLWA1qIAW3bxur2KZSPjJptSB2i7Rd6ZErtmpW50RkImSmZJvznJXZEbF+WxKR2oK7c7FY5xz0VebjJY6JzASXiwG"
    "PJUOOCMgefG+mz02KeNXalbMYFM/bFbnKjT5JwF9hu2BnoK27SBWzSy958PBTXrdq0BQYSr+NvtnfqYMefui6xtKwgm6NrpYFv/Csbp47pSST5"
    "/w4Ute6/WhD/lJ8evrZemiF8PF2ca4+hTpoweMOmm12hOCxYjTVizaxEGVaUPt6mDSDnlI8EaxZrtPf/u547/92c//1icO7Nmze5ck//eOqf9q"
    "35oFkwgJGvEpXjxFw0JNSqbVbOl0M+d62ZxTpvdJaxymMeg9A8+nhCAyFfljG7MoSlEjOCUz82i8eV5F8ONFqJHxhsiPRqgXwiYpLjVQpenzzz"
    "r3h89sDJ9+Ic9H7Ih2vuQ2qkfVxtKee06pzh+kw9FbQuBWRDppaslAO1eHYA06TfVICMt5EVZCVay3F+56Av7+XSdP3lX9GEKM/zHbhVILTd59"
    "+eV7+0W14Eaj/vXd9luvTJIPzY3rBVV57b2foe6bQksJ5808nA9siBuQ8yhDmOXvz4qA1Ll31JjT6IczmWgGtd2080xMzuS8EzZTE5OGOE/ink"
    "1gM9pumn/PvjbXLwaUA7HN62wsr/ldUGcWyZwVemyAScQkGlEeJWbmNTT5marhDPTMq2xhn5ie5VYw5hHMtlemoChg0PjmVRDqyd/rs6XdT7al"
    "elv/zN6ReA1gmuudRYBbRURlmmRx+rEtAnjnAY7O55iobXHX0xKBmO60XwwcOSaaPmzhJ08HeC92TE0B1iR/ZTJ+HHbbJsc1q5JsM2Xdes2C2S"
    "poKptj98eprwsqRAb4XO8LAa0USjeKXCLTnBmtdcitOXok8KfP1OV315R6/jnv17i07CXUtcYceHm3+ze7RXHLkjW799vkDuXyJXE1bZVCrY+O"
    "08596+JGNksVWccNl/rf+PILL/zJo8O1NUC/bd/u6+8wc/9ZJy8ux9UsdDo6rR3rww1Ur3XWedUBwfvT5r/NJ9HMzFfxHos2hOBBGwg+jpuzTL"
    "dOb44Kr7aGkkSbgFYMvRx/phj/uyOj0SEDfhJxddYSksSv5Xk+3HGyuqCt3W6bfp53Xr9r16sP1uGXDoyL1y0puS0TSUUCBY6xEiqjq2WtH1zp"
    "9u851Wn/ybeeO3L34BIBRhcSHM1+nn7b5ZcvXW3Mdcn6oCXOqaqI7JDWoHUkq5xzcSrW55P5Ec7rLSG8+Pt0Q5Wd6xv1ud6hwWl92lmFn/AKwp"
    "YFijMsYDTZ3Y1uVtCRvJx9nRKaP84CePZjE3XveFP1GQBQaGAMZzi2dWk8/Tv4ic4zNNzEmd8ze39e5FhDwqN17LazfmXTr2frc9js9+lZbbtn"
    "Zz2Hl9Bmvv7FKPCto3z7+OI8j219dibAMJzhXoVpP5ytU8/juTpfcKRd840v/nmVd1ilsdYCYUu6iUmSMNJmdFjck8+W5QYXrlDwZz6H70mSlq"
    "3r5LIk2XPHlZf9+p4kuQGN0QG/Wsjdd5869cmV4WhoLSjblryTVM+trEwpsR7oxXa73amthhysxZLgihxaNo4oB1h7+kg7r3RgOzMy7ZZXNz0+"
    "e+zMgY0oSTD5TktioXQqrLo8H+0AoJ95W2q3TSuvO6/ote7Yr9QHW77uhdoHDIj1OrS6w+M6+/Q9K2v3uSQZr+T5JSWioC7Uh8jpy5/eGT47ba"
    "fttIu8Xaqg6IxT8eULSavvW1NUMU62AqGdttN+GiBJO5fautYqiqojgnIqCcHa6lIDRT8t5mjzg5W6cIp2O22n7bSddoHbzuy003baTttpO22n"
    "7bSdttN22k7baTttp+20nbbTdtpO22k7bafttJ2203baTttpO22n7bSdttN22k7baTttp+20nbbTdtpO22k7bafttJ12gdv/H7PbaXXmO21vAA"
    "AAAElFTkSuQmCC"
)


if __name__ == "__main__":
    root = tk.Tk()
    ClipperApp(root)
    root.mainloop()