# Sampi developer handoff

This document records the state of the project after the UI and standalone
work. Verify the current branch and working tree before changing anything. It
is a snapshot, not a substitute for reading the code or testing on hardware.

## Instrument mode

- `sampi-launch` sends `sampi --instrument` and `sampi-instrument` straight to
  `instrument.py`. Keep instrument imports out of the regular engine. The
  direct `sampler.py --instrument` entry runs before startup recovery. On
  Linux, only live players participate in `sampi_quit.replace_session`.
  Offline list, check and pack operations must remain independent.
- `instrument_sets.py` owns the keyboard subset of SamplerBox mapping,
  note conventions, velocity bands and packed instrument reader and writer.
  Version 1 stores a magic tag, little-endian uint32 JSON length, map,
  grouped attack PCM and contiguous tail PCM. All sample offsets come from
  validated region sizes. A guard frame overlaps each attack and its tail.
  Keep private sample sets outside Git.
- `instrument_engine.py` owns its voices and per-source MIDI state. Only
  the reader thread touches storage during performance. The attack table
  is bounded to 32 MiB of PCM per instrument. `Tails.fill` tracks at most
  three tail pages per sounding region and prioritizes the nearest deadline.
  Keep filesystem reads, screen refreshes and memory reclamation outside
  the audio callback.
- `instrument_ui.py` loads a replacement on a single worker, queues the
  completed table for a block boundary and retires old attack tables in
  the control loop. It reuses the HID and MIDI connection hosts, Pirate
  display worker and audio recovery machinery. It only saves the program
  path in `last-instrument`. No project, input route or system setting is saved.
- Run `python -m unittest test_instrument test_sampi_quit test_audio_recovery
  test_ble_midi test_pi_setup`. Test the target Pi with its real SD card,
  ALSA output, controller and LCD. Check chords with pedal down during
  program changes and watch both underruns and stream misses. See the
  [instrument guide](docs/INSTRUMENT_MODE.md) for user-facing controls.

## Library holds, sequencer feedback and chord gestures

- On the grid, a fresh **Sample library** plus **Navigate Up/Down** press
  goes to `LibrarySteps.hold`. `Router.tick` verifies both HID keys and
  `Gestures.update` handles Pirate buttons configured for Repeat. Keep
  these out of the strip repeat queue. MIDI directions remain single steps.
  The first press survives release. Repeats wait for the single reader,
  honour the existing 15-second cutoff and discard an unpublished automatic
  change on release. The reader runs outside the audio lock. See
  `test_library_steps` and the evdev simulation in `test_local_hid`.
- `Library.install` is shared by the terminal, the panel and held shortcuts.
  A WAV replacement keeps the current Key Mode instrument, octave and
  layer target. Only slices of the previous clip require leaving that mode.
  `load_generation` still returns the menus to the grid. Check
  `test_sample_library` for terminal, panel and MIDI coverage.
- `Sequencer` starts with four 32-step patterns. Keep `PAGE` at 16.
  An existing sequence object without lengths still represents one page
  per pattern. `Screen.seq_recording` follows `seq.overdub`, including on a
  static menu. Draw the lamp on the final LCD image, outside the cached pad
  bitmap. `TransportWindow` covers the terminal and nested dialogs. The
  desktop draws it in the outer margin. Test playback, record, end overdub
  and stop separately.
- `bgwxchords.BUTTON_OPTIONS` defines the seven gesture controls.
  `ChordPlayer` stores the triggering button on each root. New notes keeps
  sounding and pending voices in place across both layers. Restore root
  follows the physical key while it is down. Check `test_chord_buttons`
  for shared notes, sequencer capture, timed rolls and controller removal.
  Preset version 3 requires all keys. Complete older project, pad and preset
  snapshots gain the seven defaults in memory. Partial new groups are invalid.
- The Piano display defaults to input positions. `piano_transposed` is a
  live device preference. Korg may have several owners of one sounding
  pitch, so recover all original key positions. Keep the octave page,
  controller note numbers and playback tuning independent.
- Run `python3 tools/verify_bgwxchords.py /path/to/bgwxmidichords` with
  the optional local C++ source. It checks pitch sets, default events,
  4,561 additional attacks and releases, and Korg timing. The reference
  conversion accounts for the Arduino 2 ms minimum when its Humanize
  clock runs with a zero base and no variation.
- Separate Arduino checks `test_range_transpose`, `test_release`,
  `test_release_controls` and `test_scale_keys_mono` failed in the local
  reference checkout. Review their expectations for octave folding,
  release behaviour and live scale changes before altering that engine.
  No Arduino source changes were required for the comparisons.
- Hardware follow-up on the Pi should include a long library hold with
  slow storage, releasing each key first, unplugging the keyboard and
  recording a sequencer pass while switching LCD pages. The local checks
  use synthetic HID events, generated WAVs, rendered frames and a terminal.

## USB HID mapping menus

- `Hub.dispatch` passes the resolved action to `Controls.pad` without
  replacing the shared keymap. Editors can poll another device or save a
  live remap inside that call. Preserve the outer press context on return.
  The USB and Bluetooth regression in `test_local_hid` exercises the full
  key vocabulary with sparse profiles and a third shared keyboard.
- Quick setup moves each chosen action on the target device. Keys learned
  in the same pass can intentionally address both a fixed slot and its
  page pad. Only the keyboard driving the menu gets the extra navigation
  warning. Applying a partial direction set releases menu ownership.
- `keyboard_maps.KeyPrompt` carries a capture snapshot for the Pirate LCD,
  nested terminal dialogs and the live TUI. Keep physical Escape assignable.
  On hardware, check rotated buttons, pause and resume, and remapping the
  only controller before unplugging the backup keyboard.
- Both **Settings → Controllers → USB HID** and **sampi-config → MIDI &
  Controllers → USB HID** use `config_schema.CALCULATOR`. `keyboard_pages`
  groups all physical fields exactly once. `keypad_config.groups` groups
  actions for both display paths. Keep the four shared navigation shortcuts
  first in `learn_menu`. `calculator.key_name` is display-only, so KP 1,
  Row 1, KP Enter and Return retain their existing stored names.
- `keyboard_setup.Wizard` stages device edits in `keyboard_maps.Draft`.
  Key-first assignment permits aliases. Action-first moves replace old
  keys on that device and store one undo snapshot. A move can need an
  explicit Disabled override to silence an inherited manual shortcut.
  `shared_action` collapses fixed slots and page pads only when a single
  page covers the project. Layout, slot count and starting note are shared.
- **Check a key** uses the normal Learn capture path and physical device
  identity. It reads `keyboard_maps.binding` without dispatching the key.
  Keep this in sync with `Hub.configure_keys`. Device overrides win over
  manual assignments. Either suppresses the shared map for the whole
  device. `automatic_slots` delegates Piano shortcuts to the controller
  code. A saved device opened while disconnected has only its stored
  assignments available until a physical press supplies its manual keys.
- `keyboard_setup.action_picker` serves the device wizard and shared
  Performance keys on both interfaces. Browsing and backing out are safe.
  Pick an action explicitly to change a binding. The terminal keeps L and
  G at the physical group list and inside each group. Existing user files,
  MIDI assignments, controller isolation and audio processing are unchanged.
- Verification on the Mac included simulated USB and Bluetooth events,
  terminal navigation, the full unittest suite and Large and Compact LCD
  renders. On the Pi, use **Check a key** on a mapped keyboard and a shared
  keyboard. Check Escape and both Enter keys, move a shortcut and undo it,
  then reconnect the controller. Check the physical display and actual
  key releases. The automated tests use simulated readers.

## Keyboard range and Escape

- `pad_layout.BANK_SIZES` defines the supported projects. Keep `PIANO_SIZE`
  at 19 for the typing keys and legacy ratchet stride. The shared preference
  `pad_slots=0` means Auto. Live changes grow the bank. Project load keeps
  at least the saved slot count. `learn_count` respects an explicit smaller
  keyboard on a larger project. The wizard stages `pad_layout`, `pad_slots`
  and `piano_start` with the device draft until Apply. The MIDI root is separate.
- `keypad_config.KeySequence` accepts physical Escape. A repeat in the same
  pass pauses. Use `PAUSE` for panel and terminal commands, separate from a
  key name. Check raw capture before handling a local terminal echo. Apply
  errors keep the draft in the device wizard. During capture, loss of a
  navigation controller releases held controls and leaves the draft open.
  The optional Menu keys pass protects existing and inherited bindings.
- `storage._saved_slots` keeps old files small when the extra pads are empty.
  The sequencer records a stride for larger ratchet grids. A bounded
  `Sampi-z1:` compressed JSON comment handles dense grids above the ZIP
  comment size limit. Existing small comments stay plain.
- Run `python -m unittest test_keyboard_setup test_keypad_config test_local_hid
  test_panel_settings test_piano_layout test_piano_bank test_usb_bank`.
  Development at `11ca5bd` reopened a 16- and a 19-pad fixture saved
  in 37-slot mode, including B audio, tuning, balance, mute and ratchets.
  Test a physical keyboard with local echo and a remote SSH session, a
  disconnect during capture, high keys and LED feedback on a real Pi.
  Screenshots in the interface guide use the software renderer.

## Keyboard setup

- `keyboard_setup.Wizard` shares a four-button form and a per-keyboard
  draft between the panel and terminal. Only Apply updates `keyboard_maps`
  in the existing preferences. Named numpad keymaps remain shared.
- Quick setup reuses `keypad_config.KeySequence`. Keep one reader and
  one batch token for consecutive prompts. Rotate the token when resuming
  after a pause so queued taps cannot leak into a later pass or the menu.
- `keyboard_maps.identify` uses the physical evdev device. Discovery
  caches its identity on the endpoint. Explicit primary and extra readers
  refresh it on open. The hub combines explicit extra-pad and wizard keys,
  with the wizard winning conflicts. A nonempty device map, even one
  containing only Disabled entries, replaces the shared map. Keep automatic
  Piano notes and menu Shift off for these devices. Learn still reads raw
  keys. Preserve pending releases on remap and suppress local terminal and
  SDL echoes for unassigned keys without swallowing SSH input.
- Exercise the same key on two keyboards, reconnect one, and clear its
  overrides. Check a USB device without a serial on its original port.
  `test_keyboard_setup.py` and `test_local_hid.py` simulate these paths.

## Two-pad Key Mode is the default

- `pad_ab` is a device preference in **Sampler → Playback**. It defaults
  to false and requires a Sampi restart. `Bank.pad_ab` is the mode for the
  current session. `has_b` tracks allocated rows, even in an enabled session
  with no B audio. The project format and numbered MIDI pads are unchanged.
- `Bank.key_mode_button` and `set_key_layers` pair numbered pads.
  `_legacy_layer` stores the second number. Keep both recorded lanes,
  chord playback, tuning, balance and paired slot presets available.
  `sample_menu.LayerPicker` shares the numbered selection and project
  generation check between Ctrl+K and the display.
- With per-pad layers off, `storage.prepare_bank` validates B and keeps
  its original WAV and settings in `parked_b`, outside the playable
  audio rows. Saves write them back and regenerate the sequence pitch
  fields. `project_settings` preserves an inactive Key Mode assignment
  through unrelated saves. A B-only pad stays silent. Re-enabling a
  native pair takes priority over a conflicting numbered pair.
- Keep A/B control assignments in preferences. Hide inactive actions,
  skip their GPIO reservations and avoid targeting any B sound.
  `test_pad_modes`, `test_layers` and `test_sound_layers` cover both
  workflows. For hardware verification, try a mapped Key Mode press with
  two loaded pads, check the LCD blend and listen to both sounds, then
  re-enable Per-pad A/B and check a saved B recording.

## Pirate speaker and output interruptions

- `speaker_boot.py` owns the exact tagged GPIO 25 boot mute for a Bonnet
  paired with the Pirate Speaker LCD. `hardware_setup.py` and `pi_setup.py`
  stage it on explicit setup. Ordinary updates leave firmware alone.
  Dedicated Pirate setup removes that managed mute. Bare Bonnet setup
  leaves GPIO 25 free. Never infer amplifier ownership from a generic LCD.
- `pirate_speaker.py` requests the enable line low through libgpiod.
  `AudioStreams` publishes device changes to the amp and the mixer.
  Test streams use the same policy. GPIO runs only on startup, stream
  changes and cleanup. Avoid toggling the pin per note. The Bonnet's own
  shutdown pad and GPIO 4 are outside this control.
- `buffer_calibration.py` separates sessions with an offline mic from
  ordinary duplex sessions. A missing mic can keep retrying while the
  opened output is measured. Recheck `test_audio_learning` and
  `test_audio_formats` when changing the retry or stream lifecycle.
- A Pi 4 with the MAX98357A at 48 kHz, the Pirate LCD and Mix input with
  the mic missing still showed output warnings at 256 and 512 frames.
  The service kept running and GPIO 25 stayed low during the 512-frame
  test. New ALSA trigger timestamps coincided with warnings. Some occurred
  during project writes or HID scans, others occurred outside those windows.
  A larger buffer alone did not resolve the reports. Boot noise needs a
  separate cold-start check.
- `local_hid.nodes` reads normal Linux class links directly. Keep the
  virtual keyboard exclusion, Bluetooth UHID paths and device identity
  checks on reconnect. An isolated Pi 4 comparison over ten entries cut
  median cached scan CPU time from 3.05 ms to 0.40 ms.
- `storage._write_wav` writes a standard 44-byte mono PCM16 header and
  bounded immutable chunks. The project version and clip checks still
  guard publication. A Pi 4 in-memory comparison of 23 synthetic WAVs
  (7.13 MiB) took 35.1 ms before and 24.5 ms after, median CPU time
  over three trials. This excludes SD card writes and is not a measurement
  of audible improvement.
- In the 20-minute 512-frame run before these improvements, 10 of 22
  warnings were within 100 ms of a library pad change. The player also
  reported pops at idle. Avoid attributing every pop to library activity.
  `samples.library_files` uses directory entries and `Library` builds
  browser labels only on demand. On the Pi with 147 WAVs, median CPU time
  to prepare a category selection fell from about 41 ms to 7 ms before
  reading any audio. The mono PCM16 path copies native-rate frames directly.
  Recheck `test_library_steps`, `test_sample_library` and `test_samples`
  if you change bookmarks, preview length or decoding.
- On the updated build, compare idle, playing chords and making edits
  at the same block size. Use `journalctl --user -u sampi -b -f` to see
  each new headless output warning with the interval, prior callback wall
  and CPU times and deadline when available. A metered session also shows
  the preceding block's PCM peak. Zero means that block was digitally
  silent. It cannot rule out a transient at the amplifier. Formatting runs
  on the control thread. Check the Pirate mute separately.

## December 30 sampler changes

### Playback, pad workflow and update review

