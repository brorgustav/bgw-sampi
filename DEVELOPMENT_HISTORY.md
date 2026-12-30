# Sampi implementation history

This companion to [DEVELOPER_HANDOFF.md](DEVELOPER_HANDOFF.md) records the
main features implemented before and during the recent UI work. Commit IDs are
landmarks for source review. Later commits may supersede the behavior described
in an earlier commit title. Read the current code before making changes.

## December 30 project review

The [handoff](DEVELOPER_HANDOFF.md#playback-pad-workflow-and-update-review)
describes the project format additions, recovery behavior and Pi checks.

| Commits | Changes | Main regression tests |
|---|---|---|
| `9d5a626`, `15bca6f` | Handle warnings during a project switch and retry unavailable virtual inputs with the sampler running | `test_audio_formats` |
| `c9666da`, `85d497e` | Record the two Key Mode pitches independently and show constrained chord sizes | `test_sequence_notes`, `test_bgwxchords` |
| `6cb1fe0`, `02cb690`, `2faf9fe` | Apply the Gate threshold to library loads, identify layers in menus and copy a whole instrument | `test_sample_library`, `test_ui_simplicity`, `test_slot_presets` |
| `ff7a15b` | Combine repeated settings edits into fewer autosaves | `test_storage` |
| `889c540`, `6c94bfc` | Launch pad loops now, on the next beat or on the next bar | `test_loop_launch` |
| `137d336` | Check and install updates from the System menu with separate restart confirmation | `test_update`, `test_shared_config`, `test_panel_settings` |

## December 29 sampler changes

See the [developer handoff](DEVELOPER_HANDOFF.md#december-29-sampler-changes)
for controller ownership, bank fields and the remaining Pi checks.

| Commits | Changes | Main regression tests |
|---|---|---|
| `fc81b21` | Guided key learning and 19-slot Piano banks | `test_keypad_config`, `test_piano_bank` |
| `222b2fc` | Step probability, ratchets, song sections and sequencer redo | `test_song`, `test_sequence_notes` |
| `2197567` | Shared edit timeline across pads, mix, effects and sequencer | `test_edit_history` |
| `e23ebca` | Transient chop, loop matching, pitch detection and loop overdub | `test_sample_tools` |
| `a9538b6` | Review and remove duplicate keypad bindings | `test_keypad_config`, `test_panel_settings` |
| `07d07d0`, `2b3324a`, `b4d9bbe` | Layer balance, paired transpose, chords, held loops at low voice limits, current lock on undo and pitch displays | `test_layers`, `test_local_hid`, `test_edit_history`, `test_strip_preview` |
| `a52284d` | Dashboard on the terminal, LCD and OLED | `test_live_dashboard` |
| `34fd8b9` | Hints for held controller buttons | `test_controller_hints` |
| `8fdddd8` | Opt-in MIDI light feedback and reconnect | `test_midi_feedback` |
| `9f532be` | Discard stale preview on loop stop or retrigger | `test_sample_tools` |
| `ba73a67` | Snapshot both pad numbers for transpose and show the latest strip movement | `test_midi_navigation`, `test_strip_preview` |

## December 28 sampler review

See the [developer handoff](DEVELOPER_HANDOFF.md#december-28-sampler-changes)
for data formats, compatibility and physical checks. The deferred subset is
in [Sampi-Later.txt](Sampi-Later.txt).

| Commits | Changes | Main regression tests |
|---|---|---|
| `d63c92c`, `0e8bd3b` | Selected audio routes, live and last-opened format, USB recovery | `test_audio_status`, `test_audio_formats`, `test_audio_recovery` |
| `f2c726c` | Linked output protection, recording tap, gain reduction | `test_mix_levels` |
| `d76804d` | Pitched voices, glide, held loops, contextual strips | `test_key_voices` |
| `b9fe9e8` | Sequenced chords, note durations, bank round trips | `test_sequence_notes` |
| `f058dd0` | Reuse the USB device match and skip idle Record only mixing | `test_engine_blocks`, `test_mix_levels` |
| `5d11d20` | Time zoom, locator, frame detail across displays | `test_marker_zoom`, `test_strip_preview` |

## Reliability and performance

The [engineering notes](DEVELOPER_HANDOFF.md#reliability-and-performance-review-after-e4017bd)
cover the design, test commands and physical checks.

| Commits | Changes | Main regression tests |
|---|---|---|
| `9c8d989`, `54dd1a5` | Restore occupied pads, review partial WAVs, display loss | `test_take_recovery` |
| `0adb125`, `9ef7c2d` | Per-pad timing, choke policy and LCD marker editing | `test_loop_timing` |
| `6c46731`, `6b80bbc` | Dialog polling, reconnects and focus | `test_dialog_poll` |
| `978617c`, `6c74a14` | Explicit mixed routes, source knob and headless recovery | `test_shared_config`, `test_input_router`, `test_config` |
| `0ffd63b`, `a9fb342` | Stream, queue, mixer and incident measurements | `test_signal_diagnostics` |
| `81df315`, `7116cf8` | Portable backups, legacy restore and removable storage | `test_portable_storage` |
| `ee63b0e` | Reusable effects, wet ramps and idle bypass | `test_effect_continuity` |
| `7840982` | Compact terminal hints and setting scope | `test_ui_simplicity`, `test_shared_config` |
| `04c9365` | Isolated simulation and full CI test discovery | `.github/workflows/checks.yml` |

## Capture timing and shared accent

`0da4042` added optional silence stop, using the existing trim detector
after pre-roll. The next display update shares `screen_theme` between the
desktop, Studio terminal and Pirate LCD. See the [handoff](DEVELOPER_HANDOFF.md#shared-display-accent-after-0da4042)
for tests and rendering details.

## Loop audition, libraries and live controls

After `01b5da6`, the terminal and standalone editors gained loop previews,
WAV favorites and folders, protected replacement, bank copies, templates
and four mute groups per bank. The terminal also gained a live grid toggle
and MIDI assignment lookup. See the [interface guide](UI_GUIDE.md#banks-and-samples)
and [implementation notes](DEVELOPER_HANDOFF.md#live-controls-and-sampling-after-01b5da6).

## Shared performance menu and recording screens

After `06e604f` the terminal, desktop and standalone root menus use the same
seven destinations. See the [interface guide](UI_GUIDE.md#one-menu-across-screens)
for the current controls and the [handoff](DEVELOPER_HANDOFF.md#ui-simplification-after-06e604f)
for the implementation and regression checks.

| Area | Where to review |
| --- | --- |
| Menu order, main cursor, editor return and live actions | `live_menu.py`, `standalone.py`, `interface.py`, `panel_settings.py`, `panel_tools.py` |
| Compact pad grid, recording instructions, Inputs and step editing | `terminal_draw.py`, `record_feedback.py`, `input_view.py`, `sequence_ui.py` |
| Key labels, shorter strips and stored orders | `grid_keys.py`, `quick_settings.py`, `preferences.py` |
| Physical display text and recording layout | `panel_view.py`, `panel_draw.py`, `lcd_menu.py` |
| Bluetooth organization, Back and number shortcuts | `config_schema.py`, `sampi_config.py`, `test_config.py` |
| Final rendered cells, navigation and resize checks | `test_ui_simplicity.py`, `test_terminal_size.py` |

## Audio reliability, standalone UI and MIDI hardware

These IDs follow the 48-item Apple Notes checklist. The older numbers in
[TODO.md](TODO.md) belong to a different list. The tables track the selected
21 changes on development. The [handoff](DEVELOPER_HANDOFF.md#verification)
covers software checks and the remaining physical tests.

### Selected reliability work

| ID | Change | Where to review |
| --- | --- | --- |
| 02 | Save bounded incident reports for input overflow, output underflow, stream loss, callback errors and sustained silent output with active voices. The last signal can be intentional. | `0320f36`, `1f7fcdc` · `warning_monitor.py`, `audio_recovery.py`, `test_audio_learning.py` |
| 04 | Avoid wrapping or blending unaffected interior samples, skip work on idle blocks and retain FX tails. Compare the cost of pitching down and crossfading with an offline test. | `0320f36`, `8d6dd5c` · `recording.py`, `bank_render.py`, `performance.py`, `test_engine_blocks.py` |
| 06 | Remember a larger buffer after two stressed windows. The setting is optional, keyed by audio setup and applied on the next launch. Explicit block size wins. | `0320f36` · `buffer_calibration.py`, `hardware.py`, `preferences.py`, `test_audio_learning.py` |

### Phase 3 · UI and standalone use

| ID | Change | Where to review |
| --- | --- | --- |
| 17 | Studio color theme, state-aware pad selection, compact layouts and clearer strip focus. | `773584a`, `aa8dec9` · `terminal_style.py`, `terminal_draw.py`, `interface.py` |
| 18 | Reassign or disable grid letters. Swapping actions also updates help and action search. | `ac148d6` · `grid_keys.py`, `test_custom_access.py` |
| 19 | Share on-demand Bluetooth device, role, battery and capture status across screens. | `d07f61d` · `bluetooth_dashboard.py`, `test_bluetooth_adapter.py` |
| 20 | Share one panel cursor and Back behavior across the desktop, terminal, keypad and physical displays. | `1373ebb` · `standalone.py`, `panel_controls.py`, `desktop.py`, `test_screen_navigation.py` |
| 21 | Show trigger wait, time left, timed-take progress and source-specific clipping. Clip checks include pre-roll and stop at the recorded boundary. | `e027142`, `1f7fcdc`, `aa8dec9` · `record_feedback.py`, `bank_capture.py`, `test_record_feedback.py` |
| 22 | Open live startup checks and retry missing streams. Recover before audio opens with an alternate bank, settings repair or temporary safe mode. | `c221fe8` · `startup_recovery.py`, `sampler.py`, `test_startup_recovery.py` |
| 23 | Choose and order Quick Settings for both the terminal and standalone panel. | `ac148d6` · `quick_settings.py`, `config_schema.py`, `test_custom_access.py` |
| 24 | Edit the shared settings with four buttons, review changes and confirm any needed restart. Choosing the next boot mode leaves playback running. | `f94060e` · `panel_forms.py`, `panel_settings.py`, `runtime_config.py`, `enable-startup.sh`, `test_panel_settings.py` |

### Phase 4 · MIDI and hardware

| ID | Change | Where to review |
| --- | --- | --- |
| 25 | Send Start, Stop and 24 ticks per quarter note from the internal sequencer. Skip late ticks and avoid echoing external clock. | `8cabc78`, `26f5547` · `midi_transport.Clock`, `ble_midi.py` |
| 26 | Resolve numbered or alphabetical program banks, prepare audio and effects on a worker and recheck edits before switching. Guard queued saves against a changed bank. | `8cabc78`, `26f5547`, `6bcd778` · `midi_transport.Programs`, `storage.py`, `test_desktop.py` |
| 27 | Apply bend by MIDI source and channel. Keep fractional sample positions when the wheel centers. Synced loops keep their timing. | `8cabc78`, `1f7fcdc` · `bank_midi.py`, `bank_render.py` |
| 28 | Keep Record as the pedal default. Add Sustain and Off, with cleanup on release, retrigger and disconnect. | `8cabc78`, `26f5547` · `bank_midi.py`, `midi_settings.py` |
| 29 | Identify the selected Bluetooth radio by address across HCI renumbering. Filter automatic capture to sources associated with that radio. | `d07f61d` · `bluetooth_adapter.py`, `virtual_input.py`, `test_bluetooth_adapter.py` |
| 30 | Read two independent rotary encoders with optional switches and reversible directions. | `0495b9f` · `physical_controls.py`, `test_physical_controls.py` |
| 31 | Assign three GPIO status LEDs, validate pin use and release the outputs on exit. | `0495b9f` · `physical_controls.py`, `pi_setup.py` |
| 32 | Add a dedicated footswitch, including gated playback and hold-to-record. | `0495b9f` · `physical_controls.py`, `test_physical_controls.py` |
| 33 | Read compatible Linux batteries, UPS devices and INA sensors away from audio callbacks. The warning has no shutdown action. | `0495b9f` · `power_monitor.py`, `test_physical_controls.py` |
| 34 | Wait for an absolute MIDI knob to meet or cross the current value. Re-arm on manual changes. Leave relative controls immediate. | `8cabc78`, `26f5547` · `midi_pickup.py`, `test_midi_performance.py` |

## Sampler and recordings

- `bec26c2` added per-pad tuning, sequencer metronome support and automatic
  Gate/One-shot choice based on the recorded take length.
- `c5ac560` added a slot clipboard and individual WAV sample library. The
  library directory can be configured independently of the bank directory.
- `ad7f01e` added bar-length takes, playable slices and library audition.
- `94ec300` added resampling, pad groups, loop smoothing, bank history and
  configurable performance shortcuts. `f7943c2` bounded edit history and
  added recovery for interrupted WAV export.
- `7cd197a`, `1e5dd9d`, `0517be1` and `f5d513f` evolved recording into an
  armed workflow. A single Record press enters record mode. The destination
  pad starts the take. A second Record press inside the double-tap interval
  latches. A later second press cancels arming. See `record_button.py` for
  current source ownership and release behavior.
- `fc98325` prevents the Key Mode source pad from looping. `1649815` marks the
  Key Mode source in terminal, desktop and supported hardware grids.
- `00c9841` and `b9dc84e` restore the last bank and session state. Bank
  saving, import, editing and recording use separate safety checks. See
  `bank.py`, `bank_capture.py`, `bank_render.py`, `samples.py`, `storage.py`,
  `sequencer.py` and `session_restore.py`.

## MIDI, numpad and pad controls

- `0698112` added the advertised BLE MIDI receiver alongside USB MIDI.
  `da5d42f`, `594de00` and `9979ff9` cover the MIDI monitor and its command.
  `83fe061` handles disappearing ALSA MIDI ports during enumeration.
- `5804b46` exposed pitch and strip/effect controls to MIDI CC. `5690c94`
  added confirmation for CC swaps and defaults for strip arrows. `6ddde02`
  lets MIDI Learn listen across inputs. `82b78e5` made the selected mapping
  defaults and removed the separate channel-10 note transpose.
- `ce25a4e` uses values 2–127 for ordinary switches. Navigation CCs are a
  special case: `2009279` uses a 120 press threshold and a lower release
  threshold to prevent repeat spam. Strip arrows default to CC 90–93. Use
  `midi_settings.py` and `performance_cc.py` for current mappings.
- `92595cf`, `d9a5b71` and `0b02ca1` added pad layouts, colors and origin
  choices. The 3×3 layout starts at bottom left by default. Page turn and
  last-played pad selection are shared with controllers.
- `4e508d1`, `655976e`, `f5d513f`, `c91224b` and `ec5b5ff` evolved direct
  Quick Control Strip keys. The current behavior is immediate action followed
  by calibrated repeat. A held navigation key does not open the menu. Holding
  Switch page opens it. `keypad_config.py` and `pad_navigation.py` are the
  current sources of truth.
- `97adb64` defaults a newly paired dedicated Bluetooth numpad to the chosen
  isolated primary input. `c750737` added guided navigation learning. Isolation
  should apply only to the selected device; verify on physical hardware.

## Displays and hardware

- `d72badd` and `b368785` added CrowPi2 joystick navigation and calibration.
  `c17faf4` and `78ff7d1` improved calibration and noise filtering. The axis
  threshold is configurable. `4fe205a` restricts the joystick to the same
  settings strip used by the TUI.
- `11048ec` added Pirate Audio color LCD and SSD1306 OLED output. `2cfe992`
  added Pirate button navigation and the explicit SPI0 no-MISO setup needed
  for the display. That overlay conflicts with SPI0 readback used by the
  CrowPi2 joystick. `51ce421` accounts for display rotation and makes double
  taps optional. `a184fdd` added the separate Pirate Audio Speaker DAC option.
- `4aca502`, `21b33b4` and `82c8aa2` unified pad, meter, waveform, sequencer,
  file and menu state across displays. `857aebf` refreshes promptly on input.
  `44754b3` and `833c3e2` improved OLED wrapping and color-grid sample names.
  The 16×2 display has much less space and uses concise labels and page counts.
- RGB and LCD state colors, selection accents, brightness and screen pages are
  configurable. Check `panel_view.py`, `panel_draw.py`, `panel_controls.py`,
  `graphic_display.py`, `rgb_matrix.py`, `hardware.py`, `joystick.py` and
  `standalone.py`. Do not assume a successful import proves wiring or display
  visibility.

## Bluetooth audio and routing

- `0702f856` introduced automatic routing of incoming Bluetooth audio through
  `sampi_input` with reconnect handling. `85c9bda`, `eb5e70a` and `2d6ef02`
  improved persistent pairing-agent lifetime, trust and explicit A2DP profile
  handling. `5dfa019` added pairing from the running input screen.
- `9487249`, `1cbec22`, `e4eacf6` and `5e3d76d` grouped and simplified
  Bluetooth/configuration controls. Current standalone and terminal flows
  share existing Bluetooth management modules rather than doing device work
  in the audio callback.
- The intended architecture and unresolved guarantee of silence outside
  Sampi are documented in the handoff. Preserve native physical output,
  virtual app capture and existing BLE MIDI when changing Bluetooth audio.

## Reliability, setup and UI

- `038ed95` separated audio/UI paths, versioned preferences and added an
  offline simulator. `e2dd070` added configuration backup and recovery tools.
  The OS image builder exists, but the user deferred image work.
- `b9dc84e` and `c72dbd8` improved startup with absent audio devices, device
  rescanning, session restoration, safe mode, update rollback and USB sample
  import. Source rollback does not roll back OS package or firmware changes.
- `f044a2b` added fixed terminal dimensions. `b4f3459` restored grouped
  category-first configuration and an Advanced section. `f39b1cf` added
  selectable Back entries in terminal, configuration and standalone menus.
- `75064c2` added startup progress, driver checks, connection feedback,
  trusted-controller retry and Quick Settings. Startup checks do not prove
  that a connected speaker is audible or a display is physically visible.
- The later UI work added category descriptions, an overview linked to
  settings, guided setup, audio status, scrollable warning details, compact
  bank status, non-overwriting Save As and explicit dirty-bank choices.
  `UI_GUIDE.md` documents the current user-facing workflows.

## Recent changes to review

- `7056078` separates silent pad events and Key Mode voice steals in the
  warning report. `e97e015` corrects advice for variable callback sizes.
- `c039b25` sets short one-shot envelopes when creating Tape Cuts and Slow
  Glass banks. Existing banks and source WAVs are preserved.
- `efc6156` changes the full grid spacing and strip headings in
  `terminal_draw.py`. `ddeb73d` adds compact connection notices in
  `interface.py`. See `test_terminal_ui.py` for layout coverage.
- `3a3ec56` sets Git, systemd and fallback pagers to `cat` in `sampi-update`.
  The running shell parses the updater before it replaces itself. An older
  updater can still pause while fetching this change. See the
  [upgrade instructions](README.md#update-sampi) and `test_update.py`.

## Practices for follow-up work

Check `git status` in both worktrees before editing. Work in WIP, preserve
unrelated changes, and transfer only tested work to local development. Do not
assume older commit descriptions describe current behavior. Use focused tests,
add a regression for a demonstrated bug and keep bank/configuration migration
compatible. Do not write to the user's real audio settings, user banks, device
services or running Pi as part of local tests.
