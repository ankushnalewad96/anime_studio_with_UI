# Studio upgrade guide: what is new, which button, what it costs

Times are for the rented RTX PRO 4500 pod (about $0.74 an hour). Every new feature uses free models that
allow a monetized YouTube channel.

## 1. Face versions and touch-up
- **What it does:** each new face is made 3 times. The studio keeps the best one and then fixes small
  mistakes (eyes, hands, skin) by itself. Older Yuto is made from young Yuto's face and checked against
  it, so he stays clearly the same man.
- **Button:** Characters page, **Generate** (or the one-click button). Approve each face once.
- **Cost:** about 3 to 4 minutes of GPU per face, once per character (about 5 cents).
- **Setting:** "Versions of each face" (1 to 4) and "Touch-up".

**Keeping a face:** once you approve a face, **Generate (same face)** always redraws that exact face (picture 1 is
your approved face). Use **New face** only when you want a completely different person. Whatever you write in
a character's sheet (for example "Indian" under Ethnicity) is followed exactly.

## 2. Locations
- **What it does:** 12 fixed places (train, platform, dorm, campus gate, hall, lecture room, café, office,
  hallway, track, street, hospital). Each place gets one empty picture. Every shot in that place uses this
  picture, so rooms look the same from shot to shot. Place pictures never contain people: if a face shows up,
  the picture is made again by itself.
- **Button:** Series page, **1b · Locations**, then **Make picture**. You can also add a place or edit one.
  The one-click button makes missing pictures by itself.
- **Cost:** about 1 minute per place (12 minutes for all 12, about 15 cents, once).

## 3. Music, room sound and sound effects
- **What it does:**
  - Every scene gets its own background music. It gets quieter by itself when someone speaks.
  - Every place gets a quiet room sound, such as train rumble or birds.
  - "SFX" lines in the script become real sound effects.
- **Button:** episode page, **Music & sound** tab, then **Make all music & sound**. You can change a
  scene's mood words and make that scene again.
- **Cost:** about 20 minutes for a whole episode (about 25 cents). The first time, the pod downloads the
  models by itself (about 14 GB).
- **Licences:** ACE-Step 1.5 is MIT. Stable Audio Open is free for commercial use while the channel earns
  under 1 million dollars a year.

## 4. Lip sync
- **What it does:** when a character speaks on screen (not Yuto's narration), the mouth moves with the
  voice line (Wan 2.2 S2V, Apache 2.0).
- **Button:** automatic in the one-click run. On a single shot, press **👄 Lip sync**.
- **Cost:** about 4 minutes per talking shot. Episode 1 has 5 such shots (about 20 minutes, 25 cents).

## 5. Camera moves and longer clips
- **What it does:** every clip gets a real camera move, such as a push in, pan, orbit, tracking or
  handheld for fights. Shots longer than one clip get a second clip that continues the motion, so the
  picture never freezes.
- **Button:** automatic. To choose a move yourself, open a shot, **Edit**, then **Camera move**.
- **Cost:** a camera move costs nothing extra. Longer clips add about 45% more clip time. You can turn
  them off under Settings, **Longer motion**.

## 6. Face check in group shots (new)
- **What it does:** when two or three people are in one picture or clip, each visible face is matched to
  its own character and must look like that character. If Ayane's face comes out wrong, the picture is
  made again by itself. Someone turned away is allowed.
- **Button:** none. It is automatic.
- **Cost:** nothing extra when the pictures are fine. A remade picture costs about 1 more minute.

## 7. Director (new)
- **What it does:** like a film director, it decides for every shot:
  - how close the camera is (wide, medium, close-up)
  - how the camera moves
  - how long a silent shot stays on screen
  - whether the shot starts with a cut or a short fade through black

  It uses simple film rules:
  - A new scene opens wide.
  - Someone talking gets a close-up.
  - Fights are medium shots with a handheld camera.
  - The same framing or move never shows three times in a row.

  Each row says why.
- **Button:** episode page, **🎬 Director** tab. Change anything, then press **Use these choices**. The
  one-click button uses the suggestions by itself the first time.
- **Cost:** free and instant. It runs on your PC, not the GPU.

## Whole-episode cost (Episode 1, about 80 shots, best picture quality)
| Clip setting | With longer clips | Without longer clips |
|---|---|---|
| Fast clips (480p) | about 6 hours, about $4.60 | about 5.5 hours, about $4.00 |
| Smart clips (480p) | about 11 hours, about $8.10 | about 8.5 hours, about $6.40 |

Shots 1 to 8 alone take about 40 minutes (about 50 cents). The Jobs panel always shows the real numbers.

## Test plan: one full episode
Each step says what to check before you go on.

1. **Update** (see below). Open the app, then Settings, and check that every new box is ticked.
2. **Faces:** Characters page. Check that each face is good and young Yuto and older Yuto look like the same
   man. Approve each face.
3. **Places:** Series page, Locations. Press Make picture for each place. Check that each room looks right
   and has no people in it.
4. **Director:** Episode 1, 🎬 Director tab. Read the rows. Change anything you dislike, then press Use these
   choices.
5. **Small test first:** set shots 1 to 8, then press **▶ Make everything**. Wait about 40 minutes. Check:
   - same faces in every shot
   - the room looks the same
   - the camera moves
   - a short fade where scene 2 starts
   - music under the voice
6. **Sound:** Music & sound tab. Play each scene's music. Change a mood and press Make if you want.
7. **Whole episode:** press **▶▶ Make the whole episode**. Leave it running. Watch the Jobs panel.
8. **Watch the result:** Videos & Shorts tab. Check the lip sync on talking shots, the subtitles and the
   dub languages.
9. Stop the pod when the Jobs panel is empty.

## Update steps (once)
1. In RunPod, grow the network volume to **160 GB**. The new models need about 30 GB more, and the pod
   downloads them by itself the first time.
2. Start the pod. In its Jupyter terminal, paste the same setup line as always (it takes a minute
   because everything is already installed). This gives the voice server the new model download feature:
   `curl -fsSL https://raw.githubusercontent.com/ankushnalewad96/anime_studio_with_UI/main/voice_server/setup_runpod.sh | bash`
3. On your PC, wait until the Jobs panel is empty. Then run, in the project folder:
   `git pull` and then `docker compose up -d --build`
