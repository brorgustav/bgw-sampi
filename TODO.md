# Sampi wishlist

Original feature numbers. Selection indicates priority, not verification.

## December sampler review

The numbers in this section come from the earlier review. Checked items
are implemented. [Remaining items for Apple Notes](Sampi-Later.txt).

### Musical features

- [ ] 6. ADSR envelope with adjustable curves
- [ ] 8. Musical scales for the numpad
- [x] 10. Detect a recording’s pitch and set its root note
- [ ] 11. Per-pad reverb and delay sends

### Sampling workflow

- [x] 12. Slice samples automatically at drum hits
- [x] 13. Suggest smooth loop points
- [ ] 14. Compare original and edited audio
- [x] 15. Overdub audio onto a loop
- [x] 16. [Launch loops on the next beat or bar](UI_GUIDE.md#launch-a-loop-on-the-beat)

### Interface

- [ ] Follow up on the OLED after the Pirate Audio LCD. Check the Piano keys, note readout and A/B layer names on a physical 128×64 display.
- [x] 18. Show all playing notes and the active voice count
- [x] 20. Performance dashboard

## December 29 feature selection

These are the numbers from the follow-up list. See the [player guide](UI_GUIDE.md)
and [implementation history](DEVELOPMENT_HISTORY.md#december-29-sampler-changes).

- [x] 7. Chop a sample at transients into empty, unlocked pads
- [x] 8. Suggest and audition loop points
- [x] 9. Detect pitch and set the sample root for Key Mode
- [x] 10. Overdub a loop, compare and keep or discard the pass
- [x] 13. Edit the chance of a step playing
- [x] 14. Ratchets for up to four hits within one step
- [x] 15. Arrange patterns with repeats and mute group changes
- [x] 16. Performance dashboard with notes, voices, meters and load
- [x] 17. Show available shortcuts while holding a modifier
- [x] 19. Undo and redo across samples, mixer and sequencer
- [x] 20. Optional MIDI pad light feedback

## Current planning notes

For the separate Apple Notes checklist, see the
[implementation map](DEVELOPMENT_HISTORY.md#audio-reliability-standalone-ui-and-midi-hardware).
It covers 2, 4, 6 and all of phases 3 and 4, with a
[Pi verification checklist](DEVELOPER_HANDOFF.md#physical-verification-still-needed).

The numbered lists below preserve the original wishlist and priorities. They are
not a current implementation checklist. Several entries still under Backlog
now exist in the source, including:

- 19, 22, 29–30 and 34–35 — choke groups, metronome, polyphony, slices,
  saturation and bitcrusher.
- 39–50 — master effects, monitoring, the step sequencer, patterns and
  chaining, swing, performance WAV capture, loop points, crossfades, mute/solo
  and count-in. For audio overdubs use Pad → Sample tools → Overdub loop.
- 53–54 and 59–61 — MIDI clock input and output, configurable channels,
  Program Change bank switching and pedal behavior.
- 64 — Bluetooth adapter selection and a live connection dashboard.
- 62, 66–70 and 72–79 — MIDI monitoring, waveform and level displays, sample
  names, system status, settings, help, mappings, bank/sample editors, startup
  progress and compact-display support.
- 83, 86–91 and 94–95 — CrowPi2 buttons, Pirate Audio, GPIO buttons, rotary
  encoders, OLED, LEDs, footswitch, shutdown and power monitoring.
- 98 — optimized idle and pitched playback with a repeatable comparison.
  Zero 2 W performance still needs physical measurements.
- 101–103, 107, 109, 111–113 and 115–116 — audio warning monitoring,
  reconnection and recovery paths, diagnostics, installation, hardware presets,
  versioning, changelog, update rollback and configuration backup.

These notes describe code availability, not verification on every Pi or
controller. Review [DEVELOPER_HANDOFF.md](DEVELOPER_HANDOFF.md) for the open
Realtek audio issue, Bluetooth limitations, test status and current priorities.
The flashable OS image remains deferred. The browser configuration page was
excluded from the user's current plug-and-play request.

## Selected (24)

- 01 · Per-sample volume
- 02 · Automatic normalization
- 03 · Delete individual samples
- 08 · Automatic saving and restoration
- 10 · Adjustable microphone gain
- 16 · Chromatic pitch playback
- 17 · Reverse playback
- 23 · Tap tempo
- 52 · Configurable MIDI mappings
- 55 · BLE MIDI automatic reconnection
- 56 · Alternative BLE gatttool bridge
- 57 · Pi model-specific BLE configuration
- 58 · Multiple simultaneous MIDI controllers
- 65 · BLE MIDI peripheral advertising
- 71 · Bluetooth and USB connection indicators
- 75 · Audio device selection menu
- 80 · MIDI configuration screen
- 81 · Automatic Pi model detection
- 82 · Automatic audio device detection
- 85 · CrowPi2 LCD
- 92 · I2S DAC configuration
- 93 · USB audio profiles
- 96 · Audio latency measurement
- 97 · Automatic buffer optimization

## Implemented on development (22)

- 84 · CrowPi2 RGB matrix
- 51 · MIDI learn
- 63 · USB MIDI hot-plugging
- 05 · Rename samples
- 06 · Copy and move samples between slots
- 07 · Multiple sample banks
- 09 · WAV import and export
- 15 · Manual start and end editing
- 18 · One-shot, gate and loop modes
- 20 · Attack and release envelopes
- 27 · Stereo panning per sample
- 28 · Velocity-sensitive playback
- 31 · Reverb
- 32 · Delay and echo
- 33 · Low-pass and high-pass filters
- 36 · Compressor and limiter
- 108 · Interactive sampi-config

- 11 · Adjustable silence trimming
- 12 · Adjustable pre-record buffer
- 13 · Sound-activated recording
- 24 · BPM adjustment
- 49 · Mute and solo individual pads

## Backlog (82)

- 04 · Clear entire bank
- 14 · Multiple undo levels
- 19 · Choke groups
- 21 · Recording overdubs
- 22 · Metronome
- 25 · Quantized recording
- 26 · Time stretching without pitch change
- 29 · Adjustable polyphony
- 30 · Sample slicing
- 34 · Distortion and saturation
- 35 · Bitcrusher and lo-fi effects
- 37 · Equalizer
- 38 · Per-sample effects
- 39 · Master effects
- 40 · Live input monitoring
- 41 · Sequencer with 16, 32, 48 or 64 steps per pattern
- 42 · Multiple patterns
- 43 · Pattern chaining
- 44 · Swing adjustment
- 45 · Live performance recording
- 46 · Export performance as WAV
- 47 · Adjustable loop start and end
- 48 · Loop crossfading
- 50 · Count-in
- 53 · External MIDI clock sync
- 54 · MIDI clock output
- 59 · Configurable MIDI channels
- 60 · MIDI program changes for switching banks
- 61 · Sustain pedal configuration
- 62 · MIDI activity monitor
- 64 · Bluetooth adapter selection
- 66 · Redesigned color TUI
- 67 · Waveform preview
- 68 · Input and output level meters
- 69 · Sample names and durations
- 70 · CPU and RAM display
- 72 · Settings menu
- 73 · Keyboard shortcut help
- 74 · Configurable keyboard shortcuts
- 76 · Bank browser
- 77 · Sample editing screen
- 78 · Startup splash
- 79 · Compact displays
- 83 · CrowPi2 button matrix
- 86 · Pirate Audio HAT
- 87 · Generic GPIO buttons
- 88 · Rotary encoder
- 89 · OLED
- 90 · External LEDs
- 91 · Footswitch
- 94 · Safe shutdown button
- 95 · Battery and power monitoring
- 98 · Zero 2 W optimization
- 99 · Real-time scheduling
- 100 · C++ engine
- 101 · Dropout detection
- 102 · Audio device reconnection
- 103 · Crash recovery
- 104 · Power loss recovery
- 105 · Memory-efficient storage
- 106 · Faster startup
- 107 · Hardware diagnostics
- 109 · One-line installation
- 110 · Flashable Sampi OS
- 111 · Hardware-specific installation
- 112 · Version numbering
- 113 · Changelog
- 114 · GitHub releases
- 115 · Update rollback
- 116 · Backup and restore
- 117 · Uninstall
- 118 · Factory reset
- 119 · Automated GitHub testing
- 120 · Stable and experimental channels
- 121 · Browser controls
- 122 · Mobile interface
- 123 · Wireless sample transfer
- 124 · Wi-Fi hotspot
- 125 · OSC
- 126 · Remote configuration
- 127 · Network MIDI
- 128 · Remote audio preview


## Live sampling wishlist

1. Audio dropout capture (implemented, opt-in)
2. One-button loop audition (implemented)
3. Undo last pad edit
4. Sequencer count-in and bar-length recording (implemented)
5. Chromatic sample slices (implemented)
6. Sample-library audition (implemented)
7. Combined Bluetooth connection screen (implemented)
8. Recallable mute groups (implemented)
9. Favorite strip settings
10. Record the stereo performance to WAV
