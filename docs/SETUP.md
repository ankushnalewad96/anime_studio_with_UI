# Setup guide (Windows)

This guide gets Anime Studio running on your Windows PC. Do Part 1 first. It needs no graphics card and shows
you the whole app working with placeholder pictures. Then pick **one** option in Part 2 to make real pictures.

---

## Part 1: Run the app (about 20 minutes)

### 1. Install Docker Desktop

1. Go to https://www.docker.com/products/docker-desktop/ and click **Download for Windows**.
2. Run the installer. Keep **Use WSL 2** ticked.
3. Restart your PC when it asks.
4. Open **Docker Desktop** from the Start menu and wait until it says **Engine running** (bottom left).

### 2. Download Anime Studio

1. Open https://github.com/ankushnalewad96/anime_studio_with_UI
2. Click the green **Code** button, then **Download ZIP**.
3. Right-click the ZIP, choose **Extract All**, and extract it to `C:\anime_studio`.

(If you use GitHub Desktop, you can **Clone** the repo instead. Then you can update later with one click.)

### 3. Start it

1. Open the `C:\anime_studio` folder. Find the file `.env.example`.
2. Copy it and rename the copy to `.env` (exactly that, with the dot).
   If Windows hides file extensions: in File Explorer click **View**, then **Show**, then tick **File name extensions**.
3. Click the folder's address bar, type `powershell`, and press Enter. A blue window opens in that folder.
4. Type this and press Enter:

   ```
   docker compose up -d --build
   ```

   The first time takes 10 to 20 minutes (it downloads everything). Later starts take seconds.
5. Open http://localhost:3000 in your browser.

### 4. Try the whole pipeline (test mode)

1. Click **My Second First Year**.
2. Under **1 · Characters**, click **Generate** on Yuto at 18, Yuto at 30, Ayane, Mio and Shun.
   In test mode these are coloured placeholder cards.
3. Under **3 · Episodes**, click **Episode 1**.
4. In **Make shots**, keep `1` to `8` and click **▶ Make everything**.
5. Click **Jobs** (top right) to watch progress. When it's done, open **Videos & Shorts** and play your video.

The voices are real (Kokoro) even in test mode. The first voice job downloads the voice model, so it takes a
minute longer.

**Stop the app:** `docker compose down` · **Start again:** `docker compose up -d`
Your work is kept in Docker volumes, so stopping does not delete anything.

---

## Part 2: Make real pictures and clips (pick one)

All options use **ComfyUI**, a free program that runs the picture and video models on a graphics card (GPU).
Anime Studio sends it jobs over the network.

**What GPU do I need?** An NVIDIA card. To check yours: press `Ctrl + Shift + Esc`, click **Performance**, then **GPU**.
- 6 GB of VRAM: pictures work; motion shots use the zoom/pan effect. Follow **Your PC: 6 GB NVIDIA GPU** below.
- 8 GB of VRAM: pictures work well. Clips work but are slow; use the low settings at the end of this guide.
- 12 to 16 GB: pictures and clips both work.
- 24 GB or more: fast.
- No NVIDIA card (AMD, Intel, or a laptop without a GPU): use **Option C** (rented GPU).
- Want real moving clips on a 6 GB card: keep pictures on your PC and rent a GPU for clips (**Option C**).

### Your PC: 6 GB NVIDIA GPU

With 6 GB of VRAM, this is what runs where:

| Part | Where it runs | Notes |
|---|---|---|
| Pictures (FLUX.2 klein 4B) | ✅ Your GPU | Use the **6 GB GPU preset**. Speed is not measured yet; it will be slower than on a big GPU. You need **16 GB or more of normal RAM** (the text encoder runs there). |
| Voices (Kokoro) | ✅ Your CPU | No GPU needed |
| Subtitles (Whisper) | ✅ Your CPU | No GPU needed |
| Editing, Shorts | ✅ Your CPU | No GPU needed |
| Motion shots | ✅ Zoom/pan effect on your CPU | Like CapCut keyframes. The app reads each motion prompt ("slow push-in", "pans left", "pulls back") and moves the camera that way. |
| Real AI clips (Wan 2.2) | ❌ Not on 6 GB | Too big. Use a rented GPU just for clips (see below), only if you want them. |

**Steps:**

1. Do **Option A** below. In step 4, add `--only image` to download only the picture models (about 12 GB).
2. In Anime Studio open **Settings** and click **Use the 6 GB GPU preset**. This turns on real pictures,
   **Small GPU** and the **zoom/pan effect** for motion shots.
3. Enter `http://host.docker.internal:8188` as the ComfyUI address and click **Save and check**.
4. On the Characters page, click **Generate** for each character (or **Upload** your Gemini masters), so the
   test-mode placeholders are replaced by real pictures.
