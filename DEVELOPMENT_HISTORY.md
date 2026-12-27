# Sampi implementation history

This companion to [DEVELOPER_HANDOFF.md](DEVELOPER_HANDOFF.md) records the
main features implemented before and during the recent UI work. Commit IDs are
landmarks for source review. Later commits may supersede the behavior described
in an earlier commit title. Read the current code before making changes.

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
