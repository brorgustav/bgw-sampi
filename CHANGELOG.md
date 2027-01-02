# SAMPI — Changelog

Repository: [brorgustav/bgw-sampi](https://github.com/brorgustav/bgw-sampi)

## Unreleased on development

- **[Instrument mode](docs/INSTRUMENT_MODE.md)** runs separately with
  `sampi --instrument` or `sampi-instrument`. Play multisampled WAV
  folders and portable instruments with velocity layers, sustain, pitch bend,
  MIDI Program Change, local keyboards and the Pirate LCD. The regular
  sampler does no instrument scanning, preloading or streaming.

- **Sample library** keeps Key Mode active when you load, paste or step
  through WAVs. The next key plays the replacement at the current octave.
- **Whole chord** now restarts notes that are already sounding at their
  scheduled Pre-roll or Humanize times. Shared notes play up to the new
  attack, including in sequencer recordings. **New notes** keeps them ringing.
- Each keyboard keeps its own controls while another keyboard opens a menu.
  **Quick setup** moves relearned shortcuts off their old keys. The Pirate
  LCD and terminal now show the target keyboard, progress and next action.
  If you would lose menu access, Sampi offers to learn the missing keys.
- Hold **Sample library** and **Navigate Up** or **Navigate Down** to
  load and hear successive WAVs from the grid. Releasing either button
  stops repeats and cancels an unfinished automatic replacement.
- New projects start all four patterns at **32 steps**. A red dot follows
  sequencer recording across the Pirate LCD, terminal and desktop.
- The Piano grid now ignores pad and Korg pitch offsets by default. Turn
  on **Interface → Pad layout → Show transposed keys** for the previous view.
- **Sampler → Chords** adds controls for retriggering shared notes, releasing
  chords, changing held keys and adding or removing extensions. Older setups
  keep their behaviour. Losing a second controller used for an extension
  no longer cuts off a chord held on another controller.
- **USB HID → Check a key** identifies a button and its assignment source
  without playing or recording. **Map by action** moves a shortcut on one
  keyboard. **Map one key** can add another shortcut. **Review changes**
  shows both sides of a move and **Undo last edit** restores them together.
- Quick setup keeps slots, four arrows and Open menu together. **More
  actions** groups other controls by task. Shared keys are grouped by their
  physical location. Piano shortcuts show their automatic slot.
- Piano and the rectangular grids support up to 37 sample slots. Choose
  Auto, 19, 25, 32 or 37 under Interface → Pad layout → Sample slots. Existing
  projects retain their saved size until you use an extra slot.
- USB HID → Map keyboard → Quick setup can stage the layout, key count and
  Piano starting note alongside the keyboard map. Pressing physical Esc
  assigns the key. Pressing it again during the pass pauses for corrections.
  SSH Escape and panel B pause without taking a key. Failed saves keep the draft.
  The optional Menu keys pass adds missing directions and Open menu using free keys.
- Longer keyboards fit the LCD in two sections. Project storage, sequencer,
  MIDI feedback, USB WAV imports and keyboard learning follow the new sizes.
- The Pirate LCD and terminal share five main choices. **Edit pad** follows
  your last pad, **Record** groups recording and monitoring, **Sequencer**
  includes transport, **Project** includes Mixer & FX, and **Settings**
  contains Shortcuts, Audio, Controllers, Connections and All settings.
  Hold a mapped **Open menu** key on the grid for Shortcuts.
- Use the four Navigate keys to move, adjust, back out and confirm. Terminal
  Enter also selects. Confirmation lists start on Cancel. The terminal input
  screen, MIDI assignments, project browser and text prompts support the
  same four directions. **Pick characters** works without a typing keyboard.
- **USB HID** groups Map keyboard, Saved keyboards, Shared keymap,
  Input options and Check a key. Existing device maps, shared bindings and shortcut ranks
  carry over. See the [LCD guide](UI_GUIDE.md#one-menu-across-screens).

- A custom USB or Bluetooth keyboard now uses only its assigned keys.
  Include navigation and menu keys when setting up a standalone controller.
  Removing the last device assignment restores the shared map.
- **MIDI & Controllers → USB HID** is the new name for the Numpad menu.
  Existing USB and Bluetooth keyboard assignments carry over.
- **Map keyboard** under **MIDI & Controllers → USB HID** lets you
  choose actions first and press all the keys in a row. Apply once, or
  use **Map one key** for a single change. USB and Bluetooth keyboards
  keep their own overrides through reconnects. Changes apply live in Sampi.
- **Two-pad Key Mode is the default again.** Hold Key Mode and pick two
  loaded pads, or use **Edit pad → Key Mode → Layer two pads** on the LCD or
  terminal. **Ctrl+K** opens the same picker in the terminal. The pair
  keeps separate tuning, blend and two-pad presets.
- **Per-pad A/B** is optional under **Sampler → Playback** in
  `sampi-config`. Restart Sampi to switch. Existing B recordings, settings
  and mappings survive saves while disabled. B-only pads appear empty
  until the feature is enabled again.
- **Controller scans and project saves** use less CPU during playback.
  Unchanged HID devices skip repeated path walks and key mapping work.
  Saving streams the same WAV format to the project in 128 KiB chunks.
  New headless output warnings identify the flag and include the previous
  callback's timing and metered output level when available.
- **Sample library** skips hidden menu labels when stepping through sounds
  with Library and +/−. Matching mono PCM16 WAVs load without resampling
  or a trip through floating point.

- **Pirate speaker** follows the opened output. Using an Adafruit Bonnet
  with the Pirate LCD keeps its buttons and screen working and holds the
  Pirate amplifier muted. Speaker setup can add a backed-up boot mute.
  Audio status shows the live state or a GPIO conflict.

- **Auto buffer calibration** can learn from a working output while the
  saved mic is disconnected, including in Mix mode. Repeated, spaced-out
  output gaps can also raise the buffer one step on the next matching launch.
  Manual block sizes stay fixed.

- **Copy both** and **Paste both** move two sounds, their settings, blend and pad-specific chords in one step. A lock on either destination protects both. Undo restores the pair. Assign physical keys in Learn by action if you want shortcuts.
- **Edit → Playback → Loop launch** offers Now, Next beat and Next bar per pad. The grid shows a countdown. Press again to cancel. A stopped clock starts loops immediately. [See the Pirate LCD screens](UI_GUIDE.md#launch-a-loop-on-the-beat).
- The sequencer remembers both pitches of new layered Key Mode recordings. Projects with just one recorded pitch retain the previous relative tuning behavior. Strummed chords reopen correctly in projects with B sounds.
- The chord display shows how many pitches fit when a layered chord reaches the polyphony limit. Paste, duplicate and edit history identify the affected pad and layer.
- WAVs loaded from the library follow the recording Gate threshold. The project autosave groups repeated edits and prioritizes completed takes.
- Project switches clear stale playback counters before the next audio warning. A missing app or Bluetooth input at startup now leaves the sampler playable while it retries.
- **Settings → System → Update Sampi** can check or install the current branch or development. Live updates save the project before installation and ask separately about restarting Sampi.
- **Edit** now opens eight short groups on the LCD and with Right in the TUI. Back restores the previous row. The heading identifies the pad and edit layer. Linked attack and release show separate A and B values. [See the Large and Compact screens](UI_GUIDE.md#edit-a-sample-with-four-keys).
- **Record** groups take options and keeps the meter visible during temporary status messages. **Sound** groups effects by task. **Projects** can import numbered WAVs from a mounted USB drive via four buttons. The full terminal editors remain available through Enter.

- Configuration groups Bluetooth and Wi-Fi under **Connectivity**. The sampler's Connections page uses the same actions and also offers MIDI input settings.

- The main menu shows **Shortcuts** for the saved Sample settings list and **Edit 01 A+B** for the current pad and layer. **Sound** groups master volume, chords and effects. **Connections** brings Bluetooth, MIDI input and Wi-Fi together. LCD and terminal use the same screens.

- The Pirate LCD now shows loaded A/B sides, separate waveforms on **Layer balance**, and two labeled values for linked edits. The recording page shows the destination, trigger level, time left and clipping. Menu prompts follow the controller. [See the nine screens](UI_GUIDE.md#performing-with-the-pirate-lcd).
- The terminal labels both blend percentages and shows loaded sides on tall Piano keys. A B-only key now tracks its own playback progress.

- In the TUI, **+ / −** now work like **Up / Down** on the strip and in menus. **Right** opens the same submenu as the LCD and **Left** returns one level. Use **Enter** for confirmations and full terminal editors. Master volume is under **Tab → Sample settings**.

- On the Pirate Audio LCD, **Piano** with **Large** text stacks the A and B names below the keys. The line above shows the pad's blend or the highlighted pitches in Key Mode. [See the LCD preview](UI_GUIDE.md#pirate-audio-lcd).

- The Pirate LCD, OLED and desktop now use larger text by default. Choose **Hardware → External hardware → Display options → Font size → Compact** for the original size. Changes made inside Sampi take effect immediately and persist across projects. [Compare the sizes](UI_GUIDE.md#change-the-font-size).

- The LCD and OLED keep the pad grid visible when switching A/B layers. Menus show neighboring values, an **EDIT** indicator and button hints for the active keypad or rotated HAT. The terminal adds clickable layer and arrow controls and a paired waveform view. See the [display examples](UI_GUIDE.md#read-the-grid).

- Hold **Tap tempo** and press **+ / −** or **Navigate Up / Down** to browse the edit cursor while playback continues. Switch **Interface → Sequencer keys → Tempo +/-** between **Cursor only** (default), **Preview hits** and **Jump playback**. The display shows the active mode, selected step and moving playhead. **Tap tempo + Left / Right** adjusts tempo by 0.1 BPM.

- Press both layer buttons together or choose **Pad → Edit A+B** to link sound settings. Tap A or B to edit it individually. The strip shows independent Attack and Release values in A/B order. Graphic displays show both envelope curves. A linked edit takes one Undo, and recording and file operations stay on the last individual side.

- In Key Mode, hold **Layer A** or **Layer B** and play a note to set that layer's transpose. Press the root to reset. The display marks the changed pitch and you hear the pair at its saved blend. Undo and blend previews replace the tuning preview.

- In Pad Mode, hold **Layer B** and hit a pad to audition B at its own level. The next hit after release uses the saved mix.

- A/B blend now moves one percentage point per tap. Hold to sweep faster or use `<` and `>` in the terminal for tenths. The MIDI strip knob uses all 128 positions with 50:50 at value 64. Projects and two-layer presets keep the finer values.

- Every pad now holds two independent sounds. A and B choose which sound to edit, load or record across all pads. Pads and Key Mode play both together. The waveform follows the side, and each pad keeps its own balance. Use **(** and **)**, learn two controller buttons or assign GPIO switches. MIDI defaults to CC50 and CC51.

- Use **Save both layers** on a pad and **Load A+B here** to recall an instrument on one pad. Existing projects open on A. Projects using B require an updated build.

- Playing notes no longer interrupts a held value adjustment. Master volume continues across pad changes. Pad edits remain tied to their original sound.

- Hold **Tap tempo** and press **Undo** to undo a sequencer edit, or press **Sequencer undo** while holding tempo to clear the selected pattern. **Sequencer clear** can also have its own key. One sequencer undo restores all pages.

- Held strip arrows accelerate. Attack, Release and Glide cover their full range in a few seconds. Tap for fine steps. Left and Right still visit every control.

- **Pad → Slot presets → Save both layers** stores a Key Mode pair in one file. Load it onto two pads in any project. Undo restores both pads and the previous selection together.

- **Chord voices** now shows **Poly-chords** or **Mono-chords** in settings and on the strip. Existing presets and CC47 keep their meaning.

- Transpose A, B or both to audition the pair in tune. Transpose and Layer balance replay held notes first, then the last note or chord when no keys are down. Before the first note they play the root.

- While playing one sound in Key Mode, hold **Key Mode** and press a different pad to layer it with the current sound. Picking two pads still selects a new pair.

- Piano uses shorter keys on the Pirate Audio LCD, OLED, desktop and full terminal grid. All 19 pads keep their notes and staggered positions.

- Korg starts with both white and black keys at 0 semitones. Existing saved offsets remain adjustable in Chord settings.

- **Pad → Sample tools → Detect pitch** offers **Hear fine** and **Tune cents only**. Correct detuning by up to 50 cents while keeping the sample in its recorded octave. This edit is optional and undoable.

- Hold **Sample library** on the grid and tap **Navigate Up (+)** or **Navigate Down (−)** to load the next or previous WAV onto the current pad and hear it. Tap the button alone to browse. **Undo** restores the previous pad.

- Projects recall the master level, effect chain, tempo, sequencer, metronome, loop sync, mute and solo, Key Mode layers, layer balance and Chord Mode. The same ZIPs still open. Audio devices, controller assignments and system settings stay local.

- Pressing Record with no input shows a short error and a source-specific hint on the sampler display. It clears on reconnection. Keypad, terminal, GPIO and MIDI controls share the same feedback.

- Slot presets move a single pad, its full audio and Chord Mode between projects. Load them from the Pad menu and undo a replacement like a paste.

- Save named Chord Mode presets, try eight factory sounds and choose a global default from the strip or Settings. Existing MIDI play mode assignments still work.

- Attack and Release remain visible when playing. Play another pad to adjust its own envelope. Key Mode notes keep the current instrument selected.
- Simultaneous hits preserve the attack ramp under gain reduction. A new keyboard voice keeps the existing mix level, and replacing a held voice at the polyphony limit uses the short retrigger transition.

- Chord Pre-roll follows the bank tempo with straight and triplet divisions. Humanize has independent timing, a 3 ms starting gap and 2 ms variation. Existing percentage settings convert on load.

- The same keypad can navigate and play Key Mode notes while a menu is open. The terminal and desktop keep the menu cursor in place during auditions.

- The Pi display and terminal open the library at the selected pad's WAV and mark it with the pad number. Play a note to return to the grid or tap **Sample library** again to close it. Previews last up to two seconds and stop playing samples and the sequencer. Turn off automatic playback in **System → Sample library**.

- **Layer balance** previews the pair only when its value changes. Browsing the strip leaves held notes and chords playing uninterrupted. The preview adds no sequencer steps and ends automatically with Key loop on.

- **USB HID → Learn by action** moves the chosen action to one key. Learning the same key removes duplicates. Piano HID shortcuts yield to custom pad bindings.

- Headless startup follows saved loop sync and MIDI settings. Setup backs up and replaces the two old generated overrides. System now lists explicit launch options.

- **System → Restart Sampi** now works without pending edits. Choose a clean restart or reset one USB sound card between shutdown and relaunch. The panel does not need a terminal prompt.

- Added **System → Wi-Fi** to the terminal and small displays. Join saved, scanned or hidden networks through NetworkManager with an explicit switch warning and masked password entry.

- Hold all four mapped directions on one keyboard for three seconds to save and shut down from the grid. The displays count down and show cancellations. Added confirmed **System → Reboot Pi** in both settings interfaces.

- `sampi-update dev` survives SSH disconnects using a local job. Reconnect with `sampi-update --status` or `sampi-update --follow`.

- Group LCD, OLED, RGB and display settings under **Hardware → External hardware**. The Pirate button mode now sits with the gestures under **Hardware → Buttons and GPIO → Pirate mappings**.

- Hold Copy pad, Paste pad and Undo together for three seconds on one keyboard to save the bank and reboot the Pi. Release any key during the countdown to cancel.

- Add Roll, Humanize and optional timed releases to Chord settings.
  Sequencer playback preserves the timing with the generator disabled.
  Piano lights follow each attack.

- Open **Chord settings** on the Key Mode strip for the full set of
  session controls. Korg is the initial preset, with separate white
  and black key transpose. Chords still start disabled by default.

- Keep fast Korg melody and chord taps audible on hardware keyboards.
  Releasing a second chord restores the missing notes of a held chord
  when layers or extensions filled the voice limit.

- Hit a looping pad to stop it, then hit it again to restart. Temporary
  loops remember this state without changing the saved playback mode.
- Changing pad Level previews the sound, including held Key Mode notes.

- Choose a destination before opening the sample library. Paste
  loads the highlighted WAV immediately and returns to the grid. Library Load
  also skips confirmation. Locks, Undo and the pad clipboard still work.

- Stabilize the level of sustained Key Mode chords and layered sounds.
  A single remaining key returns to normal gain at the usual speed.

- Play notes while adjusting Attack or Release in Key Mode, including
  from the keypad you use to navigate the standalone Pad menu.

- Choose **Interface → Pad layout → Piano → Pad 1 note** to set the first
  local key, including A3. The lower and upper rows follow the selected
  note in Korg. Auto keeps your current Key Mode root and MIDI mappings.

- In Key Mode, combine two sounds and adjust **Layer balance**,
  **Transpose A**, **Transpose B** or **Transpose both**. The strip also
  includes **Chord mode**. **Key loop** repeats both layers while held,
  including short sounds that ended before you turned it on.
- Open **Pad → Sample tools** to chop at attacks, audition loop points,
  set the detected root or overdub one loop. **Pad → Edit history** can
  undo and redo bank, mixer and sequencer edits in order.
- In the sequencer, set step probability and ratchets, then arrange
  patterns and mute groups as a song.
- **Ctrl+F** and the **Dashboard** screen page show voices, notes and
  load. Hold a modifier to see its shortcuts. Configure optional
  **MIDI pad lights** and review **USB HID → Remove duplicates** under
  **MIDI & Controllers**.

- Choose **MIDI & Controllers → USB HID → Learn all sample slots**. Press
  one key per slot, correct any mistakes and apply the map once. Press
  **Esc** or panel **B** for Skip, Undo or Review now.
- Piano has 19 slots from C through the next F♯. Existing banks start with
  three extra empty pads. Using those pads saves a 19-file bank. The
  extended MIDI defaults play notes 48–66 and loop notes 67–85. The
  original 16-slot ranges still apply to standard banks outside Piano.

- Turn on **Pad → Chords** for one-finger chords from BGWxChords in Key Mode
  and on the keyboard side of a MIDI split. Choose from 17 scales and five
  presets. Use MIDI or a mapped keypad to change chords while playing.
  The generator defaults to off. Try `sampi --key-mode 1 --chords` on a
  bank with a pitched sample in slot 1.

- Hold **Copy pad** or **Paste pad** and tap a pad on the same controller.
  The tap edits that slot silently. Over SSH, use **Tab → Pad** for clipboard
  actions. A highlighted WAV still copies with one press in the library.

- Use **Navigate Up/Down** to start and stop **Loop** without jumping to Level.
  A custom Loop position controls **Key loop** in Key Mode. Turning it on
  replays held notes. The display also explains blocked edits on a numpad.

- Choose 16, 32, 48 or 64 steps per pattern. Use **,** and **.** for
  length and **Page Up/Down** to browse bars, or **Length** and **Page**
  on the standalone display. Shortening a pattern keeps later steps.

- Hold **Key Mode** and press two pads to layer them. **Ctrl+K** pairs
  the selected pad with a second sound in the terminal. Sequencer overdubs
  include both pads and their individual gate lengths.

- **Mute** is on the default pad, loop and Key Mode strips. Up mutes the
  pad and Down unmutes it. Custom strip orders stay unchanged.

- **Record → Record mix to WAV** now works on standalone displays and
  assignable buttons. Choose **Storage → Mix recordings** to change the
  destination. Finishing the file runs in the background.

- In Key Mode, editing clip length replays the notes you are holding
  without adding sequencer hits. Release the keys for normal edge previews.

- USB and Bluetooth keyboard chords recover a missed key release after two
  checks of the physical key state. Notes still held keep playing.

- Hold **Key Mode** and tap **Up/Down** to transpose the current pad by
  octaves or **Left/Right** by semitones. Tap Key Mode alone to toggle it.

- Choose **Interface → Pad layout → Piano** to see all 16 pads at once.
  The staggered rows show pad numbers in the regular grid colors. Find
  the keyboard map in **Shift+H**. In Key Mode, press
  **0** to change octave. Use **Shift+L** for Loop and **Ctrl+E** for
  Sequencer in the terminal. Use **Ctrl+L** or **Cmd+L** for desktop Loop.

- **Navigate Right** opens the menu at **Settings** on the headless
  **Audio offline** screen. Retrying audio leaves active controls visible.

- Assign **Copy pad** and **Paste pad** to spare keys under **USB HID →
  Learn by action**. **Sample library** opens the WAV list. Copy from
  the list or preview to the pads. Paste and Duplicate are immediate by
  default. Enable confirmation in **Sampler → Playback** if needed.

- **MIDI & Controllers → USB HID → Learn by action** lets you choose a
  function, then press the key to assign it. The terminal and standalone
  menus show existing bindings and ask before replacing an occupied key.
  In-app bindings now work immediately, including Left Ctrl and Left Shift.
  Checking unused HID buttons during Learn keeps the controller count stable.

- Choose **Interface → Pad layout → 3×4 (3 across)** for four rows of pads
  starting at bottom left. Press **0** to reach pads 13–16. The four-across
  layout remains available as **4×3**.

- **MIDI & Controllers → Keyboard/Pad Channel split** lets the pad channel
  (10 by default) play samples and the keyboard play the last pad at different
  pitches. Use one keyboard channel or all the others. The split starts off.

- **Banks → New bank** on the display suggests the next unused number.
  **Storage → New bank** also works in live Settings and `sampi-config`.
  New banks have 16 empty pads. Sampi asks before leaving unsaved edits.

- Loading a bank returns to the pad grid and releases keypad navigation
  immediately. A failed load keeps the current bank open, including when
  **Storage → Next bank** encounters a damaged ZIP.

- Back and Later now dismiss the restart prompt across the LCD and terminal
  until another restart-only edit. Use **System → Restart Sampi** to apply
  deferred settings at any time.

- Switching speaker boards with `sampi-audio` now checks the Pi driver before
  saving. **Hardware → Speaker setup** can repair the selected board. The LCD,
  TUI and diagnostics distinguish missing setup from a pending Pi reboot.

- **Hardware → External hardware** replaces Audio device priority. Install a
  board for boot and select playback independently in **Audio → Output →
  Audio output**. A named output overrides the board and waits for reconnect.
  **Default** follows the hardware choice. Existing settings stay compatible.

- **Audio → Output → Link master to device** optionally follows Sampi's
  master control with the active ALSA playback mixer. Audio status shows
  the chosen mixer or software fallback. The link starts off.

- Saving a new device in `sampi-config`, **V** or the standalone Settings menu
  offers to install missing hardware support. Check an existing setup with
  `sampi-config --check-hardware` or review repairs with `sampi-config --install-hardware`.

- Added the stereo Adafruit Speaker Bonnet profile and installer option
  `--adafruit-bonnet`. Explicit speaker setup can switch a Sampi-managed
  DAC block after a backup. Check left and right with `sampi-demo --stereo-test`.
- Hardware setup and preview can start before NumPy is installed.

- New Tape Cuts banks use Gate on every pad. Run `sampi-kit --copy "Tape Cuts"`
  for a fresh version alongside an existing bank.

- Numpad navigation checks the held key before repeating. Dropped input
  packets clear pending holds. Continuous navigation stops after 15 seconds
  even if a controller still reports a press. Release and press again to resume.

- Play and record on all 16 slots from an [8BitDo SN30 Pro](README.md#8bitdo-sn30-pro-gamepad)
  or a standard Linux gamepad. Pair in Bluetooth, edit assignments in
  **MIDI & Controllers → Gamepad**, or check the controller with `sampi-gamepad`.

- Choose a USB sound card by port in **Audio → Reset USB audio** or run
  `sampi-audio-reset`. Use `--list` to check which adapters are present and busy.
- Output settings explain when saved speakers take priority. The device
  picker recognizes a unique device after ALSA renumbers it.

- The strip magnifies long clips around the cut. The terminal and panel
  editors show single frames for fine adjustments and a full-clip locator.
  Panel Zoom remembers the last trim or pinned loop marker you adjusted.
- Sequencer overdubs retain simultaneous Key Mode pitches, effective
  velocity and separate Gate releases. Their lengths follow changes in
  tempo and MIDI clock. Step locks and undo apply to the whole chord.
- Each pad can use Poly, Mono or Legato, optional glide and a separate
  Key loop that stops when you release the key. Existing banks default to
  Poly with Glide and Key loop off.
- The factory strip follows pads, loops, Key Mode and recording. Existing
  custom layouts stay fixed. New Key Mode controls can be added to them.
- Audio status shows the devices, rate, buffer and channels selected by
  Auto, including the current ALSA card number after a USB reconnect.
  A separate `sampi-config` shows the last opened route.
- The master mixer now protects the combined pads, sequence, FX, click
  and monitor return before conversion to PCM. A brief GR reading shows
  gain reduction. Resampling excludes the click and input return.

- Loud Key Mode chords now share automatic peak protection. A linked
  stereo check also catches peaks from combining the keys with loops or
  effects. Saved mixer and FX levels stay unchanged.
- New pads start at 5 ms Attack and Release. Raw mode and saved settings
  keep their existing behavior. The strip, mixer, CC80 and CC81 now
  reach every millisecond from 0 to 10. The LCD and OLED magnify short
  fades below the full waveform. The two CCs now use a nonlinear scale.

- Key Mode shows the current note and octave on the terminal, LCD, OLED
  and desktop. Hold two keys and release the newer one to see the earlier
  note again. MIDI 60 appears as **C4**.

- **Quick** is now **Sample settings**. Select **Sample lock** to protect
  the last pad you played. A blocked take disarms recording, so the next
  pad is safe to play. The lock saves with the bank. **E** still opens
  the same editor, now labeled **Pad editor**.

- Waveform previews automatically fit the loudest peak in the visible cut.
  Trim away a loud hit to see quiet details. The input meter and clip
  warning still show the actual recording level.

- Use the same four Navigate assignments on the strip and in menus.
  Up/Down move or adjust, Right selects and Left goes back. Press **G**
  under USB HID → Performance keys to learn all four. Old saved maps
  keep their performance bindings.
- Fixed a crash when opening an adjustment in Sample settings before choosing
  an input. An unavailable source shows Offline during reconnection.

- Choose 4×3 in Interface → Pad layout for three rows of four pads.
  Pads 1–4 start at bottom left. Tap **0** for pads 13–16. Map the
  extra positions under USB HID → Performance keys or use **F10–F12**.

- Save, recall, replace and delete named layouts under MIDI & Controllers
  → USB HID. Presets keep shared performance and navigation bindings
  independent of device pairing and isolation.

- Play a pad to dismiss the LCD strip immediately. With the two-line
  home screen selected, Next page opens the grid for the session.
  Use `sampi --lcd-view matrix` for a temporary override.

- Press Navigate Up and Down together to reset the current strip value.
  Use Home in a terminal, or CC92 and CC93 together on a MIDI controller.

- Pitch and fine tuning replay the cut at the new speed, with its pad
  envelope. The audition adds no sequencer hits.
- The LCD strip shows levels, centered scales, trim handles, playback
  choices and fade curves. Fine edits and the strip knob wake the display.

- Adjust Attack and Release per pad on the default control strip, after
  Pan. Custom strip layouts keep their saved order and visibility.

- Hold Record and tap Sequencer play/stop to start a note overdub directly
  from the pads. The default MIDI combination is CC64 + CC96.

- Keypad navigation shows the waveform and active strip together on the
  Pirate Audio screen, OLED and 16×2 LCD. Follow the playhead, preview a
  cut and see a new take as it records.

- In Sampi, live controls now sit directly in their Settings categories.
  Record opens the shared recording preferences. Session adjustments link
  to saved defaults. Panel and terminal menus share status and device tools.

- Loop crossfades reuse audio buffers and process both sides of each pitch
  interpolation together. This reduces processing spikes when several pads
  reach a loop boundary at once.

- `sampi --safemode` runs a temporary audio and MIDI/HID diagnostic with
  all displays off. Ctrl+C prints callback times and dropout counts.

- Pirate Audio draws its LCD in a separate process and sends frames in bulk.
  This reduces audio interruptions during pad and menu changes on the Pi Zero 2 W.

- Back keeps adjusted values in Settings. Back at the restart prompt keeps
  playing. A separate volume adjustment no longer blocks saves or restarts,
  and an edit to the same setting elsewhere is protected.

- [Local controllers](README.md#where-to-plug-in-the-keypad) connect automatically
  in the TUI, desktop and headless sampler. Plug a keyboard or keypad in
  after boot, learn its keys and reconnect it without restarting. SSH
  controls remain independent. Includes USB 8BitDo Retro 18 detection.

- [Automatic audio setup](README.md#automatic-sample-rate-and-channels)
  checks 15 built-in sample rates and device defaults. Input and output
  can each use Auto, Mono or Stereo. Guided setup and `sampi-demo-full`
  use the same format checks as Sampi.

- [Settings inside Sampi](README.md#configure-sampi) now save each accepted
  change in the TUI and headless panel. Keep playing or restart on exit for
  launch settings. The separate `sampi-config` command still uses **S**.
- Moving [clip Start](README.md#trim-a-clip-while-listening) plays from the
  new position to End. Moving End or a pinned loop marker still previews up to
  250 ms at that edge. Live loops stay in time.
- The [control strip](README.md#guided-numpad-navigation) uses the same
  four directions on the numpad and TUI. Press **G** in **USB HID →
  Performance keys** to learn them. Former strip mode keys open the main menu.

- [Auto-save recordings](README.md#auto-save-recordings) optionally writes
  each finished take to the sample library in the background. Enable it under
  **Storage → Sample library**. It defaults to off and works independently
  of bank autosave.
- [Sequencer controls](README.md#step-sequencer) now include independent
  undo on **U** or **CC24**, remappable transport and click keys, recording
  from F1–F16 and matching numpad, HAT and footswitch actions.

- [Interrupted recording recovery](README.md#recover-an-interrupted-recording)
  protects occupied pads across mic, app and Bluetooth capture. Review
  partial takes with **O → V**. Headless banks retry stopped virtual readers.
- [Loop timing](README.md#synchronized-loops) shows Sync rests and adds
  per-pad Free loop. Muted hits stop other pads only with the opt-in setting.
  Moving a synchronized loop marker on the LCD keeps one voice playing.
- The [compact grid](UI_GUIDE.md#read-the-grid) shows the current sources
  and recording gestures. Mix with Bluetooth is an explicit choice.
  The input knob splits the former Mix range at 112.
- Keyboard dialogs keep audio recovery and live CCs running. **W** separates
  expected silence, queue gaps and stream warnings. Its report includes
  recent incident context and available hardware volume readings.
- Live FX edits retain compatible effect tails. Reverb and delay skip work
  after the last tail decays.
- [Portable backups](README.md#back-up-and-move-your-library) preview the
  contents, optionally include neighboring banks and templates, and move
  favorites with the library. Bank creation supports drives without hard links.
- GitHub checks now run the complete offline suite in an isolated home.

- `sampi-update` waits for Git to finish repacking downloaded objects
  before checking them. The update still stops if the integrity check fails.

- **Interface → Display → Screen accent** now updates the Pirate display,
  desktop and Studio terminal together. A dark cursor outline keeps pale
  waveforms readable.

- [Stop after silence](README.md#capture-the-start-of-a-sound) optionally
  finishes microphone and virtual input takes after a quiet interval.
  It starts disabled and uses the existing trim detector.

- [Sampling and live controls](UI_GUIDE.md#banks-and-samples) add loop
  audition, separate trim and loop markers, WAV categories and favorites,
  replacement previews, bank copies and templates, and four mute groups per
  bank. **Ctrl+F** toggles the live grid and **M → F** locates the last
  incoming MIDI assignment.

- The [shared menu](UI_GUIDE.md#one-menu-across-screens) opens Banks,
  Sequencer, Effects and Settings directly. Quick starts with five live
  controls. The pad and recording strips are shorter. Custom orders carry over.
- The [terminal grid](UI_GUIDE.md#read-the-grid) shows the current key beside
  page-two pad numbers, keeps the strip in place and gives the active take a
  controller-specific finish prompt. Small windows retain clipping warnings
  and block hidden edits. Choose **detailed** for per-pad information.
- Bluetooth settings group device actions and pairing separately. Configuration
  numbers now match the shortcuts actually available on each page.

- [Audio reliability](README.md#automatic-dropout-reports-and-buffer-calibration)
  adds optional dropout reports and next-launch buffer calibration. Pitched
  loops skip unnecessary work between seams. Compare them on your Pi with
  `sampi-benchmark --loop-test --voices 4 --block 512`.
- [Studio and the shared menu](UI_GUIDE.md#read-the-grid) add a color grid,
  remappable letters, ordered Quick Settings, take progress and clip warnings.
  The four-button panel now edits saved settings. Use `sampi --startup` for
  device checks and `sampi --recovery` to repair a failed terminal launch.
- [MIDI controls](README.md#expressive-midi-and-clock) add clock output,
  Program Change bank selection, pitch bend, sustain and knob pickup.
  The pedal still defaults to Record. Queued saves check the active bank.
- [Bluetooth](README.md#bluetooth-adapters-and-connections) gains a shared
  connection dashboard and adapter selection. [Optional hardware](README.md#external-controls-and-power)
  includes two encoders, three status LEDs, a footswitch and battery or
  power sensor readings.

- [Bluetooth power](README.md#bluetooth-power) replaces Stop nanoKEY in
  configuration. Saving Off blocks Bluetooth across the Pi, including HID
  devices. Use a wired keyboard or SSH to turn it back on.

- The terminal grid gives pads and settings more space at 80×24. Full and
  compact views report missing audio devices and reconnection.
- Guided setup includes MIDI and optional starter sounds. The bank picker
  offers Save As and a choice to save, discard or cancel when switching.
- The warning report separates direct pad events, muted pads, zero levels,
  loop stops and Key Mode voice steals. It also shows callback timing.
- Newly installed Tape Cuts and Slow Glass banks soften one-shot edges.
- [Sampi updates](README.md#update-sampi) stream Git and systemd output
  without pausing at `(END)`. Development installs automatically. Main asks
  before installation.

See the [interface guide](UI_GUIDE.md) for controls and the
[implementation history](DEVELOPMENT_HISTORY.md) for code references.

## Sampi 1.1.0-dev

- Save interrupted performance WAVs on the next recording, using complete frames.
- Protect preference and bank replacements with filesystem sync.
- Track digital silence, show CPU use and reuse filter buffers.
- Add grouped strip browsing, session favorites, pad history and Bluetooth roles.
- Add offline simulation, Git object recovery, backups and a Pi OS Lite image builder.

## 2026-12-17 — Reliability, recovery and MIDI improvements

### Added
- Recoverable sample bank deletion.
- Responsive SAMPI v100 ASCII logo and slanted terminal header.
- Global and device-specific MIDI Learn for notes and CC messages.
- Audio callback timing measurements and session recovery reporting.

### Improved
- Reuse of audio buffers for raw recording restoration and pad-edit undo.
- Interrupted recording recovery through buffer swapping.
- Variable audio callback block sizes and Key Mode retrigger handling.
- Protection against callbacks from retired audio streams.

### Safety
- Installation confirmation before changing the checkout or restarting services.

## 2026-12-16 — Performance, controllers and sample editing

### Sample editing
- Live non-destructive waveform trimming, zoom and playback position indicator.
- Sample boundary audition, trim undo, clip locking and persistent loop markers.
- Independent synchronized pad retriggering.
- Automatic waveform selection when triggering another sample.
- Tabbed sample settings linked to the waveform editor.
- Persistent per-pad Key Mode tuning.
- Immediate publication of trimmed recordings when recording finishes.
- Correct Gate release on numpad and GPIO key-up events.

### MIDI and controllers
- Multiple USB and Bluetooth numpads alongside MIDI in terminal and headless modes.
- Individual MIDI device profiles, input tests and optional multi-controller menu navigation.
- Dedicated MIDI device routing for Key Mode.
- Bluetooth numpad pairing and testing through `sampi-config`.
- Confirmation before selecting a paired Bluetooth numpad.
- Safe handling of controller disconnection.

### Calculator mode
- Verified physical calculator layout as default mapping.
- Three-column layout, two-page navigation and bottom-left pad numbering.
- Independent calculator mode and exclusive Bluetooth numpad capture settings.

```text
Page 1        Page 2
7  8  9       16  -  -
4  5  6       13 14 15
1  2  3       10 11 12
```

0 switches pages; 9 always triggers pad 9.

### Terminal interface
- Performance navigation, compact grid, themes, audio meters and contextual feedback.
- Searchable, grouped settings and change review before saving.
- Private configuration profile import and export.
- Guided audio setup and hardware recommendations.

### Audio engine
- Restored recording buffer optimizations, background gain processing and reusable voice scratch buffers.
- Audio stream watchdog and automatic recovery of inactive streams.
- Retry handling for transient ALSA startup errors.
- Performance profiles, hardware checks and offline stress benchmarking.

### Hardware and maintenance
- Live RGB input levels while arming and recording.
- Raspberry Pi hardware, MIDI and installation test selection.
- Emergency `sampi-quit` and `sampti-quit` commands.
- Optional reboot following successful updates, including `--reboot`.
- Improved navigator disconnection recovery and audio/service recovery feedback.
- Standalone hardware workflow documentation.

## 2026-12-15 — Sampler expansion and hardware integration

### Sampling and playback
- Sample bank switching, individual sample editing, expressive playback and stereo master effects.
- Individual slot mixing, mute and solo through MIDI and the terminal interface.
- Playback-only mode.
- Configurable recording pre-roll and automatic silence trimming threshold.
- Sound-triggered recording.
- Application audio capture through a temporary virtual input.

### MIDI
- USB and Bluetooth MIDI enabled by default in the terminal sampler.
- USB MIDI host selection and MIDI Learn for notes and control changes.
- Shared recording and tempo settings between MIDI CCs and the terminal interface.
- Improved Bluetooth pairing, filtered BlueZ chatter and Bluetooth MIDI management tools.
- Updated default MIDI note and channel assignments.

### Terminal interface
- F1–F12 sample selection and configurable keyboard/numpad controls.
- Dedicated USB numpad isolation in calculator mode.
- Interactive `sampi-config` utility and persistent per-user settings.
- Live audio warning monitor, stream load monitoring and exportable diagnostic reports.

### CrowPi2 integration
- RGB matrix visualization of sample pads, recording progress, input levels and beats.
- MCP23008 I²C LCD driver and two-line display test.
- LCD driver installation during Pi setup and persistent LCD settings in demo mode.

### Installation and startup
- Configurable terminal sampler, headless MIDI host and normal console startup modes.
- Development/stable branch switching, update previews and setup retries.
- Local modification backups with `sampi-update --force`.
- Initial terminal demo testing and project rename to SAMPI.

## 2026-12-14 — Initial development

- Initial repository creation and foundational development commits.

## Current feature overview

| Category | Features |
|---|---|
| Sampler | 16 pads, RAM-based recording |
| Recording | Default 30 seconds per pad, pre-roll, threshold triggering |
| Playback | Layering, looping, reverse, synchronized playback |
| Editing | Waveform, zoom, trim, undo, loop markers |
| Mixing | Slot mixing, mute, solo, stereo master effects |
| MIDI | USB, BLE-MIDI, MIDI Learn, device profiles |
| Controllers | Keyboard, USB/Bluetooth numpad, GPIO |
| Key Mode | Dedicated MIDI routing and per-pad tuning |
| Storage | Persistent banks and recoverable deletion |
| Audio routing | Microphone and application capture |
| Interface | TUI, headless operation, themes, ASCII logo |
| Hardware | Raspberry Pi, CrowPi2 LCD and RGB matrix |
| Diagnostics | Callback timing, latency, load, warning reports |
| Recovery | Interrupted recordings, stream recovery, watchdog |
| Configuration | Searchable settings, profiles, guided audio setup |
| Maintenance | Installer, updater, backups, emergency quit |

## Known limitations

- CrowPi2 built-in button matrix is not yet supported.
- CrowPi2 audio routing and latency require further hardware testing.
- Application audio capture requires PulseAudio or compatible PipeWire support.
- Exclusive ALSA applications bypass the virtual input picker.

## Sources and scope

- [Commit history](https://github.com/brorgustav/bgw-sampi/commits/)
- [Repository README](https://github.com/brorgustav/bgw-sampi#readme)

Compiled from 67 retrieved commits and the README. Date-based entries are used instead of unverified release versions. Individual commit diffs and hardware behavior have not been independently verified. Non-descriptive early commits are not assigned invented functionality.