5. Go to Episode 1, tick **replace old pictures**, and click **▶ Make everything** for shots 1 to 8.

**If ComfyUI runs out of memory:** close games, browsers with many tabs and other GPU programs. If it still
fails, add `--lowvram` after `--listen` in `run_nvidia_gpu.bat`, or lower the size in
`.env` (`IMAGE_WIDTH=1024`, `IMAGE_HEIGHT=576`).

**Want real AI clips later?** Keep pictures on your PC and rent a GPU only for clips: set up **Option C**
(download only the clip models with `--only video`), then in **Settings** choose **AI clips** and paste the rented
GPU's address in **GPU address for clips only**. Turn the rented GPU off when the clips are done.

### Option A: ComfyUI on your own PC (Windows, NVIDIA)

We use the **portable** ComfyUI, because the app needs to talk to it over the network (the Desktop app is not made for that).

1. Install 7-Zip from https://www.7-zip.org (needed to unpack ComfyUI).
2. Open https://github.com/comfyanonymous/ComfyUI/releases. Under the newest release, open **Assets** and download the
   file whose name starts with `ComfyUI_windows_portable_nvidia` (`.7z`).
3. Right-click it → **7-Zip** → **Extract Here**, and move the folder to `C:\ComfyUI_windows_portable`.
4. Download the model files. In PowerShell, in your Anime Studio folder:

   ```
   C:\ComfyUI_windows_portable\python_embeded\python.exe comfyui\download_models.py --comfy-dir C:\ComfyUI_windows_portable\ComfyUI
   ```

   Add `--only image` at the end if you only want the picture models (6 GB GPUs).
5. Let the app reach ComfyUI: in `C:\ComfyUI_windows_portable`, right-click `run_nvidia_gpu.bat` → **Open with** → **Notepad**.
   At the end of the line that starts with `.\python_embeded\python.exe`, add a space and `--listen`. Save and close.
6. Double-click `run_nvidia_gpu.bat`. A black window opens. Wait until it says `To see the GUI go to`.
   If Windows Firewall asks, click **Allow**. Keep this window open while you make pictures.
7. In Anime Studio open **Settings**, choose **GPU with ComfyUI**, enter `http://host.docker.internal:8188`,
   and click **Save and check**. It should say **online** and **All model files found**.

### Option B: ComfyUI inside Docker (NVIDIA card, no extra programs)

1. Update your NVIDIA driver from https://www.nvidia.com/Download/index.aspx
2. In your `.env` file, change these two lines:

   ```
   GEN_BACKEND=comfyui
   COMFYUI_URLS=http://comfyui:8188
   ```

3. Start everything with the GPU part included:

   ```
   docker compose --profile gpu up -d --build
   ```

   The first start downloads about 30 GB of models. Watch it with `docker compose logs -f comfyui`.
4. Open **Settings** in Anime Studio and click **Check again** until it says **online**.

### Option C: Rented GPU on RunPod (real moving clips)

Use this for AI clips with Wan 2.2. Your own PC keeps making the pictures and voices; only the clips go to the
rented GPU. You pay per hour only while the pod is running. Check the price on the screen before you start
(an RTX 4090 was about $0.34 to $0.89 an hour in December 2026).

**A. Make the pod (once)**

1. Go to https://www.runpod.io, sign up, open **Billing** and add a little credit (for example $10).
2. Click **Pods** on the left, then **Deploy**.
3. Pick a GPU with **24 GB**: **RTX 4090** (or RTX 3090 / L4 / A5000).
4. Under the template, click **Change Template**, search **ComfyUI**, and pick the official **ComfyUI** template
   by Runpod.
5. Click **Edit Template**:
   - **Volume Disk**: `80` GB (room for the clip and picture models).
   - Under **Environment Variables**, add two:
     - `COMFYUI_PASSWORD` = a password you make up, at least 12 characters (for example `MySecondFirstYear2026`).
       The template may already show `COMFYUI_PASSWORD` set to `comfyui_password`. **Change that value** to your
       own password; everyone who knows the template knows the default.
     - `JUPYTER_PASSWORD` = another password you make up.
   - Click **Set Overrides** (or **Save**), so your changes are used.
6. Choose **On-Demand**, then click **Deploy On-Demand**. Wait until the pod says **Running**
   (the first start can take 5 to 15 minutes).

**B. Download the clip and picture models (once, about 62 GB, 20 to 30 minutes)**

1. On your pod, click **Connect**, then **Jupyter Lab** (port 8888). Type your `JUPYTER_PASSWORD`.
2. Click **File → New → Terminal**.
3. Copy this whole line, paste it in the terminal (right click → Paste), and press **Enter**:

   ```
   cd /workspace && curl -fsSLO https://raw.githubusercontent.com/ankushnalewad96/anime_studio_with_UI/main/comfyui/download_models.py && python3 download_models.py --comfy-dir /workspace/runpod-slim/ComfyUI --only video14,image_qwen
   ```

