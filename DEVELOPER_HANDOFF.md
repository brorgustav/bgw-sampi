# Sampi developer handoff

This document records the state of the project after the UI and standalone
work. Verify the current branch and working tree before changing anything. It
is a snapshot, not a substitute for reading the code or testing on hardware.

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
- `keypad_config.py` supports guided learning of navigation keys. Saved keys
  remain compatible with the earlier calculator naming. `pad_navigation.py`
  handles quick-strip repeats. Initial actions are immediate, repeats start at
  360 ms, and holding a navigation key no longer opens the main menu. Holding
  Switch page still opens it.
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
- `audio_settings.detect_rate` can probe active physical devices at startup.
  A manual `--rate` overrides automatic selection. `storage.py` rescales
  compatible bank audio and trim/loop points in memory when the engine rate
  differs. A later save writes at the active engine rate.
- `starter_kit.py` installs Pocket Orchestra, Tape Cuts and Slow Glass banks
  and their CC0 WAV files. Installation is opt-in and does not overwrite
  existing files. Tape Cuts and Slow Glass use one-shot playback by default.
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
use a 2 ms attack and 3 ms natural-end release to soften one-shot edges. The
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