- **Audio recovery.** Stopping a project clears its last rendered masks and voice counts. `warning_monitor.render_status` uses bounded snapshots even during a 19-to-16 slot change. Keep I/O and waits out of this path. With an unavailable virtual input, a normal project opens in playback mode. `input_router.Inputs` retains the chosen source, blocks capture and retries. `sampler.py` joins the single retry worker before closing the virtual sink. Keep the manual Source retry available. See `test_audio_formats`.
- **Layer tuning.** New paired Key Mode notes use `Note.factor_b`. The two factors are captured at note-on. Ordinary hits and earlier single-factor projects retain their tuning rules. The ZIP keeps the original note data and adds a checksummed `Sb` field per affected B WAV, including an empty WAV if audio has since been cleared. The order follows the sorted pattern, step and pad rows including any strum timing. Count only A members when decoding note pages. See `test_sequence_notes`.
- **Pad controls.** `samples.new_sound_mode` applies the configured Gate threshold to new audio. Restoring explicit settings from a project or preset bypasses it. `slot_presets` reuses paired installation for the separate **Copy both** clipboard. Validate both destination locks before mutation and keep one history entry. Controller actions have no default bindings. See `test_sample_library`, `test_slot_presets` and `test_local_hid`.
- **Feedback.** `live_menu` displays Shortcuts and Edit while keeping the saved IDs. History, recovery and confirmations use the public pad and layer label. `ChordPlayer.capacity` reports admitted pitches on the last constrained polyphonic chord, including reserved strum voices. A+B uses two voices per pitch. See [LCD examples](UI_GUIDE.md#copy-a-whole-instrument), `test_bgwxchords` and `test_interactive_display`.
- **Launch timing.** The project stores `loop_launch` by logical pad. `seq.launches` is temporary. `loop_launch.due` runs on a sequencer boundary before overdub processing. While queued on internal clock, split render blocks at the next step so a start can land inside one buffer. External clock follows MIDI ticks. The default and stopped-clock behavior are immediate. Preserve independent loop duration sync. See `test_loop_launch`.
- **Save timing.** Autosave waits for one second of quiet, with a ten-second limit and a bypass for completed takes. Only automatic checkpoints can publish an earlier settings snapshot during further edits. Newer edits stay dirty. Replaced PCM, new takes or active recording invalidate the checkpoint. Explicit saves retain strict version checks. See `test_storage`.
- **System updates.** `update_menu` passes only current or development requests to `sampi-update`. A live install requires a confirmed, verified project save. It runs without a terminal, never forces local changes and defers the service restart. Choose Restart Sampi separately. The external editor can run an interactive update when no sampler is active. Tests use disposable repositories and setup scripts in `test_update`, `test_shared_config` and `test_panel_settings`.

**Local verification.** The offline suite passed all 1,835 tests. A separate
comparison against `7c2f01c` matched all 569,652 stereo frames across
36 playback cases using synthetic PCM, 44.1 and 48 kHz, three block sizes,
Key Mode, looping, sync and effects. Projects written by the previous build
reopened with both sounds and strum timing. Dense 16- and 19-pad fixtures
round-tripped 65,536 and 77,824 notes respectively, including mixed
single- and dual-pitch data. Use the updated build on both devices when
sharing projects. An older build cannot preserve the new fields on save.

**Still to verify on a Pi.** Switch between 16- and 19-pad projects on the
real output. Start offline and reconnect app and Bluetooth inputs twice.
Check for just one capture process. Try the paired shortcuts on a physical
keypad, compare both Pirate font sizes, check MIDI clock timing and measure
callback spikes while saving to an SD card. Test the menu update and
deferred restart on a spare installation with a backed-up project.

### Interactive display and layers

- [Menu migration and hardware checklist](#performance-menu-migration) covers the four-way navigation update. `sample_menu.rows` builds the first Edit screen. The interim Browse by task form has been retired.

- Configuration now places Bluetooth and Wi-Fi in Connectivity, including the live session actions. The performance menu's Connections page reuses those entries and adds the MIDI input page. Preferences and saved keys are unchanged. Test settings, pairing and Wi-Fi navigation when changing this section.

- See the [performance menu migration](#performance-menu-migration) for
  current paths and the shared navigation model. Existing preferences,
  device maps and project files require no conversion.

- [Pirate LCD walkthrough](UI_GUIDE.md#performing-with-the-pirate-lcd) uses simulated pad input and the real 240×240 renderer. The numbered grid gets A/B occupancy from `rgb_matrix.snapshot` before B-only pad fallback. The LED writer and pitched Piano keys skip those marks. `panel_draw.grid_image` includes the layer colors in the cache key.
- `panel_view._Comparison` snapshots the other clip on Layer balance. Peak reduction runs after releasing the bank lock. A focus switch swaps the caches, and the next non-comparison frame drops the extra reference. Keep PCM out of `Screen`. Only small immutable `LayerWave` tuples cross to the Pirate worker. `panel_strip.layer_edit` keeps the A/B values ordered independently of the visible waveform.
- `panel_view.Capture` uses the actual take slot after capture starts, including threshold waits and resampling. The Pirate meter uses a −60 to 0 dBFS scale. `panel_controls.menu_buttons` reads the existing keypad or rotated HAT labels. Leave the text hint intact for other displays and specialized actions. Run `test_interactive_display` and `test_strip_preview` after changing these paths.
- `terminal_ui.terminal_code` reads plain and application-keypad signs before HID echo filtering. The TUI maps typed `+` and `-` to Up and Down before strip repeat tracking. `pad_navigation.PollingWindow` handles nested menus and preserves text entry, key learning and envelope edits. Keep the physical HID map and line prompt separate.
- Right and Enter follow the same root selection via `Panel.navigate`.
  Both step editors honor a held controller Tempo key. See `test_four_way_menu`,
  `test_screen_navigation`, `test_keypad_config` and `test_step_navigation`.
- The Large Piano view on the Pirate LCD uses the space around the existing key rectangles. `panel_widgets.piano_notes` reads highlighted pitches from the matrix snapshot, so the input border can stay on a different Korg key. `layer_rows` stacks the names only in that view. No new audio reads or controller mapping changes. Check `test_interactive_display` and [the A3 examples](UI_GUIDE.md#pirate-audio-lcd). OLED layout work remains in `TODO.md`.
- `screen_font` is a saved display preference. Missing values use Large. Compact preserves the original sizing. Keep it in `config_schema.DISPLAY_KEYS` for live edits. `display_worker` passes the size to the Pirate child process. Include it in both the final frame and grid cache keys so the same pad view redraws after a change. The desktop rebuilds fonts only when the size changes. See `test_graphic_display`, `test_display_worker`, `test_panel_settings` and `test_desktop`.
- `pad_readout` captures the selected pad and A/B state under the bank lock. `panel_widgets` draws the grid readout and menus in the display worker. Keep the payload immutable and avoid passing audio arrays into the worker. `docs/display-controls.png` shows simulated frames from both renderers.
- `standalone.Panel` keeps layer selection on the grid, retains the character LCD message and shows neighboring values in the live submenus. `panel_controls` translates button prompts for the keyboard, rotated Pirate HAT and active HID. Layer and sample names stay intact.
- `terminal_draw` rebuilds mouse targets every frame. `Controls.press` adjusts for a fixed canvas and dispatches through the existing layer and strip handlers. `input_view` caches separate waveform peaks under linked edits. Start and End use the original full-width preview. Exercise these paths with `test_interactive_display`.

### Tempo shortcuts and step display

- Both editors share `Sequencer.cursor`, a session-only page and column per pattern. `Bank.modifier_arrow` routes Tempo + Up/Down through the saved `tempo_steps` preference under Interface → Sequencer keys. Left/Right remains fine BPM. The preference lives on the bank instance across project loads and stays separate from project data and character mappings.
- Cursor only (default) and Preview hits use `Sequencer.browse` on the edit pattern. Previews share hit, note and A/B pitch expansion with playback. The controller builds short independent voice groups. `bank_render` mixes them even while stopped. No chance draw, ratchet scheduling, capture, live voice stealing or choke. A rest, transport restart, Stop or mode change clears the audition.
- Jump playback uses `Sequencer.jump`. The first jump starts at the playhead. Further presses within the same hold use the last destination. A stopped jump cues the next start. Changing the mode cancels an unconsumed seek.
- `Sequencer.advance` consumes the cue on the audio thread or next external clock pulse. Keep song position, overdub and elapsed gate time intact. Clear old ratchets. Keep count-ins on their original schedule. Ordinary editor navigation stays independent.
- `sequence_controls.step_view` copies one 16-step page for the terminal and panel. Only Jump playback follows the playing pattern when another pattern is open for editing. `test_step_navigation` covers mapped controls, both editors, wrap, previews, mode changes, MIDI clock, swung audio, song mix and overdub.
- The standalone Step settings target follows the last step toggled or reached with a jump. Scrolling past other steps to reach the settings row leaves the target in place.

### Two sounds per pad (optional)

- Call `select_layer(side, button=...)` on a physical press and `release_layer` on key-up. Two overlapping layer presses enter `layers_linked` until a single layer is selected. If a held layer has already tuned a note, rolling to the opposite button still switches tuning sides. Menus can select `A+B` directly.
- `edit_layer` and `sound_slot` keep the previous individual file and recording target. `setting_slot` resolves the only sound on a partially filled linked pad. `linked_pair` identifies an active pair. The link resets on project load. Projects and slot presets already store both sounds' independent Attack and Release values.
- `Bank.edit_layers` validates both updates before a single metadata undo. Relative adjustments preserve the difference, while direct values set both. Strip trims scale by each recording's length. Waveform edits stay local. `panel_strip.LayerFades` sends both curves to the display as scalar values. The audio callback still uses the individual envelopes.
- In Key Mode, `Bank._pitch` consumes a held layer's note before chord expansion and sequencer capture. `transpose_to_note` writes the absolute semitone offset to that side's existing transpose setting. Legacy pairs use their second numbered pad for B. `preview_layers` retriggers held notes or plays the reference root once at the saved mix. Undo and blend changes can replay a different voicing, so retire unmatched preview notes first.
- In Pad Mode, live B auditions keep their own pad level without editing the blend or writing a paired sequencer event. Existing loops run in phase beneath the audition. Only temporary B loops stop on the last release. A split keyboard's solo B owns the root key directly, while a normal B companion uses `layer_key`. The renderer and `Bank.display_keys` use that distinction through note-off. Regression tests cover HID, MIDI, the desktop, simulated GPIO and Pirate buttons.
- A/B balance is B's share of the displayed ratio, from 0 to 100 in tenths of a percentage point. Keep the existing gain curve with both layers at unity at 50:50. `sound_layers.balance_from_cc` and `balance_to_cc` pair the 128 knob values with soft pickup. `pack_balance` writes the rounded integer `balance` for older builds and adds `balance_tenths` only for fractional values. `unpack_balance` checks both fields. This covers the B WAV comment, paired slot presets and temporary Key Mode pairs in project settings.
- `sound_layers.PadLayers` keeps MIDI, the grid, mute/solo and sequencer lanes on logical pad numbers. A uses the original row. B uses `B_OFFSET + pad`, with a fixed offset of 37. The gap prevents address changes as the project grows. B rows are allocated on first use. Check `valid_sound` before using a retained physical address after a project switch.
- `control_slot` is the numbered pad. Use `edit_slot` or `sound_slot(pad)` for editing, recording and waveform display. `pad_number` maps back to the grid. `pad_ready` includes B-only pads. A fresh project load resets the edit side to A. Changing pads keeps the chosen side. Switching sides during an armed or active recording is blocked.
- `Bank.trigger` and `Bank._pitch` dispatch both rows. A+B sounds share one input identity and one recorded sequencer lane. Preserve the two rows' own envelopes, pitch, key loops and gates on playback. A one-voice limit allows one complete paired note. The older Key Mode shortcut between two numbered A-only pads still records two lanes. A new B on that instrument replaces the temporary pairing.
- `project_files.archive_slots` checks the exact ZIP inventory for both storage and portable backups. The existing first WAV comment can list zero-based `layer_b` pad IDs. Each declared `pad-NN-b.wav` has its own `Sampi-B-1` comment with sound settings, level and pad balance. Undeclared, duplicate or missing members reject the whole load. A-only projects keep the old layout. Use the existing two-WAV slot preset format for interchange.
- `test_sound_layers` exercises stereo output, MIDI, HID, recording, transitions, project and preset round trips, and compatibility. `test_strip_preview` checks physical key events through the panel waveform. `test_physical_controls` uses simulated GPIO. For a hardware check, enable **Per-pad A/B**, assign two free switches in **Hardware → Buttons and GPIO → GPIO pins**, record B over a pad with A, hold a chord while switching sides, then save and reopen the project. Verify the two sounds, balance and independent key releases.

### Held value adjustments

- `grid_keys.navigation_target` uses a project-wide target for Master. `pad_navigation.Router` keeps value repeats alive through note presses and checks the destination again before adjusting. See `test_strip_acceleration` for repeated notes, piano keys, pad changes and MIDI.

### Sequencer shortcuts

- `controllers.Hub` checks the same controller still holds Tap tempo before applying `sequence_controls.TEMPO_ACTIONS`. It consumes the pending tempo tap and handles the local terminal echo. The existing Undo and Sequencer undo bindings stay intact.
- `Sequencer.clear_pattern` swaps the edited pattern's rows and chord data into one history entry. Clear and redo drop pending releases for that pattern and cancel its playing voices and ratchets. The transport and live pad voices continue. The optional step editor key defaults to Off. See `test_sequence_controls`, `test_local_hid` and `test_controller_hints`.

## December 29 sampler changes

### Adding a second Key Mode sound

- `Bank._picked_layers` resolves a single new pad against an active solo instrument, leaving two explicit picks in their original order. The gesture is silent until the last modifier release. A new pair that keeps the same primary retains its keyboard octave. See `test_layers` for HID, MIDI, cancellation and voice limits.

### Piano display

- `PianoLayout.pad_rect` centers the two rows and caps key height at 2.1 times the key width. `graphic_display.piano_box` also positions playback progress. Desktop input and drawing share `pad_rects`. The full terminal grid uses at most five lines per row including spacing. See `test_piano_layout` and `test_desktop`.

### Project recall

- The ZIP keeps its 16, 19, 25, 32 or 37 A WAV entries. The first WAV's `Sampi-v2` comment now accepts an optional `project` object (version 1). Existing tempo, sequencer, effects, levels and sample data stay in their original fields. `storage.prepare_bank` validates the whole candidate before `install_bank` changes the playing project. Legacy files fall back to launch defaults captured before the first load.
- `project_settings` owns the musical snapshot and its dirty signature. The control loop observes mixer-only changes at 10 Hz. Storage checks again at publication. Song sections save the pre-song mix. A single-keyboard audition can be saved but does not stop Program Change. Explicit startup flags have final precedence.
- `OutputLevel.poll_volume` accepts shell volume commands on file changes. The active project can otherwise keep its own master. Device-linked mode retains the existing startup safety limit. `config_schema.project_keys` separates project controls from persistent hardware preferences in both live menus. See `test_project_settings`, `test_config` and `test_hardware_volume`.

### Missing recording input

- `Bank.no_record_input` publishes a short-lived source hint even if a controller ignores the button's return string. Reconnecting clears it. A sequencer overdub and internal resampling still work offline. Test the screen with `test_standalone` and the transport chord with `test_record_play`.

### Slot presets

- `slot_presets` keeps single-pad files at version 1. Version 2 adds `layer-b.wav` alongside `sample.wav` and stores two pad snapshots, balance and octave in `settings.json`. Both files use the same `.sampislot` extension. Only the header is read when opening a preset's actions. Both WAVs are decoded and resampled outside the audio lock. The project generation, version, locks and recording state are checked again before publication.
- `preset_menu.SlotPresets` provides the terminal and four-button views. Double-layer recall requires two distinct pads and at least two voices. `EditHistory.remember_layers` combines the PCM and settings for both destinations with the previous Key Mode selection. Undo and redo publish both pads before switching the active instrument. `test_slot_presets` covers the old files, resampling, races, confirmation, damaged second recordings and project reload.
- `Pad.chord_setup` travels with a sample on copy, undo, project save and reload. `ChordPlayer.follow` switches between a pad override and the shared project values. Only changes to an attached pad edit its override. The optional `slot_chords` list sits outside legacy pad fields in the ZIP comment. See `test_slot_presets`.

### Named chord presets

- `preset_menu.ChordPresets` shares four-button and terminal actions. The strip opens it before acquiring the audio lock. The in-app load updates the live snapshot while standalone configuration loads into a draft. `chord_presets` writes only validated generator fields. Version 1 percentage files load in memory. New files use version 2.
- `preferences.apply` resolves the optional `chord-default.json` reference before explicit chord CLI flags. A faulty reference falls back to saved settings. Factory and user names are separate. See `test_chord_presets`, `test_config` and `test_panel_settings`.

### Envelope editing and polyphony

- `standalone.Panel.update_page` retargets an active Attack or Release display without bringing back an expired strip. The held arrow repeat remains tied to its source pad. `sampler_menu.edit_menu` follows a new pad during timed reads.
- `bank_render.Renderer` starts with calibrated peak gain only for a fresh mix. A single fresh Key Mode group can share the output with already attenuated sounds. Releasing the output guard there caused an abrupt gain jump. `LiveKeys` transfers the last sample of a stolen voice to an immediate replacement on that pad. Unused values expire at the next render. `test_key_levels` checks block boundaries, simultaneous hits and layer stealing. These are offline regressions. Confirm actual output on the Pi separately.

### Chord timing

- `bgwxchords.timing` uses bank BPM at dispatch and returns absolute millisecond offsets. The live path rounds at the sample frame. The sequencer still stores whole milliseconds for compatibility. The generator keeps the stored name `Roll` and displays Pre-roll. `chord_sync` is a note division. The Humanize grid is independent, and `upgrade_timing` translates the former percentage in older saves.
- `test_chord_timing` renders rolled notes and releases across callbacks and at fractional tempos, and round-trips timed sequences. The Arduino reference check uses the legacy timing explicitly.

### Key Mode in menus

- `Router.handle` passes Key Mode and playable notes from the navigating device through `Hub.dispatch` before the menu consumes its keys. Releases use their original device and key. The terminal reserves its Settings shortcuts and the desktop accepts K and notes while browsing. Check `test_local_hid`, `test_strip_preview` and `test_desktop`.

### Optional fine tuning

- `SampleTools` previews the measured cents correction independently of the editable root. `Source.fine_tune` writes `fine=-pitch.cents` and clears `root_note` and `root_cents` in one undoable settings edit. Reapplying it does not add another correction. Explicit Pitch and Key Mode offsets remain independent. No new fields or load-time analysis. `test_sample_tools` checks the preview, root voice speed after project reload, original PCM and existing absolute mapping.

### Sample library previews

- On the grid, a physical Sample library press waits for release. Navigate Up/Down consumes the press and queues a replacement. `LibrarySteps` coalesces rapid steps and keeps one reader. `Panel.poll` validates the request against the current pad, project, edits and playback before publishing the full WAV through `Library.install`. The two-second cue is independent of the scrolling preference. `test_library_steps` covers the held shortcut, saved filters, Undo, stale reads and controller releases.

- The panel debounces row changes for 80 ms. Its worker only decodes WAVs. The control thread checks the current highlight and bank token before handing audio to `Bank.audition_library`. New pad hits, stop, exit and bank changes win over stale reads. Automatic and manual library previews stop existing voices, loops, sequencer playback and FX tails. They refuse active takes.
- `WavPreview.browse` reads up to two seconds at the session rate. Short WAVs stay in memory. Load and Copy recheck the file identity and pad capacity before reading a full-length replacement for a long preview. The pad never receives a truncated preview.
- `sample_preview` defaults on and can change live. Projects store optional relative WAV paths in `library_files`. Presets carry the same reference on each layer. `Library` matches only indexed paths. Older pads can match by name and trimmed duration. A fresh take clears its old reference and can link to its successful export. The user file `last-sample.json` supplies the fallback for pads without a match.
- A second library press closes the browser. Physical note events use normal grid dispatch and release identities. The panel and nested terminal picker also observe the trigger count for MIDI and GPIO. `LibraryClosed` unwinds the terminal editor and the audition token prevents delayed WAV reads from replacing a note. Check `test_sample_library`, `test_library_steps` and `test_take_library`.

### Headless launch options

- The service supplies `--headless` and `launch_flags.setup` creates only `OPTIONS="--bank"`. The old installer forced loop sync and sometimes selected the first MIDI input. Only byte-identical installer files are migrated, with a private backup. A link or custom file stays intact. The saved sync default is off and the bank format is unchanged.

- System shows the running flags in the sampler and reads the service file as data in standalone configuration. Argument values stay out of the list apart from the two generic MIDI routes. Relaunching after a MIDI route edit clears conflicting MIDI flags. A reconnect address alone retains the selected ports.
- `test_startup`, `test_shared_config` and `test_loop_timing` cover migration, CLI precedence and muting active pitched and synchronized loops.

### Shared HID assignments

- Both Learn by action screens apply the edits from `keypad_config.learned_bindings` in one save. Page and absolute pad numbers match only on a single page. Manual bindings and per-device overrides remain independent. `calculator.piano_shortcuts` suppresses automatic HID notes for pads already on a custom key. Regression coverage is in `test_keypad_config`, `test_panel_settings` and `test_local_hid`.

### Wi-Fi wizard

- `wifi_menu` drives the same four-button flow on the hardware and in `system_tools.Terminal`. Scans and activation run on a worker. Cancel is selected first, including on the character LCD. The SSH session can still disconnect on a successful switch.
- `wifi_setup.Client` uses the existing python3-dbus dependency and a private system-bus connection. It lists managed adapters, gets saved profiles without secrets, deduplicates APs by SSID and protection, and activates existing profiles by UUID. New profiles use AddAndActivateConnection2 with volatile persistence, then Save after activation. Identity is rechecked before a switch. Recovery only cancels our failed attempt and requests the previous profile if appropriate.
- `test_wifi_setup` models the D-Bus service. `test_panel_settings` and `test_shared_config` test both entry paths, cancellation and masking. Pi verification still needs a local user with NetworkManager permission, an AP, and a reconnect after reboot.

### Hardware settings navigation

- `config_schema.Page.children` defines the same submenus for the terminal and four-button editor. `branches` indexes each breadcrumb. `leaf_groups` visits a shared editor once so the Pirate shortcut never duplicates search results. `all_keys` propagates draft markers to parent rows.
- External hardware contains screens, RGB, display options, speaker hardware, LEDs and battery monitoring. Buttons and GPIO contains Pirate mappings with the button mode first, CrowPi2 controls, pins, encoders and the footswitch. The previous Pirate shortcut remains. Terminal size lives in Interface.
- The preference keys, command-line flags and hardware setup checks are unchanged. `test_shared_config` and `test_panel_settings` cover navigation, Back, search, setup, saving and named audio output priority.

### Save and power controls

- The System restart menu in `restart_menu.py` is shared by the terminal and panel. In-process restarts use `AutoSave.request_restart` and the existing post-ExitStack relaunch. USB audio reset is optional, targets one verified device and uses noninteractive sudo. The new session consumes a single status message for Device checks. The original Audio menu remains interactive.
- External `sampi-config` checks the active user service PID and ALSA stream owners before stopping the unit. It starts the service again after the reset attempt. It cannot save a remote bank. Tests cover menu cancellation, stale devices, a simulated service, bank saves, closing streams and relaunch after reset failure. A real USB disconnect still needs hardware verification.

- `pad_navigation.Router` polls `hid_shutdown.Hold` for a single physical HID and rechecks the kernel's held-key state through the three-second countdown. A release, loss of focus or disconnect cancels. No new audio callback work. On-screen status takes priority over the grid, including a separate RGB matrix countdown.
- `Hub.configure_keys` checks the effective Copy, Paste and Undo bindings per keyboard. On capable devices, `Hold` waits for release before dispatching an ordinary Undo or Undo latest. The three-key hold consumes the modifiers and uses the same save checks as the four-direction shutdown. Test hardware rollover with the onscreen countdown and release early to cancel.
- `pi_power.Save` snapshots the path and version. The HID and small display use a save worker, then the active UI checks the original bank and writers again before requesting systemd poweroff or reboot. External `sampi-config` checks same-install sampler processes and never attempts to save another process's bank. No privilege or service changes.
- `test_local_hid`, `test_panel_settings`, `test_standalone` and `test_shared_config` simulate device events and stub systemctl. Test four-key rollover and the local systemd policy on hardware before relying on power controls.

### Local development updates

- The SSH path in `sampi-update` dispatches explicit dev installs to `update_task.py` before Git repair. A transient service runs the ordinary updater with `--foreground`. The user manager needs lingering to survive the last logout. Otherwise the system manager runs this single job as the calling UID.
- The worker writes a private log and atomic result in the user's local state folder. A lock distinguishes an interrupted job from a running one. Checkout locking covers concurrent terminal installs and is retained through recursive rollback. The SSH client can go away while the service continues.
- `test_update_task` uses local Git, a fake service manager and a simulated SSH hangup during setup. Actual sudo and systemd policy still require Pi verification. No login policy changes.

### BGWxChords timing and recorded attacks

- `bgwxchords.edit` and `timing` mirror the library's amount controls
  and timing grid. `ChordPlayer` computes each pattern once for both layers.
  Timed release of physical keys is an optional Sampi control. The local
  Korg reference released the whole chord together by default.
- `Envelope.delay` counts down in output frames. A pending voice consumes
  its usual polyphony slot. `_mix_keys` starts partway through a block,
  advancing neither the sample nor envelope before onset. Physical releases
  cancel pending tones. Terminal one-shots have no key-up and finish their roll.
- Sequencer gates are measured from each actual onset. `sequence_notes`
  preserves the five legacy fields and writes optional `Sd` ZIP extra
  fields for strum offsets in position order with a length and CRC check.
  Nothing is added to ordinary banks. Verified reading a timed 64-step
  bank using development `35d031b`, which ignores timing.
- `test_chord_timing` covers callback boundaries, early releases, shared
  notes, both layers, dense banks and damage. `tools/verify_bgwxchords.py`
  compared 126,376 pitch sets, 4,250 button and key states and 144 Korg
  attack patterns with the local Arduino source. No compiler is needed on
  the Pi.

### Chord settings strip

- `grid_keys.control_items` uses `key_strip.chord_items` to show the same
  relevant fields as `Sampler → Chords`. Navigation stays in Key Mode, so
  pads can audition edits. Leaving Key Mode or arming clears the substrip.
- `bgwxchords.harmony` selects interval quality before black-key transpose.
  Korg defaults to 0 semitones on both rows. Explicit saved presets override
  the new default. Tests cover live four-way controls, the terminal, panel,
  pitch sets, settings persistence and the original Scale Keys sequence.

### Korg keyboard transitions

- `ChordPlayer._plan` allows displaced gated voices back on key-up from the
  same controller, channel and instrument. Shared pitches continue from their
  existing playheads. Disconnect, one-shot and ordinary poly rules still apply.
- On a new Whole chord attack, a delayed shared pitch uses one voice.
  `Group.press` keeps its sounding playhead in `Envelope.overlap`.
  `_mix_keys` renders up to the scheduled frame, then starts the new attack
  inside the same block. `restart_by` identifies which roots can cancel
  that attack early. The sequencer keeps the previous gate in `_Take`
  until the delayed hit is resolved. No timing data format change.
  See `test_chord_timing` for waveform and replay comparisons and
  `test_local_hid` for overlapping two-layer chords under the voice limit.
- For a Korg HID tap released before its first render, `Group.release` gives
  the envelope 10 ms before release. Physical ownership ends immediately.
  `test_local_hid` covers batched input, old release tails, overlapping
  layers, panic and disconnect. `test_bgwxchords` also checks source isolation.

### Pad toggles and level preview

- `Bank.trigger` toggles saved and live loops alike. `loop_ready`
  remembers a paused live loop until restart, explicit stop, mode change
  or sample replacement. The Key Mode branch still runs first.
- `Bank.change_level` uses the same held-key and cut-preview paths as
  trim edits. Tests cover sync, level changes, key releases, replacement
  and pinned starts in `test_loops`, `test_cut_preview` and `test_key_mode`.

### Sample library destinations

- `sample_library.Library.load` commits the decoded preview against the
  selected pad, bank and version. Paste and Load increment `load_generation`
  to return to the grid, use the import undo path and bypass clipboard prompts.
  Path imports, USB files and ordinary clipboard actions are separate.
- `play_pad` selects empty slots and plays populated ones. `Router.handle`
  accepts pad, page, Copy and Paste events from the navigating device.
  See `test_sample_library` and `test_panel_tools`.

### Polyphonic peak recovery

- `PeakGuard.apply` uses a 300 ms hold on polyphonic blocks with near-peak
  refresh and slower recovery. Single voices retain the 20 ms hold and
  normal ramp. `bank_render` passes the same flag to the stereo output
  and resampling guards. No extra block, sample format or FX change.
- `test_key_levels` includes a loud four-note Korg chord, a two-layer
  case, recovery and a full second of overlapping wet effects. These
  are offline PCM checks. Verify speaker distortion and CPU on the Pi.

### Envelope preview

- `Controls.envelope_preview` lets the menu owner play mapped notes only
  while editing an envelope. The regular attack and release paths keep
  the identities of physical keys and terminal taps. The dialog sets
  `envelope_slot` only for the Envelope tab, outside text entry.
- `Panel.update_page` extends the existing Attack or Release overlay for
  the same Key Mode instrument. Other strip controls keep normal grid
  return. See `test_strip_preview` for audio, key-up and menu coverage.

### First Piano note

- `piano_start` is a live Interface preference. Auto (-1) follows the
  Key Mode root. The picker leaves room for the octave switch. Higher
  starting notes from older layouts remain visible. Guard unencodable
  sequencer offsets and chord inputs before capture in `Bank.trigger`.
  `Bank.trigger` offsets local pitched presses after resolving the target
  pad. MIDI notes and sequencer pitches remain absolute.
- `pad_layout.grid` shares `bgwxchords.melody_key` with Korg. In Korg,
  draw the input keys before transpose and the separate sounding pitches.
  `test_piano_layout` covers A3, Korg with transpose, MIDI, learning,
  recording and all twelve keyboard shapes on small screens.

### Key Mode and mapped controllers

- Changes to Layer balance or either transpose call `Bank.preview_layers`. Strip navigation, reads and repeated identical CC values leave playback alone. Held voices keep their release identities, including Korg owners, physically held short notes and latched terminal gates. `Bank._pitch` and `ChordPlayer._sync` retain the latest layered attack as pitches and velocities, outside the audio callback. With no keys held, two private groups play those notes or the root for up to 750 ms plus a 5–50 ms release. These never enter the sequencer or controller key tables. Playing a key replaces the cue. Changing pairs or stopping clears the remembered voicing.
- `test_layers` and `test_midi_navigation` check audio, key release, CC routing and cleanup. The Arduino integration note is `SAMPI_LAYER_BALANCE.md` in the separate bgwxmidichords library. Its default CC22 selects the preset. The optional CC58 strip mapping passed a full 0–127 sweep through both software paths. No defaults were remapped.

- `grid_keys.control_items` and `key_strip` build the active Key strip.
  With two pads, transpose A and B belong to the individual pads. A paired
  change clamps the **delta** so neither exceeds ±24 semitones. Both pads
  are one `Bank.edit_layers` undo entry. `Bank._finish_pad_edits` previews
  both pads after applying a paired transpose or its undo.
  `panel_strip.LayerPitch` shows both positions. Editing B previews B's
  waveform without changing selection. Layer balance is session state.
  It attenuates either layer with a short ramp. Step recording captures
  the mix on each note. Chord controls follow the current preset.
- A release must match its original HID, MIDI port or desktop key even
  after a mode change. Key loop needs held key ownership after a short
  voice ends. The guard in `pad_navigation.Router` keeps a playing key
  from becoming a delayed menu command. `Bank._restart_held` waits for
  both new pad policies. `LiveKeys.retrigger` gives the newest held
  pitches priority as pairs so voice limits cannot reserve every voice
  for A when only B is audible. Test with `test_layers`, `test_local_hid`,
  `test_strip_preview` and `test_key_voices`.
- `keypad_config.DuplicateKeys` builds a review of the shared keypad
  assignments. Page and absolute pads coincide on a single page. Apply
  only the confirmed removals. Device overrides and MIDI are separate.
  `controller_hints` reads the held controls and bindings for the overlay.
  A higher-priority menu, confirmation or recording status stays visible.

### Bank data, sample editing and transport

- `control_page.Page` shares the editable pages between terminal and
  standalone controls. In `sequence_pages` and `sequencer` a ratchet
  subdivides one step. Chance is decided once for the burst. Old events
  default to one hit. `Section` stores pattern, repeat count and optional
  mute recall. The transport takes a snapshot of the song on start and
  restores the prior mix on stop. See `test_song` for dense banks and
  timing with swing and external clock.
- `edit_history` orders bank and sequencer edits by their stamps. Each
  stack holds up to 32 changes. Older PCM snapshots have a 16 MiB budget.
  Edits to the same knob coalesce for 0.5 s. Preserve the current lock
  on metadata undo. Sample locks, system settings and exports are outside
  the timeline. See `test_edit_history`.
- `sample_tools` handles previews and explicit commits. `pad_audio.Source`
  detects changes to the underlying sample before an edit. Chops reserve
  empty, unlocked pads. Pinning loop points leaves playback mode alone.
  Optional `sample_roots` bank metadata applies only to pitched playback.
  `LoopPass.feed` copies one cycle from the existing input into a prepared
  buffer. Analysis, resampling, mixing and comparison preparation stay off
  the callback. Keep and discard are separate actions. A stopped or
  retriggered loop can reuse the same PCM. `LoopPass.check_review` also
  verifies the envelope before comparing or keeping a take. See
  `test_sample_tools`.

### Displays and feedback

- `live_dashboard.snapshot` combines current key and sequencer pitches,
  voice counts, meters and cached `WarningMonitor` readings. Sample load
  outside the audio lock. `Ctrl+F` switches terminal views. Dashboard
  is selectable as the default screen page. See `test_live_dashboard`
  and `test_controller_hints`.
- `midi_feedback.Feedback` is opt-in. The renderer marks a pad in
  `led_hits` for short sounds. The feedback worker snapshots the state,
  releases the lock, sends only changes, retries the selected output and
  clears its lights on shutdown. Do not select arbitrary MIDI outputs.
  See `test_midi_feedback`.

### Checks on a physical Pi

1. Recheck a mapped USB and a Bluetooth keyboard. Hold a key until a
   short sample ends. Turn Key loop on, wait for multiple repeats and
   release. Try both layers, a chord and a low voice limit. At B only,
   confirm the held pair is still audible and stops on release.
2. Tune A to 0 and B to +12, then move both to −2 and +10. Verify the
   strip, LCD and OLED labels, save and reload the bank. Choose both pads
   again. The tuning should persist and the balance should be centered.
3. Compare a microphone and a Bluetooth overdub with monitoring as needed.
   Check alignment, cancel, keep and undo. Watch warnings on the Zero 2 W.
4. Use a controller with a dedicated light input. Confirm its velocity
   or CC palette, short hits, reconnect and cleanup. Verify that unrelated
   MIDI outputs receive nothing.

### Shared keypad learning and Piano

- **MIDI & Controllers → USB HID → Shared keymap → Learn all sample slots** shares the
  `keypad_config.SlotLearner` draft between `sampi_config.calculator_menu`
  and `panel_settings.Settings`. It assigns absolute `Play slot N` actions.
  One draft follows the chosen size or, on Auto, the current project and layout.
  The wizard only updates the pressed keys. Named keymaps, per-device
  overrides and the independent MIDI and terminal shortcut maps stay intact.
- The terminal keeps `key_reader` open between prompts. It handles raw
  HID presses before terminal translation and filters local echoes. The
  panel uses the existing `learn_key` input route without blocking the
  sampler. A repeated physical Esc, terminal Esc, panel B or 15 seconds of
  inactivity open the options. The first physical Esc is assignable.
  The review supports individual retries. Apply calls the in-app save path
  once. Outside Sampi, Apply stages the draft for S to save.
- `pad_layout` owns the five project sizes. Use `bank.slot_count` for lanes,
  `grid.size` for one page and `grid.pages` for paging. Preserve the
  16-step sequencer page, 16 MIDI channels and the 4×4 hardware matrix.
  `Bank.resize_slots` extends the existing audio rows and playback state.
  Changing the layout never removes audio. Loading another bank resets
  per-slot state and can restore 16 slots outside Piano.
- `project_files.archive_slots` accepts complete sets for each size. Saving an
  old bank after only trying Piano retains its original file layout.
  Extra audio, pad settings, levels, sequencer events or mute groups
  require the extended bank. Earlier builds cannot load that bank. The
  read and write limits for recorded notes and steps use the archive size.
- `midi_settings.note_ranges` fits saved ranges to the active slot count
  on input and in the UI. With 19 slots, default play spans 48–66 and
  loop spans 67–85. CC77 spans the active count. Gamepad groups end
  at the last pad of the active project. The final three computer keys are `/`, `'` and
  `\`. Press `"` for monitoring on Piano.
- Tests cover staged learning, cancellation, timeout, duplicate keys,
  releases, gated audio, recording through pad 37, clipboard edits, USB import,
  MIDI and a dense four-pattern 64-step round trip. See `test_keypad_config`,
  `test_panel_settings`, `test_piano_bank`, `test_piano_layout` and
  `test_desktop`. Local checks also exercised a curses pseudo-terminal
  and a bank round trip through `84884ab`. Physical Pi controllers, SPI
  LCD, OLED and RGB matrix still need a hardware check.

### BGWxChords in Key Mode

- The reference is BGW's local `bgwxmidichords` Arduino library, version
  0.9.2 in `library.properties`. Sampi implements its five performance
  presets and 17 scales in Python. The Pi needs no Arduino, C++ toolchain
  or additional Python packages. This integration drives sample voices.
  Firmware, web configuration, external MIDI output, Slide expression
  and scheduled Roll or Humanize timing remain outside its scope.
- `bgwxchords.py` owns pitch generation, preset order, setting metadata,
  button actions and MIDI defaults. Sampi reserves CC20–24, uses CC25
  for voicing and CC27 for preset selection, and retains the BGW chord
  buttons on CC36–43. Existing Sampi assignments win on upgrade. The
  sampler's press threshold is 2. Open **H → Chords** for the active map.
- `bank.Bank._pitch` routes Key Mode and the keyboard side of a split
  into `chord_player.ChordPlayer` after recording and slice checks. It
  runs on input or settings events under the existing bank lock. Generated
  keys keep the source and MIDI channel for pitch bend and disconnect.
  A shared pitch keeps playing until its final owner releases it. Newer
  roots take priority at the voice limit, with both poly layers kept
  together where possible. Mono and Legato follow the mapped root.
- `Bank._pitch_voice` sends the actual pitches through the existing
  envelopes, sequencer and playback engine. Recorded pitches replay
  directly even when Chords is disabled or the scale changes. No bank
  format, audio callback or OS audio routing changes are required.
  The Piano grid marks the played key and highlights generated notes.
  Chord labels use the available width on both graphical displays.
- `Sampler → Chords` and the live `Sample → Key Mode → Chords` shortcut share the same
  settings. The enable switch defaults off. Settings persist globally,
  while MIDI, mapped performance buttons and `--[no-]chords` affect the
  session. The terminal has no key-up events, so CC Gate requires MIDI
  or a local mapped controller. CC Hold works with taps.
- Run `python3 -m unittest test_bgwxchords` in the development environment
  for note lifetimes, recording, split/layer handling and mappings. Other
  integration tests cover the CLI, settings, TUI and simulated LCD/OLED.
  With a trusted local copy of the Arduino library and a C++17 compiler,
  run `python3 tools/verify_bgwxchords.py /path/to/bgwxmidichords`.
  It builds in a temporary directory, calls the original public API and
  compares sounding pitches with timing off. The local run matched
  126,376 pitch sets and 4,250 intermediate key and button states.
  Onset timing and Pi CPU load require separate measurements.
- Hardware checks still needed. Use a gated Poly pad with Key loop, launch
  `sampi --key-mode 1 --chords` and overlap roots with sustain held. Check
  that releasing the last key and pedal clears the voices. Try Korg, CC Gate
  and CC Hold with a controller, change the scale live, unplug during a
  chord and check the warning monitor at the Pi's usual block size.
  Verify the chord label on the actual display.

### Hold Copy or Paste and tap a pad

- `controllers.Hub` checks the source and physical key before routing a pad.
  `calculator.LocalPad` accepts an ordered release already queued behind the
  hit. A missing release, device removal, remap or menu transition must never
  leave Paste armed. Keep this check outside the render lock.
- `terminal_ui.Controls.hit_slot` resolves the addressed slot before playback,
  Key Mode and recording. Editing uses the normal clipboard, lock, undo and
  optional confirmation paths. The library still copies a highlighted WAV.
  Over SSH use the Pad menu, including for empty destinations. A local HID
  retains its physical key handling even if the TUI runs over SSH.
- Regression coverage lives in `test_local_hid`, `test_navigation_devices`,
  `test_sample_library` and `test_workflow`. The full 1,332-test suite passed
  on the Mac. Physical controller testing on the Pi remains separate.

### Loop on the four-way control strip

- `grid_keys.control_items` resolves custom Loop to Key loop in explicit
  Key Mode. A separate Key loop priority wins. Split MIDI alone leaves the
  pad latch available. `strip_position` keeps the matching control selected
  across mode switches, live layout changes and session restore. Stopping a
  live loop retains the switch until browsing away or changing pads.
- `Bank.apply_pad_settings` retires the previous voices on a loop change.
  `LiveKeys.retrigger` restarts the held pitches together when Key loop
  turns on. A terminal note still sounding can switch to tap-to-stop.
  The pad latch, sequencer hits and other pads stay independent.
- `Controls.strip_arrow` forwards blocked edits to the standalone display.
  See `test_strip_preview`, `test_key_voices` and `test_plug_play`. On a
  keypad, check Up/Down in pad mode and with one or more pitched keys held,
  then release the keys and verify silence.

### Longer sequencer patterns

- `Sequencer.lengths` contains four playback lengths, each 16–64 steps
  in whole bars. `bars` retains the backing steps when hidden. Length changes
  use the existing undo stack. An overdub stays one group across page wraps.
- `sequence_ui.Editor` and the standalone `steps` tool share a per-pattern
  edit page. Playback screens use `display_window` independently. Accents
  and count-in still use one bar. Internal and external clocks share `advance`.
- `sequence_notes.separate_pages` stores later hits as bounded ZIP extra
  fields. The sequence comment holds the length list, payload byte count
  and CRC. Existing WAVs, comments and first-page notes retain their format.
  Older builds read only the first page and drop the extra data on resave.
  `read_pages` validates the payload before the normal sequencer checks.
- `test_sequence_pages` covers boundaries, chain changes, MIDI clock,
  recording, count-in, undo, page selection, dense banks and corrupt data.


### Two-sample Key Mode

- `Bank.key_mode_button` collects up to two pad numbers while held.
  `Bank.set_key_layers` also handles the terminal Ctrl+K picker. This is
  session state. Ordinary edits target the first pad. The Key Mode strip
  can also edit B, change both transposes or set both Key loop switches.
- Each note uses two existing per-pad groups. `key_voices.layer_key`
  preserves the controller and channel prefix and gives the second voice
  independent gate and sequencer ownership. A split channel can hold a
  layer across a target change, so release uses the original key identity.
- `test_layers` covers sustain, disconnect, voice stealing, the two-pad
  display, terminal gating, recording, trim preview, Undo and sample output.


### Full-mix WAV recording

- `performance_wave.toggle` handles terminal, panel and mapped controls.
  `sampler.render` supplies the final PCM and linked hardware level. The
  writer copies each block into its bounded queue with the channel count
  used for that block. File work stays on the writer thread.
- `mix_dir` is a user setting in Storage. The filename is fixed at start.
  `PerformanceWave.poll` reports completion from the control loop after
  the WAV header and file are finished. Normal shutdown joins the writer.
  Audio-only diagnostic mode ignores the file recording binding.
- `test_plug_play` compares the exported samples to the simulated output
  callback. `test_performance_tools` checks mono, mixer gain, delayed disk
  access, failed writes, retry and changing folders while recording.

### Held-note trim preview

- `LiveKeys.down` remembers live note pitch, velocity and name across
  natural sample ends. `retire` removes a finished renderer group. Explicit
  `clear`, key up, voice stealing and disconnect also clear held state.
  `Bank.trim` replays the held notes directly without recording sequencer
  hits. Terminal taps without releases use the regular cut cue.
  See `test_cut_preview` and `test_key_voices`.

### Piano layout

- `pad_layout.PianoLayout` defines a single page of 16 keys from C to D♯.
  `position` offsets the seven upper pads by half a column. `pad_rect`
  preserves each display's pad proportions and supplies the same bounds
  for desktop clicks, LCD progress indicators and graphics. The TUI uses
  `interface.pad_attr` and the graphic LCD uses the usual RGB snapshot and
  selection outline. The 8×8 matrix uses 2×2 LED blocks in sample order.
- Piano pads show numbers without computer-key labels. Help and action
  search still show the keyboard bindings. `PianoLayout.slots` keeps all
  16 positions visible even when `sounding` returns -1 for no active note.
- `pad_layout.grid` returns 16 pitched keys in Key Mode. Labels follow the
  MIDI root, pad transpose and octave. Voice names drive chord highlights.
  Arming a recording brings back the numbered pads as destinations.
- `Controls.piano_key` uses page actions for playing and recording. The
  layout overlays unshifted terminal keys only on the grid. L, period and
  semicolon extend the first 13 keys. Shift+L and Ctrl+E keep Loop and
  Sequencer accessible. SDL uses Ctrl/Cmd+L for Loop. The HID reader
  tracks held keys across menu and layout changes, lets modifiers through
  and gives explicit mappings priority.
- `test_piano_layout` covers keyboard input, display sizes, chord
  feedback and recording. See `test_local_hid` for release and echo cases,
  `test_desktop` for mouse and keyboard events and `test_panel_settings`
  for live settings and persistence.

### Headless audio recovery

- `standalone.Panel` exposes the offline shortcut while the idle output
  warning is visible. `pad_navigation.Router` handles Navigate Right on
  press. Menu ownership and the audio worker keep their usual lifetimes.
  Active strips and mirrored keypad dialogs take priority over status messages.
- `test_plug_play` drives the headless sampler with a missing saved USB card
  and a remapped numpad, then reconnects the card under a different ALSA
  index while the Output page is open. The test uses simulated audio and HID.

### Mapped pad clipboard

- The shared actions include Sample library, Copy pad and Paste pad.
  `samples.copy_wav` keeps the immutable preview PCM in the pad clipboard
  with a `None` source slot. Panel tools and the terminal browser share
  this code. `test_sample_library` covers disk changes, an active HID
  navigation owner, invalid files, repeat paste and locked pads.
- Paste and Duplicate are immediate unless `confirm_paste` is enabled
  under Sampler → Playback. The optional panel prompt captures the slot
  and bank version. `samples.edit` still enforces locks and undo.
- `pad_navigation.Router` allows the default Enter to confirm that prompt
  without starting a recording. Test learn/save in `test_keypad_config`
  and button input, undo, cancellation and stale edits in `test_navigation_devices`.

## December 28 sampler changes

The eleven postponed ideas are in [Sampi-Later.txt](Sampi-Later.txt)
and [TODO.md](TODO.md). The numbers in that section belong to this
review only.

### Returning to the grid after a bank load

- `storage.install_bank` increments `Bank.load_generation` only after a
  successful live switch. This includes reloading the same ZIP, importing a
  USB bank, restoring history and MIDI Program Change. Startup restore,
  previews, edits and Save As leave this session counter alone.
- `terminal_ui.run` skips the parent menu when the counter changes.
  `Panel.sync_bank` closes the display tools and clears temporary views
  before the next pad press. Keep the check after the tool key as well as
  in the display poll so the keypad immediately releases the menu.
- Storage checks for unsaved settings before switching banks. Opening the
  previous or next bank defers any saved launch edits until a manual restart
  or the next launch. A failed switch leaves the user in Storage.

### Deferring a restart

- `bank.restart_settings` keeps the saved launch changes. The session-only
  `bank.deferred_restart` set records which changes the player acknowledged.
  `runtime_config.AutoSave.offer_restart` controls the automatic question.
  A successful new edit clears the deferral for that key. Manual restart
  still checks for a busy sampler, newer settings and an unsaved bank.
- Cancelling a manual restart returns to the previous menu. Cancelling the
  automatic prompt finishes leaving Settings. Tests cover both paths and
  moving between terminal and standalone settings during the same session.

### Keyboard/Pad Channel split

- The opt-in `channel_split`, `pad_channel` (10) and `keyboard_channel`
  (0 = all others) are global preferences. Both front ends filter out the
  reserved channel. The CLI and preference loader validate the same ranges.
  Use `Runtime.apply` for live edits. Existing device profiles filter first.
- `MidiRouting.note_route` receives zero-based channels. It routes Note On
  after Learn, with Note Off and velocity zero always going to the original
  owner. Keyboard notes bypass the armed-pad handler. Mapped pad notes stay
  on the original play/record and loop paths. Other MIDI messages are unchanged.
- `Bank.last_played_slot` changes on a real pad or loop start. Bank loads
  clear it. `key_slot` drives the indicator. `chromatic` still means a local
  Key Mode lock, so the pad strip and keypad stay usable during a split.
- `LiveKeys` owns one active voice group per sounding pad. Each has its
  own envelope, mono fallback, pan and gain protection. Rendering uses a
  cached tuple of active groups. The polyphony budget is shared with the
  sequencer. `test_channel_split.py` covers audio, releases, sustain, Learn,
  recording, disconnection, loop switching and sequencer capture.

### Empty bank creation

- `storage.new_bank_path` reserves the active filename even before its first
  save. `create_empty` uses exclusive publication for both local and USB storage.
  A live switch rechecks the expected project and edit version. Failed loads
  remove only the newly created file and leave the current bank in memory.
- `sampler_menu.new_bank` serves the terminal picker and running settings.
  `panel_tools` suggests Bank 01, Bank 02, etc. Both use the normal bank
  switch and grid return. Offline configuration writes a ZIP immediately and
  stages the startup path for an explicit settings save.

### Speaker switches and offline recovery

- A saved `pirate-dac` priority with the Bonnet overlay still active left the
  output in reconnect mode. An ALSA name identifies a loaded driver. It does
  not reliably identify a newly fitted physical board.
- `audio_settings.select_priority` checks only the chosen speaker and its
  dependencies on the Pi. `hardware_setup.inspect` and `speaker_boot.replace`
  handle confirmation, verified backups and protection of custom overlays.
  No boot edits run in the sampler's startup or recovery path.
- `speaker_boot.diagnose` shares the ALSA matchers with `hardware.speaker_output`.
  `audio_status.refresh` checks the driver only while a dedicated board is
  offline, outside the audio callbacks. An explicit output bypasses that check.
- On a Zero 2 W, switching the managed Bonnet block to the Pirate driver and
  rebooting restored the service-owned 48 kHz PCM. Verify actual sound at the
  speaker separately. Tests use synthetic firmware and never change the Pi.

### External hardware and playback

- **Hardware → External hardware** keeps the `audio` key, choice IDs and
  `sampi-audio` arguments. Save checks the selected driver even when a USB
  adapter is pinned. Choosing Auto leaves previously installed drivers alone.
- Resolution order is CLI, named Audio output, then the rule for Default.
  `audio_settings.uses_speaker` gates dedicated I²S selection, channel count,
  Pirate mono processing and the board repair warning. Test both launch and
  reconnect. A missing named card must stay offline until it returns.
- The guided audio test offers the enabled board as Default alongside named
  outputs. Status relabels old snapshots in memory without touching disk.

### Optional device master volume

- `alsa_link` defaults to false. It shares the mixer override and startup
  preferences. `hardware_volume.DeviceVolume` replaces the ordinary volume
  watcher when linked. It coalesces changes and writes only playback levels.
  `audio_recovery.AudioStreams` reports loss and the actual reopened device.
  `audio_status.route` and the warning screen expose the current link state.
- The output callback bypasses software gain after the device takes over,
  except at zero. `PerformanceWave` applies any missing gain on its writer
  thread. The standalone demos and audio-only diagnostic mode skip the link.
- Tests use simulated mixers and PortAudio streams. Check a physical card
  with `sampi-volume 15`, then try the master CC, zero, a USB reconnect and
  an output without a playback mixer. Check capture gain and mute separately.

### Install hardware from Settings

- `hardware_setup.py` maps enabled devices to packages shared with `pi_setup.py`.
  `requested(values, previous)` limits normal saves to newly selected hardware.
  Omit `previous` to check an existing installation. Keep checks read-only
  and require confirmation before calling `execute`.
- `sampi_config.py` uses a preflight in `runtime_config.persist` so a new input
  can be set up before a live switch. `panel_settings.py` runs checks and
  installs on a worker with noninteractive sudo. The display checks the
  draft again before saving. Later system failures can leave installed
  packages in place. Retry the setting after correcting the cause.
- Only intact Sampi boot blocks can switch. `speaker_boot.py` verifies a
  backup before overlay or bus changes. A Pi reboot remains manual.
  `test_hardware_setup.py` simulates commands and boot files. Terminal and
  physical button flows are in `test_shared_config.py` and `test_panel_settings.py`.
  Test package installation, reboot and physical devices on a spare Pi image.

### Adafruit Speaker Bonnet

- `audio_settings.SPEAKER_PROFILES` controls the dedicated output override.
  `hardware.speaker_output` requires one stereo hardware PCM. The Bonnet
  matches MAX98357A or an existing Adafruit VoiceHAT setup. Only Pirate Audio
  uses `speaker_mix`. A one-launch `--output` bypasses the board profile.
- `pi_setup.py` calls `speaker_boot.py` on explicit speaker setup. The helper
  validates before package installation, then rechecks before writing. Only
  exact Sampi DAC blocks can switch. Backup and staging use the boot volume.
  Routine updates and `sampi-audio` leave firmware unchanged. Selecting a board
  in `sampi-config` can now offer firmware setup.
- `test_speaker_boot.py` uses synthetic boot files. `test_audio_formats.py`
  covers the output callback, independent mic, virtual capture, setup and
  `sampi-demo --stereo-test`. The Pi boot config passed an in-memory round
  trip. Physical Bonnet playback still needs an attached board.

### Numpad navigation recovery

- `LocalPad.key_held` checks the original device's active keys when a repeat
  is due. Pending releases keep the order of quick Up + Down chords.
  `SYN_DROPPED` reopens the input and clears its gates and navigation state.
  In `pad_navigation.Router` an externally closed menu releases navigation
  ownership. One uninterrupted repeat ends at 15 seconds. The tests in
  `test_local_hid.py` cover missed releases, stale shift, queue overflow,
  menu focus, controller errors and a controller that keeps reporting Down.

### Bluetooth gamepads and the 8BitDo SN30 Pro

- `local_hid.Discovery` classifies event devices by capabilities.
  `gamepad.Decoder` converts button, hat, stick and trigger reports to
  ordinary down/up controls. It merges duplicate reports and releases
  controls on lost-event recovery through the existing Hub disconnect path.
  Keep gamepads outside the numpad grab, passthrough and terminal echo logic.
- The [8BitDo mode instructions](https://support.8bitdo.com/Manual/sn30-pro/)
  and Linux mappings for [B + Start](https://github.com/libretro/retroarch-joypad-autoconfig/blob/master/udev/8Bitdo_Pro_SN30_BT_B.cfg)
  and [X + Start](https://github.com/libretro/retroarch-joypad-autoconfig/blob/master/udev/8Bitdo_Pro_SN30_BT_X.cfg)
  inform the button normalization. Firmware, aliases and kernel drivers can
  differ. Use `sampi-gamepad` with physical hardware to validate the layout.
- `controllers.Hub` keeps one four-slot offset per connected gamepad.
  `pad_navigation.Router` handles the strip and menus. The existing Controls
  and Bank paths handle gate, Key Mode, recording and sequencer actions.
  No gamepad I/O runs in an audio callback.
- `numpad_wizard` uses the existing BlueZ pairing session. Only an event
  from the chosen Bluetooth controller completes the test. The Gamepad
  section loads legacy button overrides separately from saved numpad maps.
  The two input families share evdev and the trusted reconnect worker.
- Tests use simulated Linux events and BlueZ responses. Verify the actual
  buttons, standby wake, reconnect, clip recording and sound on the Pi.
  Check `test_gamepad.py`, `test_local_hid.py`, `test_grid_keys.py`,
  `test_numpad_wizard.py` and `test_pi_setup.py`.

### USB sound card selection and reset

- `audio_settings.PROFILE_NAMES` supplies menu labels. Profile keys and the
  precedence in `hardware.select` are unchanged. `sampi-audio` and the offline
  status page describe next-launch choices. Use live Audio status for actual streams.
- `usb_audio_reset.py` is a standalone CLI shared by the terminal Audio menu.
  It matches ALSA PCM cards to USB bus addresses and checks the port, USB IDs,
  serial when available, and open substreams. Avoid resetting by product ID.
  The same ID can describe several identical adapters.
- An in-session reset passes the confirmed card in `runtime_config.Restart`.
  `relaunch` runs the reset after stream teardown and restarts even on failure.
  No subprocess, USB scan or privilege prompt runs inside an audio callback.
- `test_usb_audio_reset.py` uses simulated Linux devices. `test_shared_config.py`
  covers both menu paths. The read-only Pi list check saw an output-only Realtek
  card both idle and busy. A physical reset, audible playback after the reset
  and mixer restoration still need an on-device check.

### Audio status and reconnects

- `audio_status.automatic` records which choices came from Auto before
  device and format selection. `audio_status.route` reads the opened
  streams for both `sampi_config.audio_overview` and `Panel.audio_details`.
  A device alias can be expanded from the process's own ALSA descriptors
  when there is exactly one matching card and PCM in that direction.
- `audio_status.refresh` runs on the control loop. It updates the per-user
  `last-audio` display snapshot on a route change with a live output.
  The separate configuration command labels this as the last opened
  route. Keep it separate from `working-input` and `working-output`,
  which can affect startup. Reopening a USB stream updates the card
  number from the unique match after the stream opens. A live switch
  back to Mic updates only the input side of the warning monitor.

### Mixer and Key Mode

- `Bank.render` mixes live and sequenced instruments in floating point.
  The resampling tap after FX has its own gain protection. Click and
  `Inputs.mix_monitor` join after that tap. `finish_output` uses one linked
  peak guard for the final signal before PCM conversion. `gain_label`
  holds the strongest recent reduction briefly. Record only monitoring
  leaves the silent fast path available between takes. An active effect
  tail still renders.
- `key_voices.Group` owns the pitched voices and the held-key stack.
  The live group uses controller identities. Sequenced groups use pitch
  offsets per pad. Mono retriggers, Legato preserves the playback
  position and envelope, and glide integrates speed over each block.
  `Bank._mix_keys` handles interpolation, panning, held loops and releases
  for both paths. Existing pads load as Poly with glide and Key loop off.
  `storage.py` keeps the optional `key_settings` metadata beside the
  legacy pad dictionaries.
- `grid_keys.control_items` selects the factory strip for normal, loop
  and Key Mode pads. User layouts keep their order and the record strip
  still takes priority. The TUI, panel, HID and CC controls use these
  same definitions.

### Sequencer playback and storage

- `Sequencer.capture` keeps up to 16 pitch offsets per step and pad.
  Replaying an offset replaces that pitch. `release` and `finish` close
  pending gates on key-up, sustain release, disconnect or transport stop.
  Duration is stored in millionths of a sixteenth note. Internal rendering
  splits blocks at releases. External clock advances by one sixth of a
  step per MIDI tick. Pitch bend is sampled at note-on.
- `sequence_notes.py` validates recorded performances against the step
  table. Individual note data lives in chunked comments on WAV members
  3–16 of the existing ZIP. The sequencer comment declares the number
  of recorded steps so a missing first chunk fails validation too.
  All 16 WAV member names and the representative legacy step remain.
  An older build sees a single hit and will discard extra note data
  if it resaves the bank. Use a copy when testing an older build.
- The step editor's pitch and velocity locks affect the whole chord.
  Undo keeps the prior chord and its note lengths together.

### Waveform views

- `waveform.Window` uses an exclusive stop frame. Position End and Loop
  end at the last retained frame. `marker_window` and `strip_window`
  bound the preview to the actual clip. `preview` still scans PCM outside
  the audio lock. Fine adjustments in the TUI use a three-second view
  independent of manual zoom. The standalone editor stores the last
  adjusted edge in `Panel.wave_focus`.
- The locator in `panel_draw` uses the whole sample length while the
  waveform markers use the visible window. This matters when the far
  edge is off-screen. Recording continues to use the full take.

### Verification

Run the focused checks from the project directory.

```bash
python -m unittest test_audio_status test_audio_recovery test_mix_levels test_key_voices test_sequence_notes test_marker_zoom
```

On a Pi, confirm the reported ALSA device across USB reconnects, compare
a held chord with its recorded playback on the same bank, and check
the fine marker and locator on the connected display. Check **W** for
audio warnings during a dense performance. Desktop simulation cannot
establish USB timing, Bluetooth stability or Pi callback headroom.

## Twelve-pad grids

- `pad_layout.LAYOUTS` lists columns first. `4x3` has four pads across and
  `3x4` has three. Both default to bottom left when selected in either
  settings editor or Pad appearance. A later First pad corner edit persists.
- Page two has pads 13–16. In `3x4`, pad 16 sits above 13 by default.
  `Layout.turn` preserves the column and moves to the nearest occupied row
  on a short page. The 3×3 keypad retains its existing last-pad fallback.
- `calculator` and `grid_keys` expose page positions through 12.
  Absolute slots, MIDI note order and the physical 4×4 button matrix keep
  their original numbering. See `test_calculator`, `test_panel_tools`,
  `test_panel_settings` and `test_ui_simplicity`.

## Saved numpad keymaps

- **Learn by action** uses `keypad_config.LEARN_ACTIONS` and `learn_rows`
  in both editors. Each press edits one shared `calculator.field(key)`.
  Several keys can share an action. Replacement requires confirmation.
  The terminal uses `capture` and the existing draft or autosave callback.
- On the panel, `Settings.start_learn` opens a timed `learn_key` page.
  `Hub.poll` includes unassigned keys while the page is open. `Router.handle`
  sends the first non-gamepad press directly to `Settings.capture_key`.
  Releases still reach the gate and recording handlers. Keep the wait out
  of the audio callback and the panel poll loop. After a successful save
  `Runtime.apply` updates `config_schema.KEYPAD_BINDINGS` live through
  `Hub.remap`. In-place updates keep terminal references and device
  overrides. `Hub.in_use` excludes Learn-only probes from the HID count.
  `LocalPad.key_routes` keeps a press and release on the same side of
  mapped-key isolation even if a modifier is reassigned mid-press.
  `LocalPad.reconcile_releases` checks the kernel state for held keys
  after draining queued events. Two absent readings 75 ms apart emit a
  normal `KeyUp`. A read error, re-press or real release clears suspicion.
  Use `test_local_hid` to check that unrelated voices stay held.
  `test_local_hid` covers a release and new press in one read, unmapped
  devices, the gamepad boundary and local terminal or SDL duplicates.
- `numpad_maps.py` writes one versioned JSON file per layout under
  `~/.config/sampi/keymaps/`. New copies use `publish_new` to protect
  an existing name. Only an explicit Replace action overwrites one.
- Version 2 saves one performance map, including the four Navigate actions,
  plus the optional Shift key. Version 1 loads the same fields and ignores
  its separate menu layer. Old defaults retain their unused fields on disk.
  The profile importer drops only the recognized legacy menu bindings.
  Loading a named copy changes the draft in `sampi-config` and goes through
  autosave in the running sampler. Device setup and menu hold changes
  still use the deferred restart path.
- For a new key, extend `calculator.KEYS` and its performance default.
  Older layouts leave the new key alone. See `test_numpad_maps`,
  `test_keypad_config` and `test_panel_settings`.

## Graphic pad grid

- `Panel.show_strip` remembers the trigger count and pad. A newer hit
  or pad selection clears the preview. Editing again within the same
  tick keeps the newer preview. A pitch audition is not a trigger.
- `lcd_view=text` used to mask even manual page changes. `Panel.turn`
  now returns to Pads from text, or the user's first enabled page when
  Pads is disabled. Cycling or choosing a page overrides text for this
  session. The saved setting is untouched.
- Check `test_standalone`, `test_config` and `test_strip_preview`.
  Try A+B, a strip edit and a same-pad retrigger on a Pirate Audio HAT.

## Reset one strip control

- `grid_keys.reset_strip` uses the pad or recording edit paths. Terminal
  input uses Home because ordinary SSH terminals have no release events.
- `pad_navigation.Router` matches overlapping Navigate Up/Down presses by
  device and target. `bank_midi.MidiRouting` also checks the MIDI channel
  and current mappings. The first direction responds immediately. When
  both CCs arrive before polling, one reset replaces the queued step.
- Check `test_navigation_devices`, `test_midi_navigation` and
  `test_strip_preview` for repeat cancellation, remaps, reset values
  and the Key Mode modifier.

## LCD control guides and pitch auditions

- `panel_strip.guide` snapshots the selected pad's scalar settings.
  `panel_draw` draws the guides over and below cached waveform peaks.
  The 16×2 version reuses the loaded bar characters. Keep the display
  worker payload immutable and all drawing outside the bank lock.
- `Bank.apply_pad_settings` compares old and new pad speeds, including
  undo and redo. It uses a single `CutPreview` with a fresh `Envelope`.
  Trim previews keep the unfaded source edges. Do not send a simulated
  pad hit, which would toggle loops, choke voices and record a step.
- Check `test_strip_preview`, `test_cut_preview`, `test_display_worker`
  and `test_loop_timing`. Physical screens and speakers still need a
  Raspberry Pi check.

## Key Mode gain and short fades

- `Renderer._mix_keys` sums overlapping notes in the existing mono
  scratch buffer after envelopes. One `PeakGuard` targets −1 dBFS at
  the pad's playback level before pan and FX. The second catches
  combined stereo overloads after FX and the click, before int16 output.
  Input monitoring follows this stage. Neither guard changes bank state.
- The gain ramp uses the maximum slope needed to cover the current
  block's rising peaks. It adds no delay. Recovery holds for 20 ms then
  rises toward unity over at most 100 ms. Keep the final guard on the
  audio thread. Stop and Key Mode exit request a reset under the lock.
- `Bank.default_pad` gives new pads 5 ms on each edge. Keep `Pad()`
  neutral for old files, raw capture, authored kits and sample-exact
  probes. `live_controls.FADE_MS` supplies 128 knob values and the
  inverse for pickup. `panel_strip.Fades` keeps the waveform in real
  time while the small guide can show a 20 or 100 ms window.
- Run `test_key_levels`, `test_pad_fades` and `test_strip_preview`.
  On a Pi, repeat a loud chord over a loop with reverb, release one key
  at a time and listen for jumps. Check the audio warnings at the usual
  buffer size. No hardware tuning is required to enable these changes.

## Pad envelopes on the control strip

- `grid_keys.hold_steps` scales a single numeric edit by elapsed hold time.
  Attack and Release double their step every 320 ms after the first 550 ms,
  up to 250 ms per repeat. Other controls have their own caps. The HID router,
  MIDI navigation, Pirate buttons and joystick pass the hold duration to
  `move_strip`. Curses groups consecutive identical arrow codes no more than
  150 ms apart and never starts a timer. Absolute CC values and manual fine
  edits keep their original scales. See `test_strip_acceleration`.
- `grid_keys.STRIP` puts Attack, Release and Mute between Pan and Menu.
  `preferences` derives the factory priorities from this order and keeps
  saved custom strips intact. The record strip is unchanged.
- The strip edits the existing pad envelope in milliseconds. MIDI CC80
  and CC81 use the same fields. `test_strip_preview` checks keypad,
  terminal and LCD behavior together.

## Record and Sequencer Play

- `RecordButton.sequence_chord` pairs the sample Record action with
  Sequencer play/stop under the bank lock. A match clears sample arming
  and calls `Sequencer.record(True)`. Playback starts immediately on a
  Play-first press. Use Record first to join a running pattern in place.
- Physical buttons pair while held. Terminal keys and latching MIDI Play
  use a 180 ms window. Keep key-up, disconnect, Stop and mapping changes
  connected to the gesture cleanup. Active audio takes, sample Play and
  the dedicated sequencer record command remain separate.
- Run `test_record_play`, `test_record_button` and `test_sequence_controls`.
  On hardware check SQ REC, the first hit and undo without changing a WAV.

## Sample settings and recording protection

- `quick_settings.TITLE` is the display name for the internal `Quick`
  category. Saved `quick_*` ranks, the `Quick Settings` shortcut and
  the old `Sample settings` command for **E** keep their identifiers.
  The latter displays as **Pad editor**. Custom menus keep their order.
- Both menus call `Bank.toggle_sample_lock`. The existing `Pad.locked`
  field travels with the bank. The preference `quick_sample_lock` is the
  row's order, independent of whether any pad is locked.
- `Bank.record` rejects protected slots before starting a take. The
  shared record gesture disarms after rejection. Check `test_sample_lock`
  for terminal, headless, MIDI, keypad and bank round trips.

## Waveform auto-fit

- `waveform.preview` draws on the display side of the bank lock. Pass the
  published mono row, visible frame range, column count, height and trim
  bounds. The end frame is exclusive. A new published row invalidates the
  cache even if the replacement has the same length.
- Each display retains one preview. Moving a marker reuses column peaks and
  checks the two partial edge columns. Only the visible cut determines its
  vertical scale. Out-of-cut context keeps the full window scale.
- Live captures append to one row. The panel and desktop cache peaks for
  complete 128-frame blocks, include the last partial block and return
  to exact columns after release. The terminal record line scales its
  recent window. Input meters and clip warnings use the original levels.
- Run `test_waveform`, `test_strip_preview`, `test_trim_display` and
  `test_desktop`. On a Pi, trim a loud attack off a quiet tail and check
  the recording meter separately from the height of the waveform.

## Keypad waveform previews

- `grid_keys.strip_view` supplies the same selected control, neighbors and
  value to the terminal and panel. `Panel.show_strip` requests a 1.5-second
  overlay when a Navigate key moves the strip. A menu takes priority.
- `panel_view.snapshot` shares the existing peak cache and playhead with
  the waveform page. Keep array scans outside the bank lock. Recording
  uses the live buffer only during capture. After release the Record strip
  remains available over the finished waveform until the next pad plays.
- `panel_draw.render` draws both graphic sizes and `panel_view.compact`
  uses the existing 16×2 bar glyphs. Run `test_strip_preview` and
  `test_cut_preview`. Verify a held trim adjustment, short take and
  return to a locked page on physical displays when available.

## Key Mode note display

- `Bank._pitch` attaches the played note name to the new voice envelope.
  MIDI passes the incoming note even for profiles with custom roots.
  Other inputs use the global root plus their semitone offset. Key Mode
  transpose is captured once. Sample tuning and pitch wheel data are
  independent of key names.
- `Bank.key_note` reads the existing voice order, preferring a held gate
  over a release tail. Short one-shots get 250 ms of visibility from the
  hit. Keep saved notices free of live notes to avoid stale text when
  changing octave. Slice mode uses the original slice labels.
- Exercise `test_key_mode`, `test_strip_preview` and `test_ui_simplicity`.
  On hardware check a fast one-shot, a sustained chord and a Key Mode
  transpose followed immediately by a note.

## Key Mode transpose gesture

- `Bank.key_mode_button` tracks momentary MIDI and HID presses by source.
  `Bank.modifier_arrow(dx, dy)` maps left/right to −1/+1 semitone and
  up/down to +12/−12 semitones. Both MIDI arrow sets resolve on press
  before the event queue. Keypad chords skip strip repeat and reset.
  Pirate navigation resolves on press before the double-tap delay. The
  joystick queue distinguishes fresh movements from automatic repeats
  so a held direction cannot start editing the strip on modifier release.
  `transpose_step` uses `transpose_pair` for two layers. CC105 changes
  the primary pad. CC22 follows the active strip item. The transpose
  notice captures both pad numbers at press time. A later strip gesture
  takes priority over an unread notice in the same display refresh.
  The default MIDI toggle waits for release. MIDI
  value switches and terminal C keep their previous behavior.
- Run `test_midi_navigation`, `test_navigation_devices`, `test_local_hid`,
  `test_key_mode`, `test_cc_buttons` and `test_desktop`. On the Pi check
  repeated presses in both modes while playing a loop and held synth notes.

## Integrated settings during playback

- `config_schema.menu_for(panel)` adds session commands to the usual
  categories when a sampler panel exists. Standalone `sampi-config` still
  uses the offline tree. Shortcut names in stored mappings stay compatible.
- `panel_settings.Settings` and `sampi_config.menu` use the same live keys,
  auto-save guards and display updates. The Record shortcut opens the
  Recording page. The terminal session editor links each non-tempo row to
  its normal page. Temporary input changes refresh the session snapshot.
- `Panel.open_action` keeps child tools attached to the original form.
  Exercise Back, status updates, disabled Bluetooth and confirmations with
  `test_panel_settings`, `test_shared_config` and `test_ui_simplicity`.

## Project and workflow

Sampi is a Python/NumPy sampler for Raspberry Pi. It supports a terminal UI,
MIDI, dedicated numpads, a CrowPi2 character LCD and RGB matrix, a Pirate
Audio display, and an SSD1306 OLED. Audio uses sounddevice/PortAudio and the
existing native ALSA output profiles. Bluetooth audio is captured through the
Sampi virtual input.

Development work is made in the `wip` worktree. Completed, tested commits are
fast-forwarded to the local `development` branch. The user publishes the
branch with `sampi-commit`. Do not push or modify the Raspberry Pi without
checking the current request and preserving the user's running session.

For a feature-by-feature history with relevant commits, see
[DEVELOPMENT_HISTORY.md](DEVELOPMENT_HISTORY.md). Branch positions change, so
inspect `git status -sb` and `git log` for the current state.

## Screen-free diagnostic

- `--safemode` is a one-run comparison, separate from the `--safe-mode`
  recovery bank. Keep it out of saved settings and startup choices.
  `startup_recovery.launch` skips curses and boot markers for this flag.
- Use the normal audio engine, monitor, device selection, per-device mappings
  and HID discovery. Dispatch physical key releases through the same Hub.
  Skip navigation so there is no invisible menu. Print callback statistics
  only after the streams stop.
- `test_audio_diagnostic.py` exercises the launcher arguments, microphone and
  output callbacks, MIDI, HID release, normal bank loading, config isolation
  and an interrupted exit. Keep auto-calibration read-only in this mode.

## Pirate Audio display timing

- The ST7789 driver used to send 29 full-duplex chunks per 240×240 frame
  from the sampler process. On a Pi Zero 2 W the original display call
  coincided with gaps up to 52 ms in a 1 ms timer. A bulk write improved
  that probe but did not eliminate misses during concurrent loop rendering.
- Only a configured Pirate LCD starts `display_worker.pirate_screen`.
  A spawned process owns the LCD, Pillow and SPI. The existing display
  thread sends a screen snapshot and waits for one acknowledgement. Never
  send audio, the bank or a controller to the worker. Keep the pad layout
  comparable by value for the grid cache. EOF releases the display.
- `graphic_display._show_pirate` uses the pinned ST7789 driver's window and
  D/C pin with spidev bulk writes. Other driver interfaces use display().
  Check all four rotations against the original RGB565 bytes after upgrades.
- The physical LCD ran with two synthetic pitched loops and 48 kHz stereo
  I/O buffers in memory. At 512 and 1024 frames the worker missed 0/366 and
  0/183 output deadlines in a short redraw test. Four simultaneous loops
  at 512 still had outliers with the display disabled. These measurements
  do not test a USB audio stream or establish an upper bound on latency.
- `test_display_worker.py` spawns an isolated fake display. Other tests cover
  exact pixels, the write path, fallback, live themes and startup failures.

## Pitched loop timing

- `recording.Interpolator` reuses space for two neighbours per frame.
  At a loop boundary it calculates their crossfades together. At unit
  speed from a whole-sample position the left sample alone is enough.
  Preserve the float32 rounding on the left and float64 mix. The source
  can change between calls, so never cache samples across renders.
- `test_engine_blocks.py` compares the output to a scalar mix at full-scale
  positive and negative edges, including tiny clips and fractional positions.
  The change also matched the old renderer in 86,400 local comparisons.
- In one low-priority Pi Zero 2 W run of `performance.loop_probe` at 48 kHz,
  512 frames, eight loops, −5 semitones, 2 ms crossfade and dry FX, the
  99th percentile went from 11.90 to 8.50 ms. Late blocks went from 3 to
  0 out of 215 per version. Neither run lost a voice. This synthetic test
  measures render time in memory. Confirm live I/O separately with
  `sampi --safemode` and the usual sampler at the same block size.

## Local controller discovery

- `controller_discovery.start_pads` starts `local_hid.Discovery`. Its
  one-second snapshots use device identity and reserve configured paths.
  Keep event reads in `controllers.Hub` and key routing in
  `pad_navigation.Router`. Retire held notes and navigation on disconnect.
- `calculator.KEYS` separates the number row, keypad, keyboard and HID
  buttons. Preserve `PAD_KEYS` preference names. The USB 8BitDo Retro 18
  reports letters on its numeric interface and has a separate pointer.
  Verify the open descriptor before auto-isolating a dedicated pad.
- Shared keyboard isolation is opt-in. Create the unmapped-key output
  before taking a grab and exclude virtual input from discovery. Deduplicate
  local terminal and SDL key events only. SSH stays independent.
- `test_local_hid.py` exercises discovery, replacement, mapped-key isolation,
  Learn, gates, the desktop, the terminal and headless startup. For a
  physical check start `sampi --demo --headless --no-midi`, attach a pad,
  play, disconnect and reconnect. Verify that quitting releases the device.

## In-app settings

- `runtime_config.AutoSave` is shared by the TUI (`sampi_config.menu` with
  a running sampler) and the headless panel (`panel_settings.Settings`).
  Submit accepted values only. Keep the saved defaults and the runtime
  snapshot separate so unrelated CLI flags and temporary monitoring never
  become defaults. The separate `sampi-config` command still stages edits.
- Live changes apply after a successful write. Input switching is tested
  before writing and rolls back on failure. Deferred settings are saved
  immediately. The bank's in-memory `restart_settings` tracks prior values
  across menu visits. A restart rechecks recording state, external changes
  and bank edits before closing the streams. No bank format change.
- Value editors opt in to retaining changes on Back with `Page.on_back`
  or `keep_on_back`. Action menus and confirmations never accept a highlighted
  command on Back. A second menu close at the restart prompt means Later.
- `AutoSave.current` compares only the affected keys against disk. The input
  selector is one logical group. Merge unrelated live writes, and preserve
  the prior baseline for untouched fields so later collisions remain visible.
- `test_shared_config.py` and `test_panel_settings.py` cover both paths,
  including Back, concurrent edits, controller assignments and deferred restarts.

## Recording auto-save

- `sample_autosave` defaults to false. The shared Storage → Sample library
  editor applies it live between takes. CLI overrides are `--sample-autosave`
  and `--no-sample-autosave`. Bank ZIP persistence uses the separate
  `autosave` setting. No bank format or routing changes are needed.
- `Bank._begin_take` opts a take in before pre-roll. `Capture._append`
  mirrors each block into a reusable buffer. `Bank.release` keeps the final
  trimmed range and copies the faded edges. A long normalized take uses that
  private audio even after a later edit invalidates its pad update. Input
  loss clears the capture buffer reference before partial take recovery.
- `take_library.LibraryWriter` owns 2–4 buffers including the one being
  recorded. Default 30 s at 48 kHz uses up to 11 MiB extra. Only the writer
  does file I/O. It calls `durable.publish_wav`, shared with recovery, and
  publishes without overwriting existing names. A slow or full drive leaves
  the pad intact. Check `library_missed` and `library_error` for failures.
- Keep the exit order in `sampler.py`. Close audio, drain take processing,
  then drain the WAV writer outside the bank lock. The disabled default
  starts no writer. Test with `test_take_library.py`, `test_take_recovery.py`,
  `test_config.py`, `test_shared_config.py` and `test_panel_settings.py`.
  On the Pi compare **W** with auto-save off and on while repeatedly
  replacing a pad and looping another. Use the same audio settings and drive.

## Sequencer controls and undo

- Use `sequence_controls.perform` for play/stop, overdub, undo and click.
  It takes the bank's reentrant lock. The editor has four independent keys.
  Grid, numpad and physical bindings use the same action names. Older HAT
  and pedal bindings named `Sequencer` migrate to `Sequencer play/stop`.
- `bank_midi.py` uses the normal button policy for CC96/97. Undo on CC24
  fires once per press, including in value mode. `midi_settings.upgrade`
  allocates a free CC if an older global or device map already uses 24.
- Route edits through the methods in `sequencer.py`. The current pattern
  set owns a bounded inverse history. A pass records the previous immutable
  hit once per touched cell. Manual edits, undo and transport boundaries
  split passes. History stays out of the bank file and sample undo stack.
  Shared tempo and mute groups are outside sequencer undo. Check
  `test_sequence_controls.py`, `test_panel_tools.py` and `test_midi_learn.py`.

## Reliability and performance review after e4017bd

The [player guide](UI_GUIDE.md) describes the on-device controls. See
[implementation history](DEVELOPMENT_HISTORY.md#reliability-and-performance)
for the commits. The changes preserve the audio profiles, existing bank ZIP
layout, BLE MIDI, sample rates and callback sizes. This work requires no new
Pi system packages.

### Recording and routing

- All bank capture modes use `Bank.input_changed` for loss. An occupied pad
  restores its previous row before autosave. `take_recovery.interrupt` moves
  the interrupted PCM out of redo history. The take worker writes a complete
  WAV to `Recovered` under the configured library. An archive failure leaves
  the fragment in RAM. The grid and panel independently consume the loss
  notice. `input_view.py` guards Keep by bank version and Discard by file
  identity. A successful Keep adds undo history.
- `input_modes.py` names the five routes. Saved Mixed uses the existing
  virtual, mixed and Bluetooth flags. The two mixed choices are explicit.
  Both CC22 source selectors use the same ranges. Values 96–111 select mic
  and apps, and 112–127 also enable automatic Bluetooth routing.
- `Inputs.poll` distinguishes a dead reader, a wait for PCM and silent
  samples. It runs from the control loop. Headless virtual readers retry
  with backoff. An interrupted recording never resumes over the original pad.
  TUI users retain manual retry through the input page.

### Playback, controls and measurements

- `Bank.starts` is authoritative for grid participation. A free loop can
  coexist with synchronized pads. Changes to pitch and markers anchor the
  current repeat to the old period. The LCD editor must leave a synced
  one-shot cursor at its sentinel. Otherwise a marker movement can mix the
  clip twice. `free_loops` is an optional 16-boolean list in the bank comment.
  Older readers ignore it and can discard it on save.
- `Bank.choke` is shared by direct triggers and the sequencer. Muted and
  solo-excluded hits skip choking unless `muted_choke` is enabled.
- `effects.Bus` snapshots reuse compatible render-owned state. Wet changes
  use a 3 ms ramp. The inactivity threshold is below a single 16-bit step,
  with a hold that includes the full delay time. Reset, disabling an effect
  or changing delay length intentionally clears the affected history.
- `PollingWindow` runs the maintenance callback once per timed read in both
  plain and keypad dialogs. `dialog_open` prevents pending navigation or
  Program Change from acting behind the dialog. Keep Learn handling ahead
  of the Program Change guard.
- `WarningMonitor` tracks actual flag counts, grid waits, pad suppression,
  Mix and monitor frame loss and a bounded incident window. The queue checks
  producer frame numbers on consumption. Counters do not include intentional
  clears. The optional ALSA mixer lookup uses a separate worker on demand.
  File operations and hardware commands stay out of audio callbacks.

### Storage and verification

- `sampi_backup.Inventory` previews and writes the same file list.
  Version 2 uses relative archive locations for preferences and session
  hints. Restore accepts version 1. `durable.publish_new` first tries a hard
  link, then an exclusive copy on unsupported storage. Copy fallback avoids
  replacement and cleans up errors. It cannot provide an atomic rename on
  an abrupt power loss.
- The GitHub workflow runs simulation, focused regressions and full discovery
  with isolated homes and dummy display and audio drivers. These checks stay
  off the Pi updater. To rerun offline from the project root, activate the
  development virtual environment and use a temporary home.

```bash
(
  set -e
  HOME="$(mktemp -d)"
  export HOME XDG_CONFIG_HOME="$HOME/.config" XDG_CACHE_HOME="$HOME/.cache"
  export SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
  python -B sampler.py --simulate
  python -B -m unittest discover -s . -p 'test_*.py' -q
)
```

The local Mac run used Python 3.14, synthetic audio and fake devices. The
workflow’s simulation and 153 focused checks passed. Full discovery passed
798 tests, including the focused checks. All changed Python files parsed
with the Python 3.13 grammar. The Ubuntu workflow and physical Pi still
need their own runs.

A one-second loop pitched
down one semitone while playing on a one-second grid showed a 941 ms rest.
Free loop removed the wait at 128, 512, 1024 and 2048 frames. Changing the
limiter kept the delayed pulse at 4800. A two-second delay at 1% wet still
produced its return at four seconds. A cross-version check loaded audio,
trim, pitch, FX and saved settings in both directions against `e4017bd`.

On a Pi, use a disposable bank to check unplug and reconnect through **G**,
**E** and **Y**, archive playback after restarting, and a real removable
drive. Compare **W → V** at the same sample rate and block size with Sync
on and off, then with reverb at 0%, 1% and 50%. Check both speaker channels,
actual Bluetooth capture and hardware mixer state. Software tests cannot
establish USB stability, physical output or thermal performance.

## Updater verification after 667a98f

A temporary updater checkout occasionally failed `git fsck` with a missing
pack index. Git tracing showed detached maintenance replacing packs during
verification. `sampi-update` now sets `maintenance.autoDetach=false` and
`gc.autoDetach=false` only for its fetch. Fetch verification and the full
integrity check remain enabled. This addresses concurrent repacking. It
does not repair a damaged repository or an interrupted SD card write.
`test_update.Update.test_roundtrip` lowers the pack threshold in its
temporary checkout. All 758 local tests passed. Three extra traced update
runs each completed a repack and six integrity checks.

## Shared display accent after 0da4042

`screen_colors.ACCENTS` maps the saved `screen_theme` names to RGB and
xterm colors. The setting is now in Interface → Display. Runtime changes
update `Panel.options`, which is also read by the display driver and
desktop. The color display includes the accent in its redraw check and
the OLED ignores it. The terminal rebuilds its color pairs outside the
audio lock. Test coverage includes pixel values, controller navigation,
live palette changes and unchanged clip and pad indicators. Local curses
checks covered 1,617 frames across the four Studio accents, three fallback
themes, five terminal sizes and three pad layouts.

## Optional silence stop after 71db578

`silence_ms` defaults to zero. The shared Sampler → Recording page and
`--silence-ms` accept 0–10000 ms. `Bank._begin_take` snapshots the duration
after pre-roll. `bank_capture.Capture._append` uses the trim detector’s last
above-threshold frame and calls the usual release path at a block boundary.
It ignores initial silence, raw mode, disabled trimming, bar takes and
resampling. `test_silence_stop.py` covers the four simulated capture routes,
button reset, threshold arming, sample-rate rounding and exceptions.
Local verification passed 754 tests. Check real microphone noise floors
and Bluetooth gaps on the Pi before choosing a nonzero default.

## Live controls and sampling after 01b5da6

The [interface guide](UI_GUIDE.md#banks-and-samples) covers the shortcuts.

- Interactive edits call `Bank.trim(..., preview=True)`. Only a changed
  boundary starts `bank_render.CutPreview`. The low-level trim operation
  stays silent by default. Moving Start plays through the current End once
  at pad pitch. `Bank.cue_cut` limits playback to 250 ms only when passed
  `short_edge` for End or either pinned loop marker in the standalone wave
  editor. The cue references the existing audio row and replaces ordinary
  playback. Manual bracket previews use `Bank.audition` separately.
  `Renderer.pad_output` routes just that pad’s loop, key and sequencer voices
  through a reusable mix buffer so they stay in phase without doubling.
  Keep new sample replacement paths on `Bank.forget_voices` to cancel a cue
  before reusing its row. See `test_cut_preview.py` and `test_live_trim.py`.
- `clip_editor.JoinPreview` snapshots a finished clip under the bank lock,
  renders a half-second mono loop join on the control thread, then checks
  the clip and version before starting the preview. It uses the pad pitch,
  level and loop crossfade. It does not simulate sync or live modulation.
  `Bank.stop_preview` checks ownership so an older browser cannot stop a
  newer audition. `panel_view.py` and `panel_draw.py` share the loop bounds
  with the playhead. See `test_clip_editor.py`.
- `sample_library.Library` indexes the library root and one folder level
  per visit. Stars live in `sample-favorites.json` under user settings.
  `samples.WavPreview` keeps the decoded samples through confirmation.
  `sampler_menu.py` and `panel_tools.py` share the same file and preview
  helpers. See `test_sample_library.py` and `test_panel_tools.py`.
- `storage.copy_bank` stages a new ZIP and publishes it without replacing
  anything. `_save(mark_saved=False)` leaves the active project and error
  state intact. `Templates/` is outside the normal program list. See
  `test_bank_copies.py`.
- `Bank.mute_group` stores four optional mute and solo pairs in the
  sequencer metadata. Each pair is two lists of zero-based pad indices.
  Old banks load with empty groups. Recall only changes the live switches.
  `grid_keys.py` exposes recall actions and the reversible Ctrl+F layout.
  `test_mute_groups.py` checks actual rendered audio across mute and recall.
- `midi_settings.Editor` retains only the latest accepted note or CC while
  open. Mapping lookup and formatting run in the UI. F selects a global
  field and never arms Learn. A per-device override is labeled separately.
  See `test_midi_learn.py` for source and channel filtering.
- Local verification passed 748 tests and 420 curses screen checks across
  three layouts, two themes and five terminal sizes from 25×8 to 80×24.
  Check the join by ear and verify the HAT and OLED on the target Pi.

## UI simplification after 06e604f

- `live_menu.py` owns the seven destinations. `standalone.Panel` holds the
  shared cursor. Tab, Ctrl+G, the strip and mapped controls open that menu.
  Sample settings uses the same controls on every display. `interface.Menu.choose`
  opens the other full terminal editors. `Menu.resume` returns to the row
  that launched an editor. The panel has four-button equivalents, with
  live actions directly under their Settings categories.
- `grid_keys.py` and `quick_settings.py` define the shorter default lists.
  `preferences.load` fills in omitted ranks in older customized lists using
  the former defaults. A subsequent settings save writes the entire custom
  order. Uncustomized lists follow the new defaults. There is no bank format
  change. Page two shows the actual bindings. Explicit fixed-slot mappings
  still work on either page.
- `record_button.py` and `record_feedback.py` determine the finish instruction
  from the active control. Check a terminal tap, a held pad and a latched take.
  `input_view.py` separates clipping, source selection and finishing a take.
  Left and Right preview a source and Enter switches it. Monitoring changes
  immediately. The audio routing and callback code are unchanged.
- `terminal_size.blocked_editor` guards both drawing and input when Trim,
  the mixer, live settings or warnings no longer fit. The limit uses the
  visible window even when a fixed-size canvas is set. `test_ui_simplicity.py`
  checks final screen cells, Back behavior, page keys, controller prompts,
  preference compatibility and a complete Tab → Banks → Back session.
- Bluetooth in `sampi-config` has Devices, Pair device, MIDI options, Adapter
  and Bluetooth power. The running terminal opens live status under Devices.
  Use the separate configuration command to manage paired devices.

## Previous development batch

See the [21-item review map](DEVELOPMENT_HISTORY.md#audio-reliability-standalone-ui-and-midi-hardware)
for Apple Notes items 2, 4, 6 and 17–34. The original wishlist has different
numbers. Use the [front panel guide](UI_GUIDE.md#one-menu-across-screens) to
exercise the same settings on a desktop or terminal.

- Keep incident marking bounded. The callback records a short event. The
  control loop creates the snapshot and a worker writes it. Calibration
  learns a single step per session and never reopens a stream mid-take.
  Both options start disabled.
- `panel_settings.Settings` and the terminal share schema, persistence and
  restart decisions. All 347 persistent fields are represented, some through
  grouped selectors. Device setup and operations that need a password or
  exclusive access still use the local terminal. Keep those actions separate
  from editing a saved setting.
- Hardware events enter the control loop through `physical_controls.py`.
  Bluetooth, power polling, clock output and bank preparation run outside
  the audio callback. A selected Bluetooth adapter must not silently fall
  back to another one. The Bluetooth power switch still affects the whole Pi.
- Program Change prepares a bank on a worker and checks the current path,
  edit version and recorder state again before replacing it. Asynchronous
  saves must use `storage.save_current` with the path selected when the save
  was requested. Keep `storage.save` for operations with an explicit destination.

## Recent implementation

- `terminal_draw.py`, `interface.py` and `grid_keys.py` draw the pad grid,
  selected control strip item and neighboring settings. At common terminal
  sizes the main view prioritizes pads and the strip over the large logo, and
  displays pad mode, level, pitch and missing-audio status. Compact screens show
  the bank and unsaved state. The terminal footer shows common controls and,
  when mapped, numpad navigation keys.
- `config_schema.py` defines categories and visibility. `sampi_config.py`
  provides Audio status, System overview, search, settings and actions. Running
  settings use `runtime_config.py` to apply live changes or request a restart.
  Existing preferences and CLI overrides remain the compatibility boundary.
- `setup_ui.first_run` stages audio, MIDI, numpad and display choices. It can
  launch the existing BLE MIDI pairing tool and optionally install starter
  sounds. Pairing and installing sounds happen immediately and persist if the
  setup is cancelled. Selecting ordinary settings is staged until Save.
- `terminal_ui.Controls.strip_arrow` sends both TUI arrows and mapped
  Navigate keys through `grid_keys.move_strip`. They share the selected
  item, including Menu. Record keeps its own index. Sample settings is
  independent. `pad_navigation.Router` only takes menu ownership when a
  menu opens. Holds repeat after 360 ms and never open Menu by themselves.
  Hold Switch page for the main menu. `preferences.upgrade_pad_actions`
  converts the retired Control strip key to Open menu. Guided learning in
  `keypad_config.py` stages the same four Navigate actions used by the
  strip and menus. `pad_navigation.MENU_ACTIONS` translates Left to Back
  and Right to OK. Only Up and Down repeat inside menus. The router uses
  device overrides before shared assignments. Text entry and Learn bypass
  the terminal menu translation. See `test_navigation_devices`,
  `test_keypad_config` and `test_local_hid`.
- Sample settings redraws every value while editing a single setting. Only read
  `input_choice` while editing Input source. Other rows show the active
  route or Offline. See `test_standalone` for the reconnect regression.
- `panel_view.py`, `panel_draw.py`, `graphic_display.py`, `standalone.py` and
  `rgb_matrix.py` share screen state across the physical displays. The color
  pad grid shows sample names, OLED text wraps within its small panel, and
  the recording page distinguishes armed, latched and recording states.
  Rendering was previewed on the Mac; physical readability is unverified.
- Empty pad editing displays `ERROR 404 SAMPLE NOT FOUND`. The terminal offers
  recording, library, import and paste. The standalone screen shows X for the
  library and Y for more actions, including recording, paste and USB import.
- `sampler_menu.py`, `panel_tools.py` and `storage.py` provide bank Save As,
  save/discard/cancel prompts, and safe switching. Save As refuses to replace
  an existing file. Bank loading checks for recording, changed versions and
  pending take processing before replacing in-memory state.
- `warning_monitor.py` displays and exports PortAudio warnings, callback timing,
  callback start gaps, CPU time and contextual checks. Callback deadline advice
  uses the actual number of frames, including when a shorter callback overruns
  while a longer callback remains within its budget. The late/wait count uses
  per-callback wall time and thread CPU time; it does not identify the cause.
  Its terminal view can
  scroll. `--audio-latency high` requests additional PortAudio buffering for
  one launch. The low-latency default remains unchanged. Direct pad event
  diagnostics distinguish rejected events, mute/solo suppression, zero-level
  pads, loop-stop presses and Key Mode voice stealing. These session counters
  exclude sequencer-generated events and do not prove audio reached the speaker.
- `audio_settings.choose_format` negotiates one 16-bit engine rate and
  independent channel counts for startup, guided setup and `sampi-demo-full`.
  Rates start at 48 and 44.1 kHz. Only guided setup may propose a replacement
  for a manually fixed rate. Channel preferences use 0 for Auto and preserve
  existing 1 or 2 values. Keep the requested modes in `launch_settings` and
  the resolved counts in stream options. `AudioStreams.first_open` handles
  absent devices and later mic activation at the current rate outside the
  callback. See `test_audio_formats` and `test_plug_play`.
- `storage.py` rescales
  compatible bank audio and trim/loop points in memory when the engine rate
  differs. A later save writes at the active engine rate.
- `starter_kit.py` installs Pocket Orchestra, Tape Cuts and Slow Glass banks
  and their CC0 WAV files. Installation is opt-in and does not overwrite
  existing files. Tape Cuts uses Gate on all 16 pads and Slow Glass uses
  one-shots. Both keep looping off. `sampi-kit --copy "Tape Cuts"` installs
  a fresh numbered kit if the original already exists. The starter tests
  exercise hold and release, natural end, looping and preservation of edits.
  Source links and licensing are in `starter/README.md`.
- `sampi_quit.py` and the `sampi` launcher close matching older playback
  sessions before opening a new one. Updated interrupted sessions attempt to
  recover dirty edits into a separate `Recovered-*.zip`. Forced termination or
  older builds can still lose unsaved work.

The user-facing walkthrough is in `UI_GUIDE.md` and the main `README.md`.

## Audio issue requiring investigation

The user reports repeated clicks and unreliable playback, particularly while
looping and pitching down. One Pi report used a Realtek USB audio device for
both input and output at 48 kHz and 1024 frames. Over about 106 seconds it
reported 766 input overflows, 152 output underflows, worst callback durations of
57 ms input and 67 ms output, and 15 events reported as accepted by the then-current counter. That older
label included events such as loop stops and did not prove audible playback.
Temperature was 65 C. These counters establish lost input and output gaps. They do not establish
whether the cause is USB, scheduling, contention or another component.

Previous troubleshooting also observed thermal throttling at higher temperatures,
but the user reports the problem can occur without throttling. Avoid changing
system-wide ALSA configuration, adding BlueALSA playback, or redirecting all
ALSA output through PipeWire as a workaround.

A local synthetic check compared looped output rendered in one-frame blocks
against 64, 256 and 512-frame blocks. It used a 257-frame synthetic sample,
48 kHz, pitches -12, -5, 0 and +7 semitones, crossfades of 0 and 2 ms, and
both synchronized and unsynchronized loops. It found no differences greater
than three PCM units over 4096 frames. `test_engine_blocks` also checks a
shorter version of this comparison as a regression test. This does not test the user's actual
bank, audio hardware, long-term behavior or CPU load.

Some generated Tape Cuts and Slow Glass WAVs begin or end with amplitudes
above 1000 PCM units. A one-shot can click at such an edge. Their waveform
edges were designed to loop. Newly created Tape Cuts and Slow Glass banks now
use a 2 ms attack and 3 ms release to soften sample edges. The
loop release is bypassed during continuous looping, and the WAVs are unchanged.
The renderer can use its contiguous fast path after attack and before release;
`test_engine_blocks` compares that path against shaped rendering. Existing
banks are not overwritten. Distinguish an edge click from repeated output
underflows before claiming a fix.

Useful Pi comparisons are `sampi --audio-latency high --block 1024`, a
playback-only session, and the normal configuration. In each session reset the
W warning monitor, reproduce the issue and save a report. Starting `sampi`
now closes existing matching playback sessions, so coordinate before testing.
Never take the audio device from an active user session without authorization.

## Bluetooth audio constraints

The working architecture uses BlueZ, PipeWire, WirePlumber, the dynamically
managed `sampi_input` null sink, its monitor source and `parec` capture.
`virtual_input.py` handles Bluetooth stream/source detection and reconnection.
Native Sampi ALSA output remains separate. Preserve BLE MIDI and USB MIDI.

Bluetooth audio was reported working on one Pi configuration. Reconnection,
strict silence outside Sampi, headless startup and model compatibility still
need physical verification. The user previously reported reconnect loops.
Do not treat the working report as proof that all devices or boot scenarios
work. Pairing changes persist independently of staged Sampi settings.

## Verification

For the UI simplification, all 720 tests passed on macOS with Python 3.14.7,
an isolated home, Pillow and dummy SDL drivers. A separate curses
pseudo-terminal check exercised 360 frames across Studio and monochrome,
all three layouts and five sizes from 25×8 through 80×24. It covered the
grid, menu, Trim, recording, Inputs and the sequencer. The simulated Pirate
Audio, OLED and 16×2 layouts used synthetic audio and controller state.
Pi hardware and real Bluetooth devices still need a physical check.

At `8d6dd5c`, all 697 tests passed on macOS with Python 3.14.7, temporary
settings and banks, Pillow and a dummy SDL driver for the desktop tests.
The updater round trip used GitHub Desktop Git 2.56.1. Apple Git 2.54.0
reported a pack index error in the disposable repository during `git fsck`.
The updater's integrity checks remain enabled. The startup script passed
`bash -n`. A curses pseudo-terminal exercised all three pad layouts at
25×8, 40×12, 60×16 and 80×24. LCD and OLED previews used simulated state.

Two temporary local CoreMIDI receivers verified message delivery on the Mac.
At 120 BPM the clock receiver counted one Start, 48 ticks in one second and
one Stop. With external sync enabled it received no echo. The second receiver
passed note-on/off, sustain, pitch bend, knob pickup and Program Change to
the sampler. A gate stayed open under sustain, the wheel returned to center
at a fractional sample position and a dirty bank resisted switching until
saved. These tests used disposable ZIPs and no physical or Bluetooth devices.

The following commands run without opening sound devices or reading a bank.

```bash
sampi-benchmark --loop-test --voices 4 --block 512
sampi-benchmark --reverb-test
```

On this Mac, four downward-pitched loops with a 5 ms crossfade at 48 kHz
took 0.059 ms median and 0.147 ms P99. Adding 50% reverb gave 0.090 ms
median and 0.177 ms P99. All five loop cases reported zero late or bad
blocks. The A–E probe reported zero missed onsets across 3,000 triggers.
These are offline render measurements. USB, system scheduling, thermal
limits and end-to-end Pi playback remain unverified.

### Physical verification still needed

1. On a Zero 2 W and Pi 5, run both probes. Compare temperature, throttling,
   late blocks and P99 at the same sample rate and block size. For the live
   comparison, use a test bank, record the actual input and output device
   names and compare the same loops with A2DP off and on. Enable **Capture
   dropouts** and inspect **W**. Confirm that calibration stays out of an
   explicitly sized session and that any learned size applies on relaunch.
2. On the panel, open **Settings → System → Startup & recovery**.
   Exercise **Device checks**, Back to System, settings review,
   live apply and a confirmed restart. Verify the next boot
   mode after a deliberate reboot. With a wired fallback available, check
   the Bluetooth dashboard, selected radio and reconnect after unplugging it.
3. With a test controller and two disposable banks, check MIDI transport,
   Program Change while clean and dirty, bend, pedal release and knob pickup.
   Check direction and switch presses on each encoder, each LED role,
   footswitch release and power readings against the connected hardware.

### Earlier verification

The terminal layout and compact status changes passed 141 focused tests.
The pager change passed 16 updater tests using temporary Git repositories
and simulated installation and service commands. These runs overlap earlier
coverage. See [recent changes](DEVELOPMENT_HISTORY.md#recent-changes-to-review).

An earlier combined software run covered 275 focused UI, configuration, bank,
audio-recovery, BLE, Bluetooth audio and virtual-input tests. It passed with
no skips after installing Pillow into a temporary Mac directory and using a
Mac font for display tests. The test runner patched `Path.home()` to a temporary
directory so configuration and banks were isolated. Real Raspberry Pi display,
controller, Bluetooth and audio behavior has not been verified by that run.

Representative focused tests include `test_setup_ui`, `test_shared_config`,
`test_terminal_ui`, `test_navigation_devices`, `test_keypad_config`,
`test_empty_sample`, `test_panel_tools`, `test_standalone`,
`test_graphic_display`, `test_warning_monitor`, `test_storage`,
`test_bank_trash`, `test_audio_recovery`, `test_ble_midi`, `test_ble_picker`,
`test_bluetooth_audio`, `test_virtual_input`, and `test_reverb_playback`.

Run only checks relevant to the change, then broader checks when warranted.
Use isolated settings and do not overwrite user banks or existing starter
sounds. Tests cannot substitute for an authorized Pi hardware session.

## Performance menu migration

The [interface guide](UI_GUIDE.md#one-menu-across-screens) shows the
native LCD frames. `live_menu.ROOT` contains five destinations in screen
order. `live_menu.PAGES` and `sample_menu.PAGES` define the nested rows.
Action names remain separate from the display labels and saved keys.

| Previous entry | Current path |
|---|---|
| Quick / Sample settings / Shortcuts | Settings → Shortcuts, or hold the mapped Open menu key on the grid. Interface → Shortcuts keeps the saved `quick_*` ranks. |
| Edit NN / Pad / Sample NN | Edit pad NN or Empty pad NN, with the pad number and optional layer |
| Pad sound, Layers, Preview | Edit pad → Pad tools → Pad sound. On empty pads use Load sound → Pad sound. |
| Waveform, trim, loop, Loop launch | Edit pad → Trim & loop |
| Playback, Envelope, Mixer | Edit pad → Playback → Mode, Pitch & velocity, Envelope, Level & pan or Mute & solo |
| Key Mode, Chords, layers | Edit pad → Key Mode. Voice & tuning contains glide, key transpose, cents and balance. |
| Files and presets | Edit pad → Load sound for library, pad presets, USB files and Record here |
| Sample tools, slices | Edit pad → Pad tools → Tools & slices |
| Sample lock, Copy and history | Edit pad → Pad tools → Lock pad, Copy / paste or Edit history |
| Record | Record → Arm pad, Input & monitor, Take options or Capture mix |
| Recording settings / Save rec prefs | Record → Take options → Record defaults / Save rec prefs |
| Projects | Project → Open project, Save / Save as, New project or Import / export. G also offers Project actions. |
| Sequencer | Sequencer → Play / stop, Record steps, Steps & patterns or Tempo & click |
| Sound / Effects | Project → Mixer & FX for master, chords, Space & delay or Tone & dynamics |
| Connections / MIDI | Settings → Connections for Bluetooth and Wi-Fi, Settings → Controllers for USB HID and MIDI |
| Settings | Settings → All settings, or V at the terminal grid |
| USB HID → Keyboard setup | Map keyboard → Quick setup, Map one key or Map by action. Saved keyboards edits existing maps. Check a key inspects a physical press. |
| USB HID → shared tools | Shared keymap for Learn, Performance keys, duplicate removal and named keymaps |
| USB HID → Setup, Menu access, Devices and pairing | Input options. The panel calls its extra device list More numpads. |
| Terminal editor list | E for Pad editor, Z for Trim, : then Tab for mixer, ? then strip for the control strip list and pins |
| Check for updates | Settings → All settings → System → Update Sampi → Check current or Check dev |

### Navigation and verification

- `Panel.groups` on the class is the action inventory. Each instance holds the visible rows. `section_rows` rebuilds a page from the current pad and restores the parent by key. `refresh_sample` guards against dispatching a replacement action after a hit. Keep the existing dispatchers for the wave editor, settings, project tools and confirmations.
- `Panel.menu_path` stores the branch chain. `menu_links` identifies the
  rows that open another page for the terminal and Pirate draw routines.
  Both Right and Enter reach the highlighted action. Panel confirmation
  lists start on Cancel. Direct two-button prompts outside menus retain
  their explicit Back and Yes controls. Block repeat and knob movement
  when a confirmation is open.
- `pad_navigation.Router` times the mapped Open menu key. Only an untouched
  root with the same owner can jump to Shortcuts. Release, remap, key
  activity and disconnect cancel pending holds. Keep literal keys in
  typing or Learn. `sampler_menu.pick_text` delegates to `panel_forms.Form.text`.
- `config_schema.CALCULATOR` drives both USB HID menus. Device profiles use
  `keyboard_setup.Wizard`. Only the short Controllers page filters gamepads
  using the connected readers. The complete setup remains available from
  All settings. Hardware tests needing exclusive access direct users to
  `sampi-config`. Avoid probing devices in the draw loop.
- Run `python -m unittest test_four_way_menu test_screen_navigation test_keypad_config test_interactive_display test_bank_trash`
  for a targeted check. The tests simulate physical key down and key up,
  browser actions, prompts and held buttons. Use `python -m unittest discover`
  for the complete suite.
- Regression checks include reachability and return rows in `test_standalone`, MIDI knob and keypad navigation, short terminals, deferred restarts, live edits, empty layers, linked envelopes, recording feedback, disconnected audio, project switches and USB import in a temporary directory.
- Rendered the six pad layouts with long names, linked trim and envelope strips, blend, level, arm, threshold wait, clipped recording, menu and confirmation screens in both font sizes. Used Pillow with Debian DejaVu Sans Mono Bold 2.37 and the 240×240 Pirate renderer. The guide shows simulated frames.
- For the five-entry tree, checked 144 native 240×240 LCD frames in both
  font sizes and 36 terminal main menus at 25×8, 32×10 and 80×24. These
  checks use all six layouts, single-pad and per-pad A/B modes, the longest
  allowed name, empty pads, envelope edits and recording confirmations.
  The simulated Bluetooth prompt initially skips trust for each device.
  `test_four_way_menu` verifies that the previous choice cannot carry over.
- On the Pi, verify LCD contrast and physical rotation with the actual buttons, held navigation on the custom keyboard, USB drive discovery, and the meter under live audio load. Check an input disconnect while browsing and return from a deferred restart. No hardware configuration, DSP, project format or controller bindings changed. OLED redesign remains in TODO.md.