4. Wait until it says it is done.

**C. Connect it to Anime Studio**

1. On your pod, click **Connect**, then **HTTP Service [Port 8188]**. A tab opens; copy its address from the top bar.
   It looks like `https://abc123xyz-8188.proxy.runpod.net` (copy only up to `.net`).
2. In Anime Studio, open **Settings**. Under **Motion shots** click **Use AI clips on a rented GPU**.
   This picks the clip model **Wan 2.2 14B smart** with **HD clips** (1280 × 720): strong motion on every shot, full quality for fights
   and the picture model **Qwen-Image-Edit 2511** (much better pictures and faces, made on the pod too).
   Your PC still makes the voices and edits the video.
   For fights, read [FIGHT_SCENES.md](FIGHT_SCENES.md).
   To stop a job (or everything), open **Jobs** at the top right and press **Stop** or **Stop all**.
   This also tells the pod to drop what it is making, so you stop paying for work you don't want.
3. Paste the address into **GPU address for clips only**, type your `COMFYUI_PASSWORD` into
   **Password for the clip GPU**, and click **Save and check**.
4. Status should show the pod as **online · NVIDIA GeForce RTX 4090** and **✓ All model files found**.
   Your PC's ComfyUI still shows for pictures.
5. Open **Episode 1**, choose shots **1 to 3**, click **Make everything**. Each clip takes a few minutes.

**E. Voices and dubbed languages (optional, on the same pod)**

This adds emotional voices for English and Mandarin (Qwen3-TTS) and Hindi, Tamil, Telugu and Bengali
(Indic Parler-TTS), plus script translation (Qwen3 8B). All are Apache 2.0, free for monetized videos.
It needs about 35 GB more disk, so use a **120 GB** volume.

1. Make a free account at https://huggingface.co. Open https://huggingface.co/ai4bharat/indic-parler-tts and
   click **Agree and access repository** (needed for the Indian-language voices).
2. On Hugging Face, click your picture → **Settings** → **Access Tokens** → **Create new token** → type **Read** →
   **Create**. Copy the token (it starts with `hf_`).
3. On RunPod, click **Edit Pod** on your pod:
   - **Volume Disk**: `120` GB.
   - **Expose HTTP Ports**: add `8000` (keep the ones already there, e.g. `8188,8080,8888,8000`).
   - **Environment Variables**: add `HF_TOKEN` = your token.
   - Save. The pod restarts; your models stay.
4. Open **Jupyter Lab** → **Terminal**, paste this line and press **Enter** (the first time takes 10 to 20 minutes):

   ```
   curl -fsSL https://raw.githubusercontent.com/ankushnalewad96/anime_studio_with_UI/main/voice_server/setup_runpod.sh | bash
   ```

   It ends with `Voice server is running on port 8000`. **After every Start of the pod, paste the same line again**
   (it only takes a few seconds then).
5. On RunPod click **Connect** → **HTTP Service [Port 8000]** and copy the address
   (like `https://abc123xyz-8000.proxy.runpod.net`).
6. In Anime Studio **Settings → Voices and languages**, paste it, type your `COMFYUI_PASSWORD`, and click
   **Save and check**. It should say **online · voices: qwen + indic**.
7. On the series page, under **Voices and languages**, tick the dub languages and press **▶ Preview** to hear each
   character. Pick another voice if you don't like one.
8. In **Episode 1 → Voices & languages**, pick a language and click **▶ Make the … version**. You get a video with
   subtitles in that language, and an audio track (`.m4a`) you can add in **YouTube Studio → Languages → Add dub**
   on the English video. The first job downloads the voice models (about 25 GB), so it is slow once.

**F. Trained faces (same face in every frame)**

The same pod also trains one small "face model" (a LoRA, made with ai-toolkit, MIT) per character,
so every picture keeps exactly the same face, body and outfit. It needs about 60 GB more disk:
set **Volume Disk** to **200 GB** (Edit Pod), then paste the setup line from step E again (the first time
it installs the trainer, about 10 minutes more).

- It runs by itself: once you press **✓ Approve face** on a character, **Make the whole episode** trains that
  face first (about 1 to 2 hours per character, once), then makes the pictures with it.
