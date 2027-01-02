# Sampi interface guide

## Choose the player

Run `sampi` for the live sampler. Run `sampi --instrument` for a full
multisampled keyboard. Save your work before switching players. In
[Instrument mode](docs/INSTRUMENT_MODE.md) use Left and Right for sounds,
Up and Down for keyboard octaves, and Space to stop all notes.

## Start playing

Run `sampi`. On the default grid, **1–9** play pads and **0** changes pages.
Page two uses **1–7** for pads 10–16. **F1–F12** play pads 1–12 directly.
Press **Tab** for the menu, **H** for controls or **?** to find an action.
On page two, `[10] Key 1` means key **1** plays pad **10**. A small screen
uses `1/10` for the same mapping. In the default 3×3 layout, keys **8** and
**9** are inactive on page two, including in calculator mode. Custom
assignments such as **Play slot 9** still target the same pad on either page.

Each pad plays one sound by default. To [layer two samples](#layer-two-samples),
hold the mapped **Key Mode** button and press two pads. In the terminal,
play the first pad and press **Ctrl+K** to pick the second.

In **Interface → Pad layout**, Sampi lists columns first. Choose **3×4
(3 across)** for four rows with pad **1** at bottom left. Choose **4×3
(4 across)** for three rows with **1–4** along the bottom.

```text
3×4, page 1    3×4, page 2
 10 11 12        -  -  -
  7  8  9        -  -  -
  4  5  6       16  -  -
  1  2  3       13 14 15
```

On either layout, use **1–9** and **F10–F12** on page one. Tap **0** and
use **1–4** for pads **13–16**. Tap **0** again to return. The page switch
moves the highlight without triggering audio.

### Piano keyboard

Choose **Interface → Pad layout → Piano**. Set **Sample slots** to **Auto**
for the original 19 keys, or choose **19, 25, 32 or 37**. To map an entire
keyboard you can also choose the size and starting note in **Quick setup**.
Set **Pad 1 note** here to move the first key. **Auto** follows the Key
Mode root. At **A3** the fourth key plays middle C with default tuning.
In Korg, the upper row always plays chords. Each physical key keeps its
sample number. Pitch offsets leave the Piano display in place by default.
Turn on **Interface → Pad layout → Show transposed keys** if you prefer
the previous view. This leaves playback and key assignments alone.
The default C4 layout appears below.

```text
   02  04      07  09  11      14  16      19
 01  03  05  06  08  10  12  13  15  17  18
```

The three extra keys are `/`, `'` and `\` for pads 17, 18 and 19.
Press **Shift+quote** (`"`) for monitoring. Use **Shift+H** for the key map, **Shift+V** for Settings,
**Shift+L** for Loop and **Ctrl+E** for Sequencer in the terminal.
The desktop Loop shortcut is **Ctrl+L** or **Cmd+L**. Text entry, menus
and other layouts keep their regular controls.

For a melody, play a recorded sample, then use **Shift+C** in the terminal,
**K** on the desktop or a mapped **Key Mode** button. The keys now
play that sample in semitone steps. **0** changes octaves in Key Mode.
Note labels follow the root and transpose settings. Press the same Key
Mode control to exit.

#### Pirate Audio LCD

With 25, 32 or 37 keys the lower half starts at pad 1. Continue on the
upper half from the left. The terminal letter keys keep their original 19
shortcuts. Use a mapped keyboard or MIDI for higher pads.

![25, 32 and 37 keys on the Pirate LCD](docs/pirate-piano-expanded.png)

For a controller with 11 lower keys and 8 upper keys in groups of
1, 2, 3 and 2, set **Pad 1 note** to **A3**. Leave [Font size](#change-the-font-size)
on **Large** and open the **Pads** page.

![Pirate Audio LCD with 19 keys starting on A3. The first screen shows A/B blend, the second shows middle C and the third shows the four pitches of Cmaj7.](docs/pirate-piano.png)

The keyboard stays in place. These examples show optional **Per-pad A/B**.
When enabled, A and B have separate rows underneath the keyboard.
Filled letters show which sounds you're editing. When both sounds are
loaded, the percentages above the pads show their blend.

In Key Mode, the line above the keys shows the playable range at rest.
Play a note to see its name. For a chord, the border marks the input key
and the line lists up to four highlighted pitches, from low to high.
**+2** means two more keys are highlighted. The **Compact** size keeps
the original side-by-side labels.

### Performing with the Pirate LCD

![Nine simulated Pirate LCD screens showing the A/B grid, Piano, Layer balance, linked Attack, keypad navigation, volume adjustment, threshold wait, a take on B and input clipping.](docs/performing.png)

**Find a sound.** A pair such as **01+04** shows the two numbered pads playing
in Key Mode. With **Per-pad A/B** enabled, look for the two little
marks on each loaded pad. Left means A and right means B. Both can play
even when just one letter badge below the grid is filled. The filled
badge tells you which sound your next edit will change. On the Large
Piano screen, **B plays · Edit A** means a pad has audio on B and the
next recording will go to A. In Key Mode, the keys show notes instead.

**Compare two sounds.** Open **Layer balance**. A stays above B and each
wave has its own moving playhead. The percentages show the blend position.
At **50% / 50%** both sounds play at their saved levels. Use **+** to move
toward B and **−** to move toward A. For linked edits, **Wave B** means
the waveform belongs to B. The two values at the bottom tell you what
changed on A and B. The terminal also labels both percentages when space
allows.

**Use a controller.** The example uses arrows for Back and Open, with
**+ / −** to move. Follow the button names on your own screen. When
**Move** changes to **Adjust**, those keys change the value. Press the
key marked **Done** to return to browsing. If a confirmation appears,
check the destination layer before choosing the named action.

**Record a take.** The top row shows the layer when armed and the pad
once you choose it. With a trigger threshold, **WAIT** means Sampi is
listening. The white tick marks the level needed to start. Releasing a
held pad at this point cancels the take. During **REC** the upper bar
shows elapsed time and the lower bar shows the signal in dBFS.
If **CLIP** lights up, lower the input gain and try another take.
The prompt at the bottom follows the control that started recording.

## Read the grid

![Pirate LCD above each OLED. From left to right, the linked grid, two attack curves and an active envelope edit.](docs/display-controls.png)

The display examples use simulated inputs. On a two-sound pad, filled **A**
and **B** badges show the edit target. The line under the names shows the
blend. When both sides are linked, **Rec/file B** means the next recording
or file load still goes to B. The 16×2 display keeps the two-line message.

In the menu, browse to a row to see its current value alongside the
nearby settings. Open it to see **EDIT**. The bottom hint shows how to
adjust and finish. A mapped keypad shows its own buttons when it controls
the menu. Rotating the Pirate display also changes the button hints.

### Change the font size

Open **Hardware → External hardware → Display options → Font size**.
**Large** is the default on the Pirate Audio LCD, OLED and desktop.
Choose **Compact** for the original text size and more menu rows.
The change takes effect and saves as you adjust it inside Sampi. In
`sampi-config`, press **S** to save for the next launch. The setting
follows you across projects.

![Compact and Large on the same Display options page. The Pirate LCD shows six or five rows and the OLED shows four or three.](docs/display-font-size.png)

For SSH, change the font in your terminal app. The 16×2 character
display has a fixed font.

### Change the colors

**Hardware → External hardware → Display options → Color theme** starts with Studio. On 256-color
terminals the blue tile follows your active pad, the high-contrast control
in the strip is the one you can change, and amber marks Record settings.
Play, loop, clip and offline indicators also use text. Simpler terminals
fall back to basic colors or monochrome. Choose classic, bright or mono
to set the look explicitly.

**Hardware → External hardware → Display options → Screen accent** controls highlights in Studio,
the desktop and the Pirate Audio color display. Choose Mint, Amber, White
or Pink. Inside Sampi the choice saves and applies immediately. Monochrome screens
keep their existing contrast. Pad state colors and red recording warnings
are independent.

**Interface → Letter shortcuts** remaps the grid alphabet. Choosing a
command already assigned to a letter swaps the two. The help pages and
action search follow your bindings. Editor and menu controls stay fixed.
**Interface → Shortcuts** orders **Shortcuts** on the terminal
and physical screens. Set entries to zero to hide them. Smaller nonzero
numbers come first. The previous Sample settings order is preserved.

The header shows the project and save state. The last pad you play becomes the
active pad. The grid keeps loaded pads quiet until they play, loop or record.
At 80×24 the selected sound shows mode, level, pitch, duration and a waveform.
When both sounds are linked or you're setting their balance, the grid
shows A and B waveforms if three rows are free. Start and End keep the
single full-width view for accurate trimming. To see the extra information on each pad, select **Hardware → External hardware →
Display options → Grid view → detailed**. The large logo appears at 36 rows or more
when it fits. The color display shows loaded sample names on its grid.

Press **Ctrl+F** on the grid to switch to the live view. It keeps the pad
names, playing states, level meters and warnings visible with fewer hints.
Watch the live count of voices, pitches and CPU use. Wider terminals
show held keys and audio load. Two voices for one held key is normal
with two layers. Press **Ctrl+F** again to return to your previous layout.
On the LCD or OLED, choose **Hardware → External hardware → Screen pages → Default page →
Dashboard** for meters and playing notes. Set LCD view to **matrix**
if you previously selected the two-line text home screen.

Use **Left/Right** to browse the strip and **Up/Down** to adjust.
In the TUI, **+** works like **Up** and **−** works like **Down**.
For master volume, open **Tab → Settings → Shortcuts → Master volume** or
add **Master volume** to your strip.
Mouse-enabled terminals can also click the bracketed arrows. Turning on
**Per-pad A/B** adds **A**, **A+B** and **B** buttons above the strip. The buttons give way
to recording instructions and longer alerts on small screens.
The strip stays on the same row while you arm, record and finish.

| Strip | Default order |
|---|---|
| Pad | Level, Pitch, Start, End, Playback, Pan, Attack, Release, Mute, Menu |
| Loop | Pad controls followed by Loop, Free loop, Crossfade, Menu |
| Key | Level, Layer balance, Transpose, Key tune, Key voice, Glide, Key loop, Crossfade, Chord mode and its settings, Playback, Velocity, Attack, Release, Pan, Start, End, Mute, Menu |
| Record | Input, Input gain, Monitor level, Threshold, Menu |

On **Mute**, Up silences the selected pad and Down unmutes it.

The factory strip follows the active pad. Key Mode shows Glide for Mono or
Legato and Crossfade when Key loop is on. The record strip takes priority.
The Key strip adds missing controls to a custom pad order only while
needed. Turn on **Chord mode** to show the preset and its options.
The strip knob, arrows and Navigate keys all adjust the same control.

Choose **Interface → Control strip** to reorder the pad strip or bring back
more controls. Zero hides a setting. Existing custom orders are preserved.
Give **Master volume** a priority to add it to the strip. It starts hidden.
**Level** changes the selected pad. Tap **Master** up or down for 1% steps
across the project. Resetting a pad value leaves the master level alone.
Use **Attack** for fade-in and **Release** for fade-out on the current pad.
Play another pad while the envelope is visible to keep editing the same
control on that pad. A held adjustment stops when you change pads. In
Key Mode the notes keep the original instrument selected.

Open **Key Mode → Chord settings** and enable chords. In Korg with the
default scale, hold F♯ and press C♯. With **Chord retrigger → Whole chord**,
listen for E, G and B to restart in turn when **Pre-roll** is on. Choose
**New notes** to let those three pitches ring through the change.
Try **Extension retrigger → New notes**
to hear only the new tones attack when you press an Add button. With a
chord type button in Keys mode, **Chord release → Restore root** brings
back the single key you are holding.

![Pirate LCD showing chord retrigger, release and extension behaviour](docs/pirate-chord-buttons.png)

**Key Mode → Chord settings → Chord presets** opens the same browser as
**Settings → All settings → Sampler → Chord presets**. Save current captures MIDI edits
too. Use **Load now** to audition a preset or **Set as default** to make it
the startup choice. Under Timing, Pre-roll uses milliseconds or **Sync to
tempo**. Humanize has separate timing and variation.
**Attack** and **Release** start at **5 ms** on new pads. Saved values stay
as recorded and raw mode starts at 0. Tap **Up/Down** for 1 ms steps
through 10, 2 ms through 50, then 10 ms. **< / >** always steps by 1 ms.
Hold an arrow to cover the full range in a few seconds. Release it and
tap for precise adjustments. The first 11 positions
on **CC80** and **CC81** cover 0–10 ms. Use 0 for an immediate edge.
Use **L** for a live loop. **Playback** sets the pad’s saved behavior.
On **Menu**, press **Up** or type **+** to open the [main menu](#one-menu-across-screens).
**Enter** also works outside numpad mode. On a numpad the four **Navigate**
keys follow the same strip directly. Hold Left or Right to scroll faster,
one item at a time. The other pads keep playing.

Press **Navigate Up + Down** together to reset only the value you see.
Use **Home** over SSH or **CC92 + CC93** on one MIDI controller.
Resetting **Start** or **End** restores just that edge. Resetting **Pitch**
returns it to 0 st and plays the cut if the pitch changed.

On the Pirate Audio screen or OLED, navigating brings up the waveform and
the current control together. Dim sections fall outside the cut. The top
flags mark **Start** and **End**, the bottom flags mark pinned loop points
and the moving line shows playback. Adjust **Start** to play through to
**End**. Adjust **End** to hear just the tail.
The header shows how long the cut plays at the pad's current pitch.
The Start and End times still refer to the original recording.

**Waveform height is automatic.** The tallest peak in the visible part
between Start and End fills the preview. Trim off a loud hit and the
quieter part expands. Dimmed audio outside the cut keeps its original
scale. For recording level, use the input meter and **CLIP** warning.

Play a pad to return to the grid immediately. If the LCD only shows
**S A M P I** and two lines, press **A+B** on the Pirate Audio HAT.
For a permanent change, set **Hardware → External hardware → LCD display → LCD view** to
**matrix** and **Hardware → External hardware → Screen pages → Default page** to **Pads**.

| Selected control | What to look for |
|---|---|
| Level | The mark at 100% is the original level. |
| Pitch, Fine tune, Pan | The slider moves left or right from center. A pitch change replays the cut once. |
| Start, End | The dot marks the edge being edited. The bar shows the retained range. |
| Playback | The highlighted choice shows whether the pad plays once, gates or loops. |
| Attack, Release | The dot marks the fade you’re editing. Short fades magnify the first or last 20 or 100 ms below the full waveform. Longer fades show the whole cut. |

On the 16×2 LCD the top row shows a small scale, fade shape or highlighted
choice beside the pad number. When trimming, brackets mark the cut and a
vertical bar tracks playback. The bottom row keeps the exact value.

While recording, watch the live waveform and progress. The graphic displays
also show input level. When you finish, the new sample appears on the Record
strip. Play a pad to return to pad controls. The overlay clears after 1.5
seconds of inactivity, even when the underlying page is locked.

| Message | What to do |
|---|---|
| INPUT OFF | Press **O** to check the source or retry the input. |
| OUTPUT OFF | Check the speaker or DAC connection. Press **W** for details. |
| Reconnecting | Check the cable while Sampi retries. |
| PROJECT UNSAVED | Press **K** on the grid to save the current project. |

The compact grid fits 25×8. The meter line identifies the selected source
before you arm. **MIC** and **APPS** are separate inputs. **BT+APPS** also
routes phone audio. **MIC+APPS** and **MIC+APPS+BT** mix in the microphone.
A route label tells you which inputs you chose. Check **O** for receiver
status. With extra rows it shows the selected sample's
name, length, level and pitch. During a take that space shows elapsed time
and a progress bar. When there is room for a status line, recording
prompts and device faults take priority over routine notices. Trim, live
editing and audio warnings pause below **60×16**. Enlarge the terminal to
resume or press **Esc** to go back. Hidden edits and warning resets have no
effect. Playback continues. If you use a fixed resolution, **Ctrl+L** toggles
the temporary fit option.

## Record

**No audio input** appears if you press Record while the source is offline
or playback-only mode is active. The second line points to the source to
check. No take is armed. Once the source is back, press Record again.
You can still resample a writable project's output and record sequencer
notes while the microphone is disconnected.

| Controller | Start and finish a take |
|---|---|
| Terminal or SSH | Press **R**, press the pad key on the current page, then press **R** to finish. |
| Dedicated keypad or MIDI | Tap Record, hold the destination pad, then release that pad to finish. |
| Hands-free | Tap Record twice within 400 ms, tap a pad, then press the same Record control to finish. |

For example, to record pad 10 from page one of the default grid, press
**0** to change pages, press **R**, then **1**. Press **R** to finish.

Open **O** for the input screen. Move with **+ / −**, press **Right**
on **Source**, then use **+ / −** to preview a source. Press **Right**
to apply it or **Left** to cancel. Choose **Mic + Apps + BT** for all
three sources. To save that choice select **Mixed** in **Audio → Input**
and switch on **Include Bluetooth**. Choose **Monitor mode** and
**Monitor level** the same way. **Record only** stays silent until
capture actually starts. **Live** also monitors between takes. Use
headphones with a microphone. **Input gain** changes what you record.

The armed strip shows **ARMED** or **LATCH** until you give it a pad. **WAIT**
means the recorder is listening for the threshold. During capture, follow
the finish prompt on screen. The recording strip stays available after a
take until you play another pad. **P** listens, **K** saves the project and
**U** undoes. The grid follows your letter assignments.

To finish a take automatically, open **V → Sampler → Recording**. Set
**Trim dBFS** to **−42** and **Stop after silence ms** to **750**. These save
automatically. Each new sound restarts the wait. Initial quiet and pre-roll
do not start the timer. **0** disables automatic stopping. Timed takes,
resampling and raw recording keep their usual behavior.

Arming alone leaves the pad intact. To cancel before choosing a pad, wait
more than 400 ms and press Record again. Finish a take before changing projects.

If the input drops while replacing a sound, the original stays on its pad.
Use **O → V** to review the interrupted take. **P** previews or stops,
**K** twice accepts it and **D** twice discards it. **Esc** postpones the
decision. The library’s **Recovered** folder holds archived WAVs. If the
display says **Partial in RAM**, review the take before changing projects or
quitting. A previously empty pad keeps the partial sound directly.

Under **Tab → Record**, choose **Arm pad** for a normal take.
Under **Capture mix**, **Mix to empty pad** puts the sampler output on an empty pad.
**Record mix to WAV** captures the final stereo mix without occupying a pad.
On the display use **Menu → Record → Capture mix → Record mix to WAV**. Choose **Stop mix
WAV** or press the same mapped button to finish. Wait for **Mix WAV saved**.
Use **Settings → All settings → Storage → Mix recordings → Mix WAV folder** to change
`~/Sampi/Performances` for the next recording. The click and monitored
inputs are audible in the file. To use one button, assign **Record mix to
WAV** in **USB HID → Shared keymap → Learn by action**.

## Projects and samples

Press **K** on the grid or choose **Settings → All settings → Storage → Save project**.
Your project keeps the audio, pad controls, master volume, effects, chords,
Key Mode layers, tempo, sequencer, metronome, loop sync, mutes and solos.
Opening a project leaves the Pi's audio devices, drivers and mappings alone.
Existing bank ZIPs open directly and use your defaults for any new settings.

With project autosave on, repeated edits are grouped until you pause for
about one second. A long adjustment gets a checkpoint after ten seconds.
Finished takes skip that wait. **K** still saves immediately.

### Copy a whole instrument

For a pair of numbered pads, use [Save both layers](#save-a-slot-preset).
The following shortcuts copy a single pad with **Per-pad A/B** enabled.

1. Play a pad with two sounds. Open **Edit pad → Pad tools → Copy / paste → Copy both**.
2. Play the destination pad and choose **Edit pad → Pad tools → Copy / paste → Paste both**.
3. Use **U** to undo both sides in one step. If either destination is locked,
   both stay untouched.

You get the two recordings, trim points, levels, envelopes, tuning, blend
and pad-specific chord settings. The destination keeps its sequencer lane,
loop launch timing, MIDI mapping and project mix. The ordinary **Copy pad**
and **Paste pad** clipboard stays available for single sounds.

For physical shortcuts, use **MIDI & Controllers → USB HID → Shared keymap → Learn by action**.
Assign **Copy both** and **Paste both** to two keys. Hold the assigned key
and press the source or destination pad. They start unassigned. Over SSH
use the menu. For a permanent copy, use a slot preset.

### Save a slot preset

**Edit pad → Load sound → Pad presets → Save current** saves the full audio, pad controls and
current chord setup together. Choose a preset on another pad to load it.
Switching pads recalls the attached chords. Choose **Use project chords**
to remove that override. The project mix stays intact. The terminal pad
editor also has **Library → Slot presets**.

Choose **Edit pad → Load sound → Pad presets → Save both layers** on a
pair in Key Mode. This saves both recordings, settings, balance and chords.
Select the first destination pad, choose the preset, then **Load layers A**
and a second pad. Undo restores both sounds together. If you enable
**Per-pad A/B**, **Load A+B here** puts both sounds on a single pad.

Choose **Project → New project** on the display. Confirm the next free number
or cancel to stay in the current project. In the terminal, choose **G → + New
empty project** and type a name. Both interfaces also offer **Settings → All settings → Storage
→ New project**. A new project opens on pad 1 with every slot empty.

Open the terminal project browser with **G** and choose **Project actions**
or use these shortcuts. **Previous saves**, **Import USB WAVs** and **Delete
saved project** are also available there. Only inactive files can be deleted.

| Key | Result |
|---|---|
| **S** | Save changes to the current file. |
| **A** | Save under a new name and switch to that file. |
| **C** | Copy the current project, including unsaved edits. Keep playing the original. |
| **T** | Save a template or create a new project from one. The template stays separate. |

**C** and **T** leave the current project’s unsaved indicator intact. Press
**Enter** on a new copy to open it. When switching projects with unsaved edits,
choose Save and open, Discard and open, or Cancel. Standalone users can
choose **Project → Save / Save as → Save a copy** or **Project → Save / Save as → Templates**.

A project stores pad assignments and settings. The sample library stores individual
WAV files. Configure their locations under Storage. Editing an empty pad offers
recording, library loading, WAV import and available paste actions. On a
standalone empty-pad error, use X for the library or Y for Record, Paste and USB import. Choose
Storage → Install starter sounds in standalone configuration or run `sampi-kit`
to install optional starter projects and WAVs without replacing existing files.
The 16 Tape Cuts pads use Gate. Hold to play and release to stop. Use
`sampi-kit --copy "Tape Cuts"` to add the new defaults alongside an older project.

### Keep each recorded take

In **V → Storage → Sample library** turn on **Auto-save recordings**.
It starts off. Each finished take gets a separate WAV in the
**Recordings** category. The default folder is `~/Sampi/Samples/Recordings/`.
**WAV not saved** means you should save the sound manually before replacing
that pad. Project autosave is a separate setting for keeping pad assignments,
settings and edits. [See the recording guide](README.md#auto-save-recordings).

### Find a sound and hear it first

Open **E → L → Load sample from library**. The arrows preview up to two
seconds of each WAV. The same happens when you pause on a WAV on the Pi
display. Each preview stops playing samples, loops and the sequencer.
Turn off **System → Sample library → Auto-preview WAVs** to preview manually.
**F** adds or removes a favorite. **Tab** cycles through all sounds, favorites
and category folders. Use **P** to replay or **S** to stop. **Enter** loads
the whole file immediately onto the selected unlocked pad. **Esc** cancels.
The browser opens on the selected pad's WAV. A marker such as **[04]**
identifies that file even when you scroll away from it. If the pad has
no matching file, the browser uses the last successful load or paste.
Press **Sample library** again to exit, or play a pad or MIDI note to
stop the preview and return to the grid with that first note sounding.
If you load or paste a WAV while in **Key Mode**, the next key plays the
new sound at your current octave. This also works when you hold
**Sample library** and step through sounds with **+ / −**.

Save a sound as `Drums/Kick` to create `Drums/Kick.wav` in the sample
library. The browser reads one folder level. Favorites remember the path
inside the library. You can [move the library](README.md#back-up-and-move-your-library)
without losing stars. Moving an individual file changes its relative path. On the panel, open **Edit pad → Load sound → Sample library**. Choose **Filter files** to browse by category, or open a
file to preview it, load it or change its star.

### Launch a loop on the beat

Choose **Edit pad → Trim & loop → Loop launch**. **Now** is the default.
**Next beat** and **Next bar** wait for the next group of four or sixteen
steps on the running sequencer. The stopped transport plays immediately.
Both sounds of the pad share this setting. Save with **K**.

While waiting, the pad pulses and the grid shows a countdown. **Q01·14**
means pad 01 will start in 14 sixteenth-note steps. Tap it again to cancel.
Stopping the sequencer or opening another project clears pending launches.
Loop sync controls repeat length separately.

![Pirate LCD in Large and Compact. Loop launch, Record, Sequencer, Copy both, Project and System updates.](docs/pad-performance.png)

### Check the loop and prepare a live mix

- On the strip or in **Z**, moving **Start** plays the entire remaining
  clip once, up to the current **End**. Move **Start** again to restart
  from the new position. Moving **End** plays up to the last 250 ms.
  This also works on the numpad, panel and MIDI controllers. In **Z**,
  press **[** for a short preview of the start without moving the marker.

- **Start / End** on the control strip magnifies long clips around the
  cut. Use **< / >** on the strip or **, / .** in **Z** for a three-second
  close-up. **1:1** means one frame per column. On the panel, **Fine**
  keeps this detail visible as you adjust a cut. **Zoom** stays on the last
  marker you moved. The short bar locates the view in the full recording.
- A label such as **Sync · 941 ms rest** is the pause before the next
  grid repeat. Choose **E → Playback → Free loop** to repeat this pad
  continuously at the selected pitch. Save the choice with **K**.
- **Z → J** previews the seam only. It skips any grid rest and plays
  half a second across the loop join, including the
  pad’s pitch and crossfade. It uses the trim region until you pin a loop.
  Press **S** during the preview to stop just the preview. On the panel
  choose **Edit pad → Trim & loop → Wave editor → Hear join**, then **X** to play or **Y** to stop.
- A muted or solo-excluded pad leaves other pads in its choke group playing.
  Turn on **Sampler → Playback → Muted hits can choke other pads** to use
  silent hits as stop buttons.
- Inside the slot mixer (**:** then **Tab**), press **G**, then **1–4** to
  store or replace a combination of mutes and solos. Press **1–4** alone
  to recall it. **Z** clears the live switches. Playing loops keep their
  place. On the panel use **Edit pad → Playback → Mute & solo → Mute groups**.
- Press **K** on the grid to save the groups and the current mute and solo
  choices with the project. Grid digits still play pads.

### Play pads and keyboard at the same time

In **MIDI & Controllers → Keyboard/Pad Channel split**, turn **Enable split**
on. The pad channel starts at **10**. Choose a keyboard channel or keep **All
others**. With the default note map, hit pad 1 using note 48 on channel 10,
then play note 60 on channel 1. Hold that key, hit pad 2 and play another
key. The new key plays pad 2 while the held key finishes on pad 1.

Local pad hits also select the next sound. Look for the key marker on the
grid and check **MIDI activity** if the controller channels seem reversed.
The split is off by default. It leaves CC assignments and project files alone.

### Browse steps and fine-tune tempo

Hold **Tap tempo** on a controller. Press **Navigate Up** for the next step
or **Navigate Down** for the previous one. To play with **+** and **−**,
give **Tap tempo** its own key under **USB HID → Shared keymap → Learn by action**.
The usual **+ / −** pair works while holding that key. Learned directions
take priority. You can also hold **Tap tempo** on a controller and type
the directions in the TUI. Release it to use **+ / −** for tempo again
in the full sequencer editor.

Open **Settings → All settings → Interface → Sequencer keys → Tempo +/-** to switch
while you play. Sampi saves the choice for all projects.

- **Cursor only** is the default. Find a step to edit while the pattern keeps playing.
- **Preview hits** also plays a short preview of the step, even when stopped. Each press replaces the last preview. An empty step clears it. During a count-in or sample recording you can still move the cursor silently.
- **Jump playback** moves playback from the current step. Keep Tempo held to move from the last step you chose. Release and hold again to start from the moving playhead. With external MIDI, the jump waits for the next clock pulse. A recording count-in keeps its original timing.

In Jump playback mode, **CUED** marks where the next Play will start
while stopped. Stop or switch modes to clear it. On the main terminal
grid, **Esc** clears the cue and stops all audio.

The outlined step is the edit cursor.
The moving underline on the Pirate LCD or arrow on the OLED is playback.
Filled cells are hits on the active pad. A small dot on an unfilled
cell means other pads play there. The terminal uses **[ ]** for the cursor,
**X** for a hit and **+** for other pads. Open **Sequencer** to keep editing
there. On the panel, press **B** to toggle the hit. In the terminal press
**Enter**. Each pattern remembers its own cursor during the session.

Hold **Tap tempo** and press **Left** to slow down or **Right** to speed up
by 0.1 BPM per press. The first adjustment starts from 120
BPM if tempo is unset. Release Tap tempo when done. A normal tap still uses
the moment you pressed the key. Stop pad loops before changing tempo.

### Undo or clear a pattern

Hold **Tap tempo** and press **Undo** or **Undo latest** on the same
controller to undo one sequencer edit. Hold **Tap tempo** and press
**Sequencer undo** to clear every page of the selected pattern. One
sequencer undo brings it back. The clock keeps running.

To assign a single button, choose **USB HID → Shared keymap → Learn by action → Sequencer
clear**. For a terminal over SSH, assign a free key under **Interface →
Sequencer keys → Sequencer clear** and use it in the step editor.

### Play a chord in Key Mode

If you see **Cmaj7 · 2/4**, the current voice limit allows two of the
four requested pitches. A full A+B chord needs two voices per pitch.
Both layers stay together. The Compact LCD shows the count beside the
pad number. Try one octave or increase the voice limit under **Performance**
if the Pi has enough headroom.

Play several keys together. Sampi adjusts the level when the notes
would overload the mix. It restores the level smoothly as you let go.
You can still adjust **Level** to balance the sample against other pads.
Use **Attack** and **Release** to soften the start and end of each note.

Hold a chord on a keyboard or controller while moving **Clip start** or
**Clip end**. Each edit restarts the held pitches together at the new
boundaries, even after a short clip has ended. Released notes stay out of
the preview. Release every key to return to the usual single-sound cue.

Open **E → Key Mode** or the panel's **Edit pad → Key Mode** menu. Keep **Poly** for chords,
choose **Mono** to restart the sample on each key, or **Legato** to continue
through a slide. Try **Glide 80 ms** while overlapping notes. With **Key loop**
on, a held key repeats the pinned region or the current trim. The normal pad
loop stays off in Key Mode. A terminal without key-up events uses a second
tap to release. Press **K** on the grid to save these per-pad choices.

### Layer two samples

1. Hold the mapped **Key Mode** button and press two loaded pads, such
   as **01** and **04**. Release the button. **01+04** means your next
   note plays both. On the desktop, hold **K**.
2. With one sound already playing in Key Mode, hold the button and press
   just the second pad to add it. With both active, hold and choose just
   one pad to return to a single sound. Tap **Key Mode** to exit.
3. Use **Layer balance**, **Transpose A** and **Transpose B** on the
   strip. A is the first pad you chose and B is the second. Save the
   project to recall the pair, or [save both layers as a preset](#save-a-slot-preset).

On the display or terminal, play the first pad, then choose **Edit pad → Key Mode → Layer two pads**. Press **Right** on the second pad to play
them together or **Left** to cancel. **Ctrl+K** opens this picker over
SSH. Plain **K** on the terminal grid saves the project.

![Pirate LCD selecting pad 04 Bass C to layer with pad 01.](docs/two-pad-picker.png)
![Pirate LCD showing pad 01 Bell and pad 04 Bass C at 50:50 on the Key Mode strip.](docs/two-pad-blend.png)

In this example, **01** is the bell and **04** is the bass. At **50:50**
you hear both at their saved levels. Turn the blend down to bring out the
bell, or up to bring out the bass.

#### Optional per-pad A/B

Open **sampi-config → Sampler → Playback → Per-pad A/B**, turn it on,
save and restart Sampi. With the switch off, older projects play A at
its own level. B-only pads appear empty. Sampi keeps the B recordings,
their settings and your button mappings when you save. Re-enable the
switch and restart to play them again.

Each pad can hold A and B. Press **(** for A or **)** for B on the
terminal grid. On the display, choose **Edit pad → Pad tools → Pad sound → Layer A** or **Layer B**.
You can also learn two **Layer A** and **Layer B** keys under **USB HID**
or use MIDI **CC50** and **CC51**. The choice follows you from pad to pad.
Projects open on A.

Play pad 1, select B and record or load a WAV into pad 1. Play it again
to hear both sounds together. Switch sides while editing to compare the
waveforms and change each sound's settings. Mute and solo affect the
whole pad. In Key Mode, each note plays both sides too.

**Press Layer A and Layer B together** to edit both sounds. Release both
buttons and keep playing. Choose **Edit pad → Pad tools → Pad sound → Edit A+B** for the same action
in the menus. A tap on A or B returns to individual editing.

For a quick attack over a slow swell, set A to 5 ms and B to 140 ms.
**Attack** now shows **5/140 ms** when linked. Up moves both to **6/141 ms**.
Release works the same way. On the graphic displays the two lines show
the independent fades. To match both values, use the strip knob, CC80
(Attack) or CC81 (Release). Undo restores both sounds together.

Strip Start and End adjust each clip proportionally. File operations,
recording and the waveform editor use your last individual layer. The
link message shows which one. A project saves the edits and reopens on A.

**In Pad Mode**, hold **Layer B** and hit a pad to hear just B at its
own level. Release B to play both sounds again. B stays selected for edits.

**In Key Mode**, hold **Layer A** or **Layer B** and press a note to set
that side's transpose. With the default C4 root, **B + G4** sets a fifth
and **B + C4** resets it. The **>** marks the changed side. You hear the
pair on any notes you're holding, or a short preview at the root.

Use mapped buttons, momentary MIDI CC50/51 or the desktop **`(`** and
**`)`** keys. Over SSH, these characters select the edit side. Use the
Key Mode strip to change **Transpose A** and **Transpose B**.

#### Controls for either kind of pair

- **Layer balance** blends the sounds while you play. **50:50** leaves
  both levels unchanged. Each A+B pad keeps its balance. Only a temporary
  pair of separate pads resets its balance when you leave Key Mode.
  Tap **Up** toward B or **Down** toward A for one percentage point.
  Hold for faster changes. Use **`<`** and **`>`** in the terminal for
  tenths. A small display may label this control **Blend**.
- **Transpose A** and **Transpose B** tune the two pads separately.
  **Transpose both** moves them by the same amount, preserving the
  interval. For example, 0 and +7 become −2 and +5 after two taps Down.
  The display shows the sample being edited. The shared control shows
  both pitch markers. Hold Key Mode and use the arrows to shift the pair
  by semitones or octaves. Changing balance or tuning replays both
  layers at once. Hold keys to hear them again, or release them for a
  short replay of the last note or chord. The first preview uses the root.
- **Key loop** follows the selected A or B sound. For a temporary pair of
  separate pads, it controls both. **A only** or **B only** means the
  two pads have different settings.
- Under **Chord settings → Chord voices**, **Poly-chords** lets chords
  overlap and **Mono-chords** plays the newest chord. Korg white keys
  still play independently.
  Press Up to loop both or Down to turn both off. The terminal uses
  tap again to stop when it cannot read key releases.
- Save the project with **K** to keep both pads' tuning and loop settings.

In the terminal, play the first pad, press **Ctrl+K**, then choose the
second sound. **Esc** cancels. Plain **K** still saves the project.

### Read the note in Key Mode

Play a key. The active pad on the color LCD shows its note, and the OLED
shows it beside the grid. Check the first line on a character LCD, the
Key Mode row in the terminal or the desktop header. On a small terminal,
look in the top left.

MIDI **60** is **C4**. With the default root, **1** plays **C4**, **2**
plays **C#4** and **0** switches up an octave. The name follows Key Mode
transpose. It identifies the played key even if the recording is a drum
hit or the sample has its own tuning. When you hold a chord, the most
recent key takes priority. Release it in Gate mode to see the previous
held note.

### Transpose a pad in Key Mode

On the grid, hold **Key Mode** and tap a Navigate button. The defaults
are **/** on the numpad, **L2** on the gamepad, **K** on the desktop
and **CC20** on a momentary MIDI button in toggle mode.

- **Up / Down** raise or lower the pitch by one octave (CC93 / CC92).
- **Left / Right** lower or raise it by one semitone (CC90 / CC91).

For example, tap Up then Left while holding Key Mode to go up 11 semitones.
The range is −24 to +24 semitones. A tap on Key Mode alone toggles it.
Using an arrow keeps the current mode and playing notes unchanged. The new
offset applies to the next pitched note. **Save project** keeps it with the pad.

## Settings and controllers

Run `sampi-config`, or open configuration from Sampi. The categories group audio,
sampler, MIDI and controllers, hardware, interface, storage, connectivity, performance,
system and advanced options. An asterisk marks unsaved changes. Actions carry
a dot. Back returns to the previous menu and its selection.

**V** on the grid and **Settings → All settings** on the panel save
accepted changes. Press **Right** to open a value, **+ / −** to adjust,
then **Right** to keep it. Back also keeps live changes. In a terminal
choice list press **Q** to cancel. In a text field use **Ctrl+G**.
The separate `sampi-config` command keeps a draft. Press **S** to save
or back out of the top level and choose **Save and exit**.

On a Pi, enabling hardware checks its drivers first. **Review details**
shows what would change. Choose **Install and save**, or **Install + save**
on the display. Back cancels the installation. If the panel reports a
permission problem, repeat the change in `sampi-config` over SSH. Reboot the
Pi when requested. Use **Hardware → Check hardware support** to [check or
repair saved devices](README.md#add-hardware-after-installation).

| Label | Effect |
|---|---|
| Live | Saved and applied immediately inside Sampi |
| Restart | Saved now. Choose Later or restart when leaving settings |
| Next launch | Saved in the separate config tool |
| Session | Temporary monitoring in this session |
| System | Changes the Pi, including radio power |
| Project | Pad and effect edits belong to the project you save with **K** |

Audio recovery and live controller adjustments continue in the terminal’s
Projects, Pad Edit and FX dialogs. The open dialog keeps keyboard focus and
blocks background project changes.

On the grid press **M** and move a MIDI control. The editor displays its
number, value, channel, source and assignment. **F** jumps to the matching
row. **L** arms Learn, **Enter** saves and **Esc** discards the edits.
Triggers pause while the editor is open. If **Device map** appears, the
input uses a device override. This editor changes the global map. Use
**MIDI & Controllers → MIDI devices and profiles** to edit that device.

Use Audio → Audio setup → Guided first setup for audio, MIDI, numpad and display
choices, plus an optional starter-sound preview. Review the choices,
select **Apply choices** and press **S** to save. Bluetooth pairing and optional
starter-sound installation take effect immediately and persist if setup is
cancelled. Connect the display before testing it. Saving offers driver setup.

![Settings, Controllers, USB HID, Map keyboard, Shared keymap and Input options in Large and Compact](docs/settings-menu.png)

**Settings → Controllers → USB HID** is the direct route from the grid.
Use **Saved keyboards** to edit an existing device. **Shared keymap** is
for devices without their own controls. **Input options** contains setup,
isolation and menu access.

Start with **Check a key** if a button surprises you. Press it on the Pi's
keyboard. Sampi shows the key, device and assigned action without performing
it. **Device map** is the keyboard's own map. **Manual mapping** comes from
an older keypad assignment. **Shared keymap** is the common default and
**Piano layout** means the grid supplies a note automatically. **KP 1** is
the number pad. **Row 1** is the key above the letters.

![Checking Record without starting it, moving Navigate Left to P and reviewing both affected keys](docs/keyboard-mapping.png)

To **move** a shortcut, choose **Map keyboard → Map by action**, pick the
action, then press the new key. To **add another** shortcut, choose **Map
one key**, press the key, then choose its action. Open **Review changes**
to see what each key did before. **Undo last edit** reverses a whole move.
You can still use the original controls until you choose **Apply**.

To set up **one keyboard**, open **MIDI & Controllers → USB HID → Map keyboard
→ Quick setup**. Choose **Pad layout → Piano** to show **Starting note**.
Set **Sample slots** and the first note. Check the displayed range, such as
**A3 to A6** for 37 keys. These three settings are shared. Your bindings
belong to the keyboard that sends the first press.

Choose **Four arrows** and **Open menu** if this is your only controller.
**More actions** includes individual buttons and groups such as **Sequencer**.
Select **Start**, then tap one physical key per prompt. Slots come first,
followed by controls in selection order. To map **Esc**, press it on the
physical keyboard. Press it again during the pass to pause. Panel **B**,
**Esc** over SSH or 15 seconds of inactivity also pause without assigning
a key. On a rotated panel follow the button shown on screen. **Back**
from **Paused** continues capture. **Cancel setup** drops the current pass.
The first key locks the pass to that keyboard. A duplicate key or a press
on the wrong device leaves the current step waiting.

![Choosing a range, learning Escape for pad 1 and pausing to undo or skip](docs/keyboard-range.png)

If **Menu keys** appears in review, you can select it to fill any gaps in
the four directions and **Open menu**. This optional pass only accepts free
keys so the new pad bindings stay intact. Skip it for a pads-only controller.
If you are remapping the keyboard driving the menu and would lose navigation,
choose **Add menu keys** or **Apply anyway** to switch to a second controller.
Choose **Apply** to finish, or **Map more keys** to keep going. Apply saves live in
Settings. In `sampi-config` press **S** for the next launch.
See [Keyboard setup](README.md#set-up-one-keyboard).

Once a keyboard has its own assignments, Sampi ignores unassigned keys on
that device, including Piano shortcuts. Add **Four arrows** and **Open menu**
if you need to navigate from the same keyboard. **Remove mapping** clears
one key. **Clear mappings → Apply** removes the wizard map. The shared keys
return when no device assignments remain, including manual numpad mappings.
**Assigned keys** includes those older manual keys when the reader can
identify them. The hint says **Manual** or **Device**. **Quick setup** moves
relearned actions to the new keys on this device. Existing maps are left
alone until you apply an edit.

To change the **shared** slot map, choose **MIDI & Controllers → USB HID →
Shared keymap → Learn all sample slots**. Press one key per slot in order.
The count follows **Sample slots**, including a smaller keyboard connected
to a larger project. Pause the same way as Quick setup and choose **Review
now** to stop early. Select any row to redo it. **Apply** updates the shared
keys. In `sampi-config` press **S** to save. The running sampler saves
automatically.

For leftover keys open **MIDI & Controllers → USB HID → Shared keymap → Remove duplicates**.
Choose **One per action**, check the key to keep in each row, then choose
**Unassign** and confirm. Use **Keep all** on rows with intentional aliases.
This changes only the shared keypad map.

From the grid, hold **Copy pad + Paste pad + Undo** on one mapped keyboard
for three seconds to save and reboot the Pi. **Undo latest** also works.
Release any key during the countdown to cancel. All four **Navigate** keys
together still save and shut down.

Hold a modifier to see its available combinations. Key Mode shows pitch
steps, Tap tempo shows the selected step mode and fine adjustment, and Copy and Paste identify the pad
to press. The Pirate Audio Shift button shows the other HAT buttons.
Release the modifier to return to the strip or grid.

For compatible controllers, select a dedicated output in **MIDI &
Controllers → MIDI pad lights**. Choose Note or CC and set the LED values
for that device. See [MIDI pad lights](README.md#midi-pad-lights).

To map a single function, open **MIDI & Controllers → USB HID → Shared keymap → Learn by action**.
Select **Navigate Left**, for example, then press the numpad key within 15
seconds. **Replace** changes an occupied key. **Cancel** keeps its current
action. Learning moves the function to the new key and removes the previous
shared bindings for it. To keep several keys, assign them manually in
**USB HID → Shared keymap → Performance keys**. Pick a physical group such
as **Number pad** or **Letters**. The next screen groups actions by task.
**Play slots** stays on a fixed sample. **Page pads** follows the current
page. **Auto slot** is an automatic Piano shortcut. Press **S** to save
in `sampi-config` for the next launch. In-app Settings saves and applies
the new bindings immediately, including separate Left Ctrl and Left Shift
assignments.

**Copy pad** and **Paste pad** start unassigned. Learn both, then hold
**Copy pad** and tap the source pad. Hold **Paste pad** and tap the destination
on that same keypad. The copy includes audio, level and
pad settings. Paste is immediate and **Undo** restores the previous pad.
Turn on **Sampler → Playback → Confirm paste & duplicate** for a prompt.

Map **Sample library** and tap it to browse WAVs. To change a pad from the
grid, play the pad, hold **Sample library** and tap **Navigate Up (+)** for the
next WAV or **Navigate Down (−)** for the previous one. You hear up to two
seconds, and the full WAV replaces the pad. Hold the direction to keep
loading and auditioning WAVs in order. Release either button to stop on
the sound you hear. After 15 seconds, press the direction again to resume.
**Undo** restores the previous sound. A locked pad stays protected.

To keep a file on the clipboard, highlight a sound in the browser, press
**Copy pad**, then hold **Paste pad** and tap the destination pad. You can
also choose **Copy sound** inside a file or press **C** in the terminal
WAV browser. Copying leaves the project untouched until you paste.

In **USB HID → Shared keymap → Performance keys**, press **G** to learn the four Navigate keys.
The same keys control the strip and menus. In a menu use Up/Down to
browse, Right to open or confirm and Left to go back. Press **L** in
**Performance keys** to change one key or button from a controller on the Pi.

Use **USB HID → Shared keymap → Save keymap** to keep a named copy of your assignments.
On the HAT, **Save as Map 1** skips text entry. **Saved keymaps** lets
you load, replace or delete a copy. After loading, press **S** in
`sampi-config`. In-app Settings saves automatically and offers a restart
when needed. Pairing and isolation stay with the device.

**USB HID → Input options → Setup → Auto-connect local HIDs** follows plugged-in keyboards
and numpads in headless mode, on the desktop and in the terminal. The
SSH keyboard stays separate. Dedicated numpads are isolated automatically.
Ordinary keyboards stay shared unless you enable **Isolate mapped keys**
and forwarding is available. See [local input setup](README.md#where-to-plug-in-the-keypad)
for overrides and the standalone demo.

**Gamepad** under **MIDI & Controllers** has **T** to test a button and
**L** to remap it. Pair an [8BitDo SN30 Pro](README.md#8bitdo-sn30-pro-gamepad)
in `sampi-config` under **Connectivity → Pair device → Gamepad / 8BitDo**.
**B A Y X** play the current four samples. **L1** advances four slots.
**R1** arms recording. Use the D-pad on the strip, **Start** for the menu,
**B** to confirm and **A** to go back. `sampi-gamepad` shows button events
and assignments over SSH without starting another sampler.

**Connectivity → Bluetooth power** controls Bluetooth for the whole Pi.
Use SSH or a wired keyboard before saving **Off**. See the
[power and recovery instructions](README.md#bluetooth-power).
In `sampi-config`, **Connectivity → Bluetooth devices** lists paired devices and status
tools. Choose a device to reconnect, disconnect or forget it. **Pair device**
offers Phone or tablet, MIDI controller, Numpad, Gamepad / 8BitDo and Advertise MIDI. While
playing, **Settings → All settings → Connectivity → Devices** opens the live connection list.
Use **O** then **B** for phone pairing in the running terminal.

**System → Overview** shows the configured setup. Only numbered rows have
digit shortcuts. **0** opens Advanced settings from the root. Use the arrows
to reach later rows and **/** to search by setting.

## Choose or reset a sound card

Press **A** on the grid and choose **Output → Audio output**. Pick a device
by name to keep playback on that device, even with a speaker HAT installed.
If the device disappears, Sampi waits for it to reconnect.

Choose **Default** to follow **Hardware → External hardware → Speaker / DAC**. Select a speaker
board there to enable its driver at boot. Save and reboot if requested.
To check the Bonnet’s two channels, close Sampi and run `sampi-demo --stereo-test`.
See the [External hardware table](README.md#external-hardware-and-audio-output).

**Audio → Output → Link master to device** lets the master knob, MIDI and
`sampi-volume` control the active output's playback mixer. Save and restart
Sampi. Check **Audio status** for **Device** or **Software**. The switch
defaults to Off. A device change can affect other apps on the same card.
See [master volume setup](README.md#link-master-volume-to-the-sound-card).

To reinitialize one adapter, choose **Reset USB audio**, check the USB port
and choose **Reset and restart Sampi**. Cancel is selected initially. Finish any
recording first. If you have edits, Sampi offers to save the project. This
[reset](README.md#reset-one-usb-sound-card) keeps your device selection.

## Audio status

**IN RETRY** on the grid means your app or Bluetooth input is offline.
Keep playing. Sampi retries in the background without switching to the
microphone. Recording from the missing source becomes available again
when the input reconnects. In the terminal, press **O** and use **Enter**
on the **Source** row to retry now.

Choose Audio → Audio status in configuration for the current route, devices,
engine rate, buffer, monitoring, latency and warning counts. Auto appears beside
the device, rate or channel count Sampi actually opened. For a system default
or HDMI alias, Sampi also shows the underlying ALSA device when it can identify
it unambiguously. A separate `sampi-config` shows the last opened route above
the next launch settings. This snapshot never overrides your preferences.
Press W in Sampi
for the full warning report. Use Up/Down, Page Up/Page Down or Home/End to
scroll, Z to reset counters and V to save a report. Output underflows indicate
playback gaps. Input overflows indicate missing recorded audio. On the standalone
display, **Settings → Audio → Audio status** lists rate, buffer, input, monitoring,
loss counts, device names and reported latency. Menu position indicators show
where you are in longer lists. Actual latency and hardware behavior depend on the Pi,
audio devices and their drivers.

**GR 6dB** (or **GR6** on a small screen) means the sampler temporarily
reduced the loudest mix by about 6 dB. It appears for short peaks too.
The monitor joins the mix after FX and resampling, before the final
output level. Changing master volume leaves pad recordings unchanged. The
performance WAV includes master adjustments. If you see
**IN CLIP**, turn down the input gain. Output protection cannot undo clipped
input audio.

Check **Grid wait**, **Muted or solo excluded** and **Pad level zero** before
troubleshooting a silent pad. **Mix** and **Monitor** each show dropped frames
and frames filled with zeros. If a level meter moves but the speaker stays
quiet, check **Out**, master volume and **Hardware mixer**. The hardware
reading appears on supported ALSA devices without changing any levels.
**W → V** saves recent playback history and context around the latest incident.

The warning report also lists direct pad events that were rejected, suppressed
by mute or solo, sent to a zero-level pad, or used to stop a loop. Key Mode
voice steals are counted separately. These event totals are session-wide and
exclude sequencer-generated events. Z resets the warning measurements; it does
not reset the session event totals. None of these counters confirms that sound
reached the physical speakers.

In callback diagnostics, the deadline uses the frames actually delivered by the
audio driver. **late/wait** counts callbacks that exceeded that deadline while
the callback thread used less than 40% of the elapsed time as CPU. It indicates
waiting or descheduling, but it does not identify the cause.

## One menu across screens

Play a pad, then press **Tab** or **Ctrl+G** on the terminal grid, choose
**Menu** on the desktop, or hold **B** on a Pirate HAT with its default
mapping. A keypad tap on **Open menu** opens the same five choices.
Hold that mapped key for about half a second on the grid to go straight
to **Settings → Shortcuts**. Start navigating during the hold to stay
in the main menu. Your saved shortcut order still applies.

| Action | Navigate keys | Pirate buttons at 90° |
|---|---|---|
| Move or adjust the selected value | **+ / −** or **Up / Down** | **X / Y** |
| Open a page, enter EDIT, apply or choose | **Right** or terminal **Enter** | **B** |
| Finish a live edit or return one level | **Left** or **Back** | **A** |

The footer shows the buttons assigned to your controller. A chevron
marks a submenu. An amber **EDIT** heading means the next **+ / −**
changes the value. Finish the edit to keep the value, then go back
to the row you came from. A pending input source needs **Apply**.
On a confirmation list, move off **Cancel** to the named action and
press **Right**. Press **Left** to leave without confirming.

| Menu | What opens |
|---|---|
| **Edit pad 04** | The last pad you played, its name and the active layer if enabled. An empty pad offers **Record here**, **Load sound** and any available paste actions. |
| **Record** | Arm pad, Input & monitor, Take options, Capture mix |
| **Sequencer** | Play / stop, Record steps, Steps & patterns, Tempo & click |
| **Project** | Open project, Save / Save as, New project, Mixer & FX, Import / export |
| **Settings** | Shortcuts, Audio, Controllers, Connections, All settings |

Each page has a **Back** row. On a five-row screen, move up from the first
item to find it immediately. From the main menu, **Left** returns to the pads.

### Edit a sample with four keys

To soften the start of a sample, play its pad and open **Edit pad →
Playback → Envelope → Attack**. Press **+** to increase attack. Press **Left**
once to finish adjusting, then again to return to **Playback** with
**Envelope** selected.

![Pirate LCD at 240 × 240 per view. Large above Compact. The main menu, pad pages, Playback, an Attack edit, an empty pad and a recording confirmation.](docs/sample-menu.png)

| Under Edit pad | What you can do |
|---|---|
| Load sound | Open the sample library, load or save pad presets, browse USB files or record here |
| Trim & loop | Open the wave editor, adjust clip start and end, turn looping on or off and choose loop launch timing for looping pads |
| Playback | Set mode, pitch, velocity, envelope, level, pan, mute and solo |
| Key Mode | Layer two pads, set chords, edit voices and tuning, change layer balance for paired sounds and toggle Key loop |
| Pad tools | Choose or preview a pad, select A/B, copy or paste, lock the pad, review edits, run sample tools or slice a sound |

With **Per-pad A/B** enabled, open **Pad tools → Pad sound** to choose
**Layer A**, **Layer B** or **Edit A+B**. Linked edits can change both
sounds. **To B** means the next recording or single file still goes to B.
On an empty pad, **Load sound** includes **Pad sound**. If the selection
changes while you browse, check the new pad before confirming.

### Where the previous menus went

- **Shortcuts** moved to **Settings → Shortcuts**. Customize the order in
  **Interface → Shortcuts**. Choose **Lock pad** to prevent replacement,
  deletion or recording over that pad. Save the project to keep the lock.
- **Sound** moved to **Project → Mixer & FX**. Master volume and Chords sit
  above **Space & delay** and **Tone & dynamics**.
- **Connections** is under **Settings**. MIDI setup is under **Settings →
  Controllers → MIDI**. Open **Settings → All settings** for the complete
  preferences tree. Tools that need exclusive access explain how to run
  them in `sampi-config` with the sampler closed.
- The terminal shortcuts **E**, **G**, **Y**, **;** and **V** still open the
  pad editor, projects, effects, sequencer and settings. For the terminal
  strip list, press **?**, type **strip**, then press **Right**.
- At a terminal text prompt use **Down** to reach **Pick characters**.
  Choose a group and press **Right** on each character. **Left** returns
  to the groups. Choose **Apply text** to finish. You can also type a
  name and press **Enter**.

**Record → Take options → Take controls** groups gate threshold,
normalization, trigger, pre-roll and trim. **Save rec prefs** keeps
those defaults. **Capture mix** can record into an empty pad or a WAV.

Choose **Project → Save / Save as → Save a copy** for a named or automatic
copy. **Project → Import / export → Export ZIP** writes a numbered copy
beside the current project. Both keep the current project open. For a USB
kit save the project first, then choose **Import USB WAVs**. Use
`01.wav` through `16.wav`, `19.wav`, `25.wav`, `32.wav` or `37.wav` at the drive root or in `SAMPI`.
Choose the proposed new project name to load it and return to the grid.

**E** opens the **Pad editor** for pitch, playback and envelope settings.

From the grid, hold **Record** and tap **Sequencer play/stop** to start an
overdub. Release both, check for **SQ REC** and play your pads. This records
the notes and leaves the samples intact. The default MIDI pair is **CC64 +
CC96**. On a numpad, use **Enter** and a key mapped to **Sequencer play/stop**.

Use **Tab → Edit pad → Pad tools → Tools & slices → Sample tools** for **Auto chop**, **Find loop**,
**Detect pitch** and **Overdub loop**. Listen before committing an edit.
In **Detect pitch**, compare **Listen original** and **Hear fine**.
Choose **Tune cents only** to keep the recorded octave on pads and at
the Key Mode root. This replaces Fine tune and clears any sample root.
**Edit pad → Pad tools → Edit history** gives you **Undo latest** and **Redo latest**
across pad, mix and sequencer edits. See [Sample tools](README.md#sample-tools).

Inside the sequencer, select a hit and press **Tab** to change its chance,
ratchets, velocity, pitch and pan. Ratchets repeat the hit two to four
times within its step. Press **/** to arrange patterns, repeats and mute
groups into a song. On the panel, choose **Sequencer → Steps & patterns → Step settings** or
**Song arranger**. See [Probability, ratchets and songs](README.md#probability-ratchets-and-songs).

New projects start each pattern at **32 steps** across two pages. Existing
projects keep their saved lengths. Each pattern can hold **16, 32, 48 or
64 steps**. In the step editor, **.**
adds a bar and **,** shortens the pattern by one bar. Press **Page Down**
or **Page Up** to jump between bars, or keep moving with the arrow keys.
On standalone screens, scroll below the hits to **Length** and **Page**.
Shortening only hides the later steps. **K** saves the lengths with the project.

The red **●** in the top right of the Pirate LCD and desktop means the
sequencer is recording. The terminal uses the same dot, in red where
colours are available. It stays on when you open a menu. End the overdub
to clear the dot and keep playing. Recording a sample has its own indicator.

![Sequencer recording on the Pirate LCD grid, step page and menu](docs/pirate-seq-rec.png)

Inside the step editor press **R**, play **F1–F16**, then press **R** again
to listen to the loop. **U** removes the entire continuous pass, including
hits added across several loops. Stop and restart overdubbing between parts
to undo them separately. Manual step edits undo individually. **Ctrl+Y**
redoes a sequencer edit. For the same controls
on a MIDI device, start with **CC97** for recording, **CC96** for playback and
**CC24** for undo. **H** shows the current global assignments.
See [Step sequencer](README.md#step-sequencer) for remapping.

To record a chord, enable Key Mode on a pad and start a sequencer overdub.
Play several keys together and release them at different times. **Gate**
and **Key loop** keep individual note lengths, including sustain. The
editor shows how many notes are stored in the step. New paired notes
remember the A and B pitches you played even after you retune one layer.
Older single-pitch notes use the original relative tuning behavior. Pitch and velocity
edits apply to the chord. **U** restores the whole previous pass.

**K** saves the project on the terminal grid. Inside Projects, **S** saves the project
and **C** copies without switching. Sampi saves in-app settings automatically.
On the desktop **K** toggles Key Mode and **Ctrl+S** or **Cmd+S** saves the project.

| Task | Keyboard | Numpad action | HAT at default rotation |
| --- | --- | --- | --- |
| Move or adjust | Up / Down or + / − | Navigate Up / Down | X / Y |
| Open or apply | Right | Navigate Right | B |
| Confirm a prompt | Right or Enter | Navigate Right | B |
| Go back one level | Left or Esc | Navigate Left | A |

When headless Sampi shows **Audio offline**, press your **Navigate Right**
key to jump to **Settings** in the main menu. Press Right to open Settings,
then go to **Audio → Output → Audio output**. You can browse the strip with
Left while Sampi retries. A missing microphone alone leaves navigation unchanged.

The desktop also has four clickable controls. In the full terminal settings
editor, **+ / −** browses rows and **Left/Right** changes field values.
Typing a name or learning a key keeps the literal characters. **+ / −**
still zooms in the full wave editor. Held numpad arrows scroll through the
panel. Release before selecting a row.

### Check and install updates

Open **Settings → All settings → System → Update Sampi**. Use **Check current** or **Check dev**
to compare versions. Choose **Update current** to stay on this branch or
**Update dev** to install development. Finish any recording before confirming
**Save & update**. Restart immediately or return to **Update Sampi** later.
[Terminal instructions and recovery](README.md#update-from-system-settings)
cover installs that need a password.

### Change settings without SSH

1. Open the menu and choose **Settings → All settings**. On the terminal you can also press **V**. Use **/** inside the terminal editor to find a setting or jump to a command without running it.
2. Choose a category and page. Use Up/Down to browse and OK to edit. For numbers, Up adds and Down subtracts. Large ranges include step sizes, presets where useful and exact digit entry. Back keeps a changed value. On the 16×2 display the field name is above its value.
3. For text, open a letter, digit or symbol group. OK adds the selected character. Back returns to the keyboard. Press Back again or choose **Apply text** to save your entry. For device fields you can also select a detected name.
4. Keep a changed number or choice with **OK** (**B**) or **Back** (**A**). At the restart prompt, Back selects **Later** and keeps playback running. Choose **Restart now** to use the new settings. Unsaved project edits need separate confirmation.
5. If saving fails, fix the highlighted settings or use **Settings → All settings → Unsaved** to retry. **Revert unsaved** leaves previously saved changes intact.

For automatic audio, choose **Auto** in **Audio → Input → Input channels**
and **Audio → Output → Output channels**. Turn on **Advanced settings →
Audio engine → Auto sample rate**. The settings stay on Auto after a restart.
Check **Audio → Audio status** for the active rate and channel counts.

MIDI profiles and extra numpads are under **MIDI & Controllers**. A CC collision offers a swap. The Bluetooth power switch affects the whole Pi and can disconnect your controller. Use a wired control for this change. A permission error leaves the setting unchanged.

### Where to find controls while playing

| What you need | In Settings → All settings |
|---|---|
| Input, gain and monitoring | Audio → Input |
| Master volume | Audio → Output |
| Trigger, gate, normalization and trim | Sampler → Recording, also under Record → Take options → Record defaults |
| Last MIDI note, source and first pad note | MIDI & Controllers → MIDI activity |
| CC button behavior | MIDI & Controllers → MIDI input |
| Page order, default page, lock and follow | Hardware → External hardware → Screen pages |
| Brightness, dimming and sleep | Hardware → External hardware → Display power |
| Matrix mode, brightness, rotation and wiring | Hardware → External hardware → RGB matrix |
| LCD, Pirate and OLED setup, rotation and refresh rate | Hardware → External hardware → LCD display |
| Font size, grid view, theme and screen accent | Hardware → External hardware → Display options |
| Pirate button mode, tap, hold and combinations | Hardware → Buttons and GPIO → Pirate mappings |
| Fixed SSH window size | Interface → Terminal size |
| Layout and colors | Interface → Pad layout, Pad state colors or Loaded pad colors |
| Save or switch projects | Storage |
| Pair a phone or check its route | Connectivity → Pair phone or Bluetooth status |
| Connections, recovery, stop and shutdown | System |

For a temporary change, **Shortcuts** offers source and monitoring.
**Connectivity → Use Bluetooth input** only changes this session. On the
terminal grid **:** opens session adjustments. Press **Enter** on a row
to edit its default in Settings and **Back** to return. Tempo saves with
the project. Shutdown requires confirmation, a saved project and an idle recorder.

**System → Startup mode** applies separately after confirmation. It leaves this session running. Choose local tty1 login, a headless user service with lingering, or the normal console. Local automatic login is an OS setting. Use a terminal for calibration requiring exclusive access and any setup that needs a password.
