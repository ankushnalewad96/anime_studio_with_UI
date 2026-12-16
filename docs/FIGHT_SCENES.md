# Making great fight scenes

The anime fights people remember look good because of **planning and editing**, not just the
model: short shots, one clear move per shot, strong poses, impact, and fast cutting. Anime Studio
does the AI part; this guide shows how to write fight shots so it can do it well.

## What the rented GPU can and can't do

**Can do (Wan 2.2 14B on an RTX 4090):**
- About 5 seconds of motion per clip: a punch, a dodge, a kick, a sword swing, a fall.
- Keep the face and outfit from the start picture (made from the character's master picture).
- Move from a start pose to an end pose that you choose ("End pose"), so the hit lands where you want.
- Dramatic camera: push-in, orbit, tracking, low angle.

**Can't do well (yet):**
- A long fight in one clip. Each clip is about one move. Make the fight from many short shots.
- Two people trading many blows in one shot: limbs can merge or bend. Keep one action per shot.
- Exact choreography, like a real animation studio. Expect to make 2 or 3 tries for the best shots
  (click **Re-animate**; every try stays under **Edit**, where you pick the best one).
- Tiny details in very fast motion (fingers, weapon edges) can smear. Use close-ups for the hit.

**Cost:** one full-quality fight clip takes about 9 minutes on an RTX 4090, so roughly 5 to 10 cents.
A 30-shot fight with 2 tries each is about 9 GPU hours, roughly $3 to $6. Calm shots use the fast mode
(about 1.5 minutes each). Prices change; check RunPod's price before you start.

## Settings

1. Follow **Option C** in [SETUP.md](SETUP.md), and in step B download the 14B models
   (`--only video14`). Give the pod a **60 GB** volume.
2. In **Settings → Motion shots**, pick **Wan 2.2 14B smart** and tick **HD clips**. Fight shots get
   full quality; calm shots get a full-strength motion pass with a quick finish (about 4 times faster).
   "Full quality" does every shot the slow way. "Fast" makes much calmer motion.

## How a shot becomes a "fight shot"

A shot gets the red **fight** tag when its prompt or motion prompt has words like *punch, kick, strike,
sword, slash, dodge, block, attack, clash, impact*. You can also set it by hand in **Edit → Fight /
action shot**. Fight shots get:

- **Pictures:** an action add-on (dynamic mid-action pose, diagonal composition, motion blur, debris,
  rim light, correct hands).
- **Clips:** an action add-on (fast strikes with weight and follow-through, hair and clothes whipping,
  camera follows the action, same faces and outfits) plus a list of things to avoid (slow motion, stiff
  bodies, extra limbs, face changing).
- **Editing:** the clip plays up to 2× faster to fit the shot, so the fight feels snappy. Without an AI
  clip, the zoom/pan effect uses a **snap zoom** on the start pose and an **impact shake** on the end pose.

## The start and end pose trick (best quality)

In **Edit**, fill **End pose** with how the move ends. Picture A is made from the shot prompt (the start),
picture B from the end pose (same seed, so the same place and light). The 14B model then animates from
A to B. This gives you control over where the hit lands.

Example:

- **Prompt (start):** `Yuto, 18, in a dark rainy alley, pulling his right fist back, weight on his back
  foot, the thug in a leather jacket raising his arms too late, low angle, rain drops frozen in the air`
- **End pose:** `Yuto's right fist lands on the thug's jaw, the thug's head snaps sideways, sweat and rain
  spray from the impact, Yuto's body fully rotated into the punch, same alley, same rain, same lighting`
- **Motion prompt:** `Yuto lunges forward and throws a fast right hook that lands on the thug's jaw,
  impact, the camera pushes in fast and shakes on the hit`

In a production pack you can write the same thing under the shot:

```
End pose: Yuto's right fist lands on the thug's jaw, the thug's head snaps sideways ...
Action: yes
```

## Writing a fight: a recipe

Plan the fight as **beats**, then give each beat 2 to 4 short shots (1.5 to 3 seconds each).

| Beat | Shots that work |
|------|-----------------|
| Stand-off | Wide of both; close-up eyes; feet sliding on the ground |
| First attack | Attacker lunges (wide); fist or blade close-up; defender's eyes widen |
| Block or dodge | Forearm block with impact shake; slip under the punch, low angle |
| Counter | Fast hook with an **end pose**; the hit in close-up; opponent stumbles back |
| Exchange | Three quick shots of one move each, alternating angles |
| Finisher | Slow wind-up (one calm shot), then the fastest strike with an end pose |
| Aftermath | Wide, dust settling; breathing close-up; a line of dialogue |

**Rules that make it look professional:**
- **One move per shot.** "Throws a hook" is good; "throws a hook, ducks, kicks and spins" is not.
- **Say where things are.** Left/right, who faces whom, which hand. Keep it the same across shots
  (don't cross the 180° line).
- **Close-ups for hits, wides for movement.** Mix them.
- **Use the same location words** in every shot of the scene so the background stays the same.
- **Camera words the model understands:** *camera pushes in fast, orbits around them, tracks alongside,
  low angle looking up, handheld shake on impact, slow motion* (only for one dramatic moment).
- **Make 2 tries for the hero shots** (Re-animate) and pick the best under **Edit → Clips → Use**.
- **Add sound.** Whooshes and impacts sell the hit. Add them in CapCut or another editor after you
  export, or as music for now (sound effects in the app are a planned feature).

## Keeping characters the same

- Upload or generate a clean **master picture** per character (front, full body, plain background).
- Tick every character who is in the shot (**Edit → Characters**), so their master picture is used.
- Describe outfits the same way every time ("black school blazer, red tie"). Don't change clothes
  in the middle of a fight unless the story needs it.
- If a face changes in a clip, make the clip again or shorten the shot so it cuts before the change.