- Each trained face is downloaded to your PC (inside the app's data folder) and kept for good. When you use a
  new pod, the app uploads it again by itself, so a face is trained only once.
- You can also press **Train face** on a character yourself. A new master picture means a new training.

The translations are a good first draft, not perfect. If you can, ask a native speaker to read them; you can fix any
line in the table, and your changes are kept.

**D. When you finish: stop the pod**

- On RunPod, click **Stop** on the pod. Stopped pods don't pay for the GPU, but the 40 GB disk costs a little
  (roughly $0.20 per GB a month, so about $16 a month for 80 GB). The models stay, so next time just click **Start**.
- The address usually stays the same after Start. If Settings says offline, copy the new address again (step C1).
- Not using it for a while? Click **Terminate** to stop all charges. Next time, repeat A to C.

Keep the password private. Anyone with the address *and* the password can use your pod.

> **Google Colab:** the free tier does not allow running a web server like ComfyUI that another app connects to.
> It is allowed with paid Colab compute units; run `comfyui/setup_remote_gpu.sh` there.

---

## Part 3: Making Episode 1

1. **Characters:** upload your Gemini master pictures (`Y18_master.png` and so on) with **Upload**, or click **Generate**
   and pick the best one under **Edit**. Every shot uses these, so take time to get them right.
2. **Voices:** pick a voice for each speaker and click **▶ Preview**. Yuto narrates almost everything, so choose his first.
3. **Shots:** click **▶ Make everything** for shots 1 to 8 first. Check the pictures. For any bad one, click
   **New pictures**, then **Edit**, and click the 2 you like best. **Edit** also lets you fix the prompt.
   You can **Upload** your own picture or clip for any shot.
4. When a group of shots looks good, do the next group (9 to 21, then 22 to 32 ...).
5. **Music:** click **Add music** and choose a track from YouTube's Audio Library. It plays quietly under the voice.
6. **Final video:** set `1` to `82` and click **Edit video**. Download it from **Videos & Shorts**,
   along with the `.srt` subtitle file and the chapter list for your description.
7. **Shorts:** the 3 Shorts from the pack are on the **Videos & Shorts** tab. Click **▶ Make Short**.

**On YouTube:** set **Altered content** to **Yes** when you upload, because the visuals are AI-made.

---

## Settings you can change (in `.env`)

| Setting | What it does |
|---|---|
| `GEN_BACKEND` | `mock` = test mode, `comfyui` = real pictures |
| `COMFYUI_URLS` | ComfyUI address. Several GPUs? Separate addresses with commas. |
| `IMAGE_WIDTH`, `IMAGE_HEIGHT` | Picture size (default 1536 × 864) |
| `VIDEO_WIDTH`, `VIDEO_HEIGHT`, `VIDEO_FRAMES` | Clip size and length. **Low VRAM:** `832`, `480`, `81` |
| `VIDEO_STEPS` | Fewer steps = faster clips, lower quality (default 20) |
| `LOW_VRAM` | `true` for 6 to 8 GB GPUs (same as the Small GPU box in Settings) |
| `CLIP_MODE` | `zoom` = zoom/pan effect, no GPU; `ai` = Wan 2.2 clips |
| `COMFYUI_VIDEO_URLS` | A separate GPU just for clips |

After changing `.env`, run `docker compose up -d` again.

## Model files (if you download by hand)

Put each file in the `models` sub-folder shown, inside your ComfyUI folder.

| Folder | File | Size |
|---|---|---|
| `models/diffusion_models` | [flux-2-klein-4b-fp8.safetensors](https://huggingface.co/black-forest-labs/FLUX.2-klein-4b-fp8/resolve/main/flux-2-klein-4b-fp8.safetensors) | 3.8 GB |
| `models/text_encoders` | [qwen_3_4b.safetensors](https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors) | 7.5 GB |
| `models/vae` | [flux2-vae.safetensors](https://huggingface.co/Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors) | 0.3 GB |
| `models/diffusion_models` | [wan2.2_ti2v_5B_fp16.safetensors](https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors) | 10 GB |
| `models/text_encoders` | [umt5_xxl_fp8_e4m3fn_scaled.safetensors](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors) | 6.7 GB |
| `models/vae` | [wan2.2_vae.safetensors](https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors) | 1.4 GB |

## When something goes wrong

- **A job failed:** open **Jobs**. The red text says why. Most errors say exactly what to do
  (for example "needs a master picture for Ayane").
- **Settings says offline:** check that the black ComfyUI window is open, that `run_nvidia_gpu.bat` has `--listen`,
  and that the address is `http://host.docker.internal:8188`.
- **Still seeing coloured test pictures after switching to GPU mode:** pictures made in Test mode get a yellow
  **test picture** tag. In GPU mode, **Make everything** replaces them (and test-mode character masters) by itself,
  and **New pictures** on a shot shows the new ones right away. Older pictures stay under **Edit**.
  On a 6 GB card the first picture can take a few minutes while the model loads; after that about 25 seconds each.
- **"a model file is probably missing":** run `download_models.py` again on the GPU machine.
- **See the logs:** `docker compose logs -f worker-gpu` (pictures and clips) or `docker compose logs -f worker-cpu`
  (voices and editing).
- **Out of memory on the GPU:** use the low VRAM clip settings above, or a bigger GPU.
