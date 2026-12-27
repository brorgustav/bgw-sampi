# Sampi · Standalone sampler plan

For the separate Apple Notes checklist, see the
[development review for items 2, 4, 6 and phases 3–4](DEVELOPMENT_HISTORY.md#audio-reliability-standalone-ui-and-midi-hardware).
The P and W numbers below keep their original meanings.

## The vision

**Turn it on, record a sound, play it immediately, shape it by ear and make music.** Sampi should feel like an instrument you could buy, put on a desk and use at a gig. Every routine task must work from the front panel without a computer, serial console, SSH or network connection.

A musician should be able to pick an empty pad, press **REC**, see the input level, finish the take and hit that pad immediately. Turn a knob to trim the attack. Press **KEYS** to play the sound melodically. Keep drums going on the other pads. Save, power down safely and pick up the same project tomorrow.

The CrowPi2 and Pi Zero 2 W are the prototype. Support two builds with one sampler engine. Keep a budget DIY version with all development features and a dedicated front panel version. USB and Bluetooth numpads, USB and BLE MIDI, GPIO buttons and displays should work together in both builds. Keep the terminal for development, diagnostics and servicing.

### Proposed front panel

```text
┌───────────────────────────────────────────────────┐
│                       SAMPI                       │
│   INPUT         ┌────────────────┐       MASTER   │
│     ◉           │01 KICK  120 BPM│         ◉      │
│                 │START    0.023 s│                │
│                 └────────────────┘                │
│      ◉            ◉           ◉            ◉      │
│    START         END        PITCH        LEVEL    │
│                                                   │
│ [SAMPLE] [EDIT] [KEYS] [LOOP] [FX] [SHIFT]        │
│                                                   │
│   [13]   [14]   [15]   [16]         [BANK]        │
│   [09]   [10]   [11]   [12]         [SAVE]        │
│   [05]   [06]   [07]   [08]         [UNDO]        │
│   [01]   [02]   [03]   [04]         [TAP]         │
│                                                   │
│        [● REC]      [■ STOP]      [▶ PLAY]        │
└───────────────────────────────────────────────────┘
```

Keep **INPUT** and **MASTER** dedicated. Use four endless encoders for the current page. The labels above show the Edit page. Show the touched parameter and its value immediately. Hold **SHIFT** for fine adjustment. Provide a visible route to every secondary page, including Mixer and Sequencer. Confirm the layout on a physical prototype before committing to a PCB.

| Page | Encoder 1 | Encoder 2 | Encoder 3 | Encoder 4 |
|---|---|---|---|---|
| Sample | Input gain | Trigger threshold | Pre-roll | Monitor level |
| Edit | Start | End | Pitch | Level |
| Keys | Octave | Fine tune | Attack | Release |
| Loop | Loop start | Loop end | Crossfade | BPM |
| Mixer | Volume | Pan | Attack | Release |
| FX | Effect | Parameter 1 | Parameter 2 | Wet/dry |
| Sequencer | BPM | Swing | Pattern length | Quantize |

### Product decisions

- **On the panel** — give recording, pads, transport, undo, levels and panic immediate access. Show the selected pad, mode and changed value. Use the matrix for pad states and switch to the input meter during a take.
- **Automatic** — manage audio buffers, memory, voice allocation, device recovery, backups, startup and hardware detection in the background. Give a clear warning and a way out when recovery fails.
- **Service tools** — keep benchmarks, raw error logs, USB history, temperature, detailed load meters and advanced tuning accessible to maintainers. Avoid interrupting a performance with diagnostic text.
- **Deferred** — decorative animations, a terminal redesign and remote interfaces can wait. Revisit a native engine only if measurements identify a bottleneck.
- **Compatibility** — retain existing banks, shortcuts, MIDI mappings and setup options. Reuse the same commands across the panel, calculator, MIDI and terminal. Keep effects work last.

## Delivery plan

[Engine](#a--audio-engine) · [Hardware](#b--hardware-and-controls) · [Sampling](#c--sampling-and-editing) · [Performance](#d--performance-and-midi) · [Projects](#e--projects-and-standalone-operation) · [Effects](#f--effects-last) · [Feature register](#feature-register)

### Starting point

This plan uses development commit `bd37132` as its baseline. Existing capabilities include 16 pads, in-memory playback, live trim, USB and BLE MIDI, device-specific Key Mode, calculator mappings, recording meters on the RGB matrix, bank ZIPs and basic stream retries. Verify each on the target hardware before marking its standalone workflow complete.

The earlier engine and performance prototypes passed local software tests in a temporary checkout. That checkout disappeared before publication. The recording and performance blocks were rebuilt on the published baseline. The recovered code passed 203 local software tests. Pi hardware validation remains open. The prototype has also experienced ALSA playback errors, occasional replay jumps and a backlit LCD with no visible text.

### How to finish a block

1. Work in a persistent `wip` worktree. Keep unfinished code off `development`.
2. Run focused regression tests and the full suite. Record the commit, test platform, results, hardware still untested and rollback point.
3. Move a passing, self-contained change to `development`. Publish separately. Keep `main` for explicitly approved releases.
4. Test on the Pi with real audio and controllers. Record the result before checking off a hardware milestone. Preserve project backups before migration tests.

### A — Audio engine

**Goal** — a held chord or loop survives recording, editing, saving and controller changes.

- [ ] **A1 · Recover and measure.** Compare the recovered work against the published baseline on the Pi. Log Pi model, sample rate, buffer size, latency, CPU load, temperature, RAM and audio warnings.
- [ ] **A2 · Record safely.** Preallocate take and undo buffers, use circular pre-roll, reduce lock time and move heavy processing off the callback. Keep immediate preview. Reject stale background results after undo or a replacement take.
- [ ] **A3 · Replay predictably.** Test retriggers at different offsets, live trim, synced loops, gates and pitched voices. Keep voice limits and stealing predictable under load.
- [ ] **A4 · Recover audio.** Detect stalled callbacks, retry transient opens, identify reconnected devices safely, restore interrupted takes and preserve unsaved work. Report the affected side and recovery state.
- [ ] **A5 · Tune the Pi.** Stress-test pads plus Key Mode while recording with both displays enabled. Choose conservative defaults from measured results. Keep overrides in service settings.

**Local recording and playback checks** — Tests cover interrupted replacement
takes, trimmed audio and loop markers, wrapped pre-roll, oversized stereo
callbacks, retrigger priority and muted Key Mode releases. Raw restore and
edit undo reuse existing buffers. Tests check that late gain processing and
subsequent recordings leave restored clips intact. Repeat these
checks on the Pi during the exit test.

**Measurement tooling** — Run `sampi --audio-report` on the Zero 2 W.
Record the commit and attached hardware with each report. Local tests cover
timing, recovery events and late callbacks from retired devices. The live
baseline comparison and hardware stress session are still open.

**Exit test** — run a 30-minute session on the Zero 2 W. Record warning counts and worst callback time. Verify repeatable starts, no unexplained dropouts, no lost previous take on mic removal and safe handling of a missing or ambiguous output.

### B — Hardware and controls

**TUI shortcuts alongside B1**

- [x] Make H show shortcuts for the active screen, including calculator mode. Add a searchable action list with the current bindings.
- [x] Offer direct pad mute, solo, playback mode and duplicate actions. Show the destination and confirm before replacing audio.
- [x] Add direct selection for pads 13–16 alongside F1–F12. Keep number keys available to calculator mode.
- [x] Remap digit shortcuts with one assignment per key and a separate calculator layout. Restore individual or section defaults.
- [ ] Extend remapping to letter shortcuts and detect conflicts within each screen. Keep Esc available for stopping playback on the performance screen.


**Goal** — operate the instrument without opening a terminal.

- [ ] **B1 · Shared commands.** Define select, trigger, release, record, stop, adjust, undo, save and panic once. Preserve source, channel, press/release and selected slot. Route the existing numpad, MIDI and terminal through these commands before adding GPIO.
- [ ] **B2 · Prototype the panel.** Map 16 pads, dedicated transport, mode keys, Shift, input gain, master volume and four encoders. Add debouncing, acceleration, fine adjustments and pickup for absolute knobs.
- [ ] **B3 · Provide feedback.** Verify LCD text and contrast independently of the audio engine. Test RGB state colors, input meter, clipping, loop position and Key Mode. Rate-limit updates and skip unchanged frames.
- [ ] **B4 · Connect controllers.** Pair Bluetooth keypads from the panel, isolate only the selected keypad and reconnect after sleep. Preserve USB and BLE MIDI alongside it.
- [ ] **B5 · Navigate without a console.** Make settings, device selection, pairing, recovery and shutdown reachable with encoders and buttons. Provide a usable fallback when the LCD is absent.

**Exit test** — unplug the computer. Starting cold, select a pad, record, trim, play, change volume, pair a controller, save and shut down using only hardware. Confirm that disconnecting one controller leaves the others working.

### C — Sampling and editing

**Goal** — finish a playable sample by listening and turning knobs.

- [ ] **C1 · Capture.** Show input level, clipping, threshold, armed state and remaining time. Provide headphone and direct monitoring with a safe default level. Add count-in and optional silence stop.
- [ ] **C2 · Edit.** Show waveform and cursor, zoom, adjust both trim markers by frame, audition, snap to zero crossings and reset. Keep the original until the player explicitly commits a destructive operation.
  - [x] Add frame nudges on CC22/23, deeper terminal zoom and trim waveforms for the RGB matrix and 16×2 LCD. Covered by local software tests.
  - [ ] Check the marker colors and LCD glyphs on the CrowPi2 while playing and recording. Measure callback timing with both displays active.
- [ ] **C3 · Shape and organize.** Add loop crossfades, pitch and fine tuning, normalize, reverse, name, copy, move, delete, preview before replacement and multi-level undo/redo.
- [ ] **C4 · Create new material.** Add manual slices, transient detection, internal resampling and overdubs. Keep feedback paths controlled and prevent accidental overwrites.

**Exit test** — capture a transient, trim it, loop it, slice it across pads, resample a performance and undo a replacement while another pad plays.

### D — Performance and MIDI

**Goal** — play melodies and drums simultaneously without either controller taking over the other.

- [ ] **D1 · Share MIDI controls.** All enabled note inputs play the same Key Mode instrument. Target the last played or selected sample for Key Mode, trim and mixer CCs. Verify simultaneous USB and BLE play and disconnects on the Pi.
- [ ] **D2 · Make mappings recallable.** Add per-device maps, MIDI Learn, channel selection, shared mapping defaults and reconnect behavior. Preserve slot 1 at note 48, or 36 on channel 10 with default mappings. Keep CC16 slot selection, CC17/18 trim and CC21 Key Mode remappable.
- [ ] **D3 · Make expressive playing reliable.** Add pitch bend, sustain without record-pedal conflicts, velocity, choke groups, attack, release, mono/poly behavior, mute, solo and a physical panic gesture.
- [ ] **D4 · Add timing.** Implement tap tempo, metronome, clock input/output, quantized capture and loop launch. Define what happens when the external clock stops.
- [ ] **D5 · Sequence.** Build a 16-step pattern editor, swing, overdubbing, pattern switching, chaining and performance recording/export.

**Exit test** — perform with USB and BLE controllers sending overlapping notes. Unplug one during a held chord, reconnect it and verify other pads, loops, shared selection and panic behavior.

### E — Projects and standalone operation

**Goal** — turn the instrument off and come back to the same music.

- [ ] **E1 · Protect projects.** Validate before replacing a bank. Add incremental autosave, atomic publication, rotating backups, recovery after interruption and a portable complete export. Verify older ZIPs.
- [ ] **E2 · Load smoothly.** Prepare banks in the background, check available RAM, switch only after validation and retain the current bank if loading fails. Add fast bank selection, per-project settings, WAV exchange and USB storage.
- [ ] **E3 · Boot and shut down.** Restore the last working project and audio route, provide a recovery boot gesture and implement safe physical shutdown. Preserve existing console, TUI and headless startup options for service use.
- [ ] **E4 · Support the instrument.** Add hardware diagnostics, bounded logs, device history, last working settings, update rollback, USB updates and a confirmed factory reset that protects user projects.
- [ ] **E5 · Prepare a release.** Test fresh installation, upgrades, storage-full behavior, offline operation, power loss on disposable copies and recovery. Document hardware wiring, supported boards and the panel controls.

**Exit test** — restore a deliberately damaged test project from backup, boot without a controller, reconnect it, import/export WAV files and roll back a failed test update without changing the saved music.

### F — Effects last

**Goal** — add creative processing within the measured audio budget.

- [ ] **F1 · Measure.** Profile existing filters, delay, reverb, compressor and limiter. Reuse working buffers and verify bypass behavior.
- [ ] **F2 · Route.** Define per-slot and master processing, wet/dry control and gain staging. Smooth parameter changes to avoid clicks.
- [ ] **F3 · Expand.** Add tempo delay, improved reverb, bitcrusher, saturation and EQ. Expose useful parameters through the panel and MIDI CCs.
- [ ] **F4 · Recall.** Save and restore presets and routing. Repeat the engine stress test with the heaviest supported combination.

**Exit test** — compare dry and bypassed output, sweep hardware controls while playing, save and reload a preset, and verify audio deadlines under load.

## Feature register

The checkboxes above track delivery. The tables below preserve the ideas discussed, including existing functions, optional tools and deferred work. Inclusion does not promise a feature in the first hardware release.

### Product roadmap · P01–P100

Use **P** for the most recent 100-item list. The original repository wishlist uses **W** below. For example, P21 means incremental bank saving, while W21 means recording overdubs.

#### Audio stability

| ID | Block | Feature |
|---|---|---|
| P01 | A | Dedicated recording buffers |
| P02 | A | Reduce audio callback locking |
| P03 | A | Background recording processing |
| P04 | A | Circular pre-recording buffer |
| P05 | A | Preallocated Key Mode processing buffers |
| P06 | A | Automatic USB audio device rediscovery |
| P07 | A | Audio callback watchdog |
| P08 | A | Automatic recovery from stalled audio |
| P09 | A | Restore the previous sample after an interrupted recording |
| P10 | A | Consistent retriggering from the chosen start point |

#### Performance and tuning

| ID | Block | Feature |
|---|---|---|
| P11 | A | sampi-benchmark offline performance test |
| P12 | A | Automatic Raspberry Pi model tuning |
| P13 | A | Configurable maximum polyphony |
| P14 | A | Intelligent voice stealing |
| P15 | B | Configurable terminal refresh rate |
| P16 | B | Adaptive RGB and LCD refresh rates |
| P17 | A | Economy, Balanced and Performance profiles |
| P18 | A | Realistic combined recording and playback stress tests |
| P19 | A | RAM usage monitoring |
| P20 | A | CPU temperature and throttling monitoring |

#### Storage and reliability

| ID | Block | Feature |
|---|---|---|
| P21 | E | Incremental bank saving |
| P22 | E | Background bank loading |
| P23 | E | Automatic bank backups |
| P24 | E | Corrupted bank recovery |
| P25 | E | Automatic crash recovery |
| P26 | E | Last known working audio configuration |
| P27 | E | Safe startup mode |
| P28 | E | Persistent error logs |
| P29 | E | USB connection history |
| P30 | E | sampi-doctor diagnostic command |

#### Sampling and editing

| ID | Block | Feature |
|---|---|---|
| P31 | C | Dedicated recording screen |
| P32 | C | Live waveform while recording |
| P33 | C | Zoomable trim editor |
| P34 | C | Automatic zero-crossing trim |
| P35 | C | Adjustable loop crossfade |
| P36 | C | Automatic silence detection |
| P37 | C | Resample the sampler output |
| P38 | C | Multiple undo and redo levels |
| P39 | C | Recording countdown |
| P40 | C | Automatic recording stop after silence |

#### MIDI and controllers

| ID | Block | Feature |
|---|---|---|
| P41 | D | Independent mappings per MIDI controller |
| P42 | D | Share Key Mode across MIDI inputs |
| P43 | B | Interactive Bluetooth numpad pairing |
| P44 | B | Multiple simultaneous numpads. Implemented in TUI and headless mode. Verify mixed USB, Bluetooth, MIDI and GPIO with both displays on the Pi. |
| P45 | D | MIDI controller connection dashboard |
| P46 | D | MIDI clock synchronization |
| P47 | D | MIDI pitch bend in Key Mode |
| P48 | D | Sustain pedal in Key Mode |
| P49 | B | Calculator modifier and secondary functions |
| P50 | D | MIDI panic button |

#### Displays and interface

| ID | Block | Feature |
|---|---|---|
| P51 | B | Redesigned terminal interface |
| P52 | B | Context-sensitive LCD information |
| P53 | B | Customizable RGB colors |
| P54 | B | RGB playback progress animation |
| P55 | B | RGB Key Mode visualization |
| P56 | B | RGB startup animation |
| P57 | A | Audio buffer health indicator |
| P58 | B | Hardware connection dashboard |
| P59 | B | Configurable display brightness and sleep |
| P60 | A | Live performance statistics screen |

#### Effects

| ID | Block | Feature |
|---|---|---|
| P61 | F | Optimized effects engine |
| P62 | F | Individual slot effects |
| P63 | F | Realtime filter controls |
| P64 | F | Delay synchronized to BPM |
| P65 | F | Improved reverb |
| P66 | F | Bitcrusher |
| P67 | F | Tape saturation |
| P68 | F | Compressor and limiter improvements |
| P69 | F | MIDI CC effects mapping |
| P70 | F | Save and recall effects presets |

#### Physical controls and monitoring

| ID | Block | Feature |
|---|---|---|
| P71 | B | Physical knobs and rotary encoders |
| P72 | B | Dedicated hardware button mapping |
| P73 | B | Shift button for secondary functions |
| P74 | B | Knob pickup to prevent parameter jumps |
| P75 | B | Context-sensitive knob assignments |
| P76 | B | Standalone hardware menu navigation |
| P77 | E | Safe shutdown button |
| P78 | E | Automatic startup into the sampler |
| P79 | E | Restore the last project at startup |
| P80 | C | Headphone monitoring |

#### Sample manipulation and timing

| ID | Block | Feature |
|---|---|---|
| P81 | C | Direct input monitoring |
| P82 | B | Master volume control |
| P83 | C | Sample slicing |
| P84 | C | Automatic transient detection |
| P85 | D | Choke groups for drums |
| P86 | C | Chromatic sample tuning |
| P87 | C | Fine pitch adjustment |
| P88 | D | Quantized recording |
| P89 | D | Quantized loop launching |
| P90 | D | Metronome |

#### Performance, storage and maintenance

| ID | Block | Feature |
|---|---|---|
| P91 | D | Pattern sequencer |
| P92 | C | Overdub recording |
| P93 | C | Sample preview before replacing |
| P94 | E | Quick bank switching |
| P95 | E | USB storage support |
| P96 | B | Parameter reset gestures |
| P97 | E | Per-project settings |
| P98 | E | Factory reset |
| P99 | E | Firmware updates from USB storage |
| P100 | B | Screenless operating mode |

### Additional workflows discussed

- **Recording sources** — USB microphone, external audio interface, virtual input from other Pi applications and internal resampling. Keep input routing and monitoring explicit.
- **Controller alternatives** — USB MIDI host, BLE MIDI central and peripheral roles, nanoKEY bridge fallback, computer keyboard, number pad, CrowPi2 buttons and a future custom front panel.
- **Terminal and service access** — arrow and F1–F12 selection, remappable calculator pages, Key Mode toggle, live settings and MIDI CC parity, warning monitor and report export.
- **Hardware feedback** — armed versus recording indicators, temporary input meter, clipping, selected pad, playback position and automatic return to the previous display. Include isolated tests for the LCD, RGB matrix and seven-segment display.
- **Installation and upkeep** — shell installer with selectable hardware and BLE options, virtual environment recovery, demo and record/playback commands, volume controls, startup selection, branch-aware updates, local-change protection, explicit replacement with backup and support for renamed directories.
- **Release hygiene** — license, privacy checks, ignored local files, verified development builds, release backups and a simple setup tutorial.

### Original wishlist · W01–W128

These are the original IDs and descriptions from [TODO.md](TODO.md). The group records the historical classification in that file. Check current code and hardware before using it as a completion report. The two numbering systems intentionally overlap.

| ID | Original feature | Original group |
|---|---|---|
| W01 | Per-sample volume | Selected |
| W02 | Automatic normalization | Selected |
| W03 | Delete individual samples | Selected |
| W04 | Clear entire bank | Backlog |
| W05 | Rename samples | Implemented on development |
| W06 | Copy and move samples between slots | Implemented on development |
| W07 | Multiple sample banks | Implemented on development |
| W08 | Automatic saving and restoration | Selected |
| W09 | WAV import and export | Implemented on development |
| W10 | Adjustable microphone gain | Selected |
| W11 | Adjustable silence trimming | Implemented on development |
| W12 | Adjustable pre-record buffer | Implemented on development |
| W13 | Sound-activated recording | Implemented on development |
| W14 | Multiple undo levels | Backlog |
| W15 | Manual start and end editing | Implemented on development |
| W16 | Chromatic pitch playback | Selected |
| W17 | Reverse playback | Selected |
| W18 | One-shot, gate and loop modes | Implemented on development |
| W19 | Choke groups | Backlog |
| W20 | Attack and release envelopes | Implemented on development |
| W21 | Recording overdubs | Backlog |
| W22 | Metronome | Backlog |
| W23 | Tap tempo | Selected |
| W24 | BPM adjustment | Implemented on development |
| W25 | Quantized recording | Backlog |
| W26 | Time stretching without pitch change | Backlog |
| W27 | Stereo panning per sample | Implemented on development |
| W28 | Velocity-sensitive playback | Implemented on development |
| W29 | Adjustable polyphony | Backlog |
| W30 | Sample slicing | Backlog |
| W31 | Reverb | Implemented on development |
| W32 | Delay and echo | Implemented on development |
| W33 | Low-pass and high-pass filters | Implemented on development |
| W34 | Distortion and saturation | Backlog |
| W35 | Bitcrusher and lo-fi effects | Backlog |
| W36 | Compressor and limiter | Implemented on development |
| W37 | Equalizer | Backlog |
| W38 | Per-sample effects | Backlog |
| W39 | Master effects | Backlog |
| W40 | Live input monitoring | Backlog |
| W41 | 16-step sequencer | Backlog |
| W42 | Multiple patterns | Backlog |
| W43 | Pattern chaining | Backlog |
| W44 | Swing adjustment | Backlog |
| W45 | Live performance recording | Backlog |
| W46 | Export performance as WAV | Backlog |
| W47 | Adjustable loop start and end | Backlog |
| W48 | Loop crossfading | Backlog |
| W49 | Mute and solo individual pads | Implemented on development |
| W50 | Count-in | Backlog |
| W51 | MIDI learn | Implemented on development |
| W52 | Configurable MIDI mappings | Selected |
| W53 | External MIDI clock sync | Backlog |
| W54 | MIDI clock output | Backlog |
| W55 | BLE MIDI automatic reconnection | Selected |
| W56 | Alternative BLE gatttool bridge | Selected |
| W57 | Pi model-specific BLE configuration | Selected |
| W58 | Multiple simultaneous MIDI controllers | Selected |
| W59 | Configurable MIDI channels | Backlog |
| W60 | MIDI program changes for switching banks | Backlog |
| W61 | Sustain pedal configuration | Backlog |
| W62 | MIDI activity monitor | Backlog |
| W63 | USB MIDI hot-plugging | Implemented on development |
| W64 | Bluetooth adapter selection | Backlog |
| W65 | BLE MIDI peripheral advertising | Selected |
| W66 | Redesigned color TUI | Backlog |
| W67 | Waveform preview | Backlog |
| W68 | Input and output level meters | Backlog |
| W69 | Sample names and durations | Backlog |
| W70 | CPU and RAM display | Backlog |
| W71 | Bluetooth and USB connection indicators | Selected |
| W72 | Settings menu | Backlog |
| W73 | Keyboard shortcut help | Backlog |
| W74 | Configurable keyboard shortcuts | Backlog |
| W75 | Audio device selection menu | Selected |
| W76 | Bank browser | Backlog |
| W77 | Sample editing screen | Backlog |
| W78 | Startup splash | Backlog |
| W79 | Compact displays | Backlog |
| W80 | MIDI configuration screen | Selected |
| W81 | Automatic Pi model detection | Selected |
| W82 | Automatic audio device detection | Selected |
| W83 | CrowPi2 button matrix | Backlog |
| W84 | CrowPi2 RGB matrix | Implemented on development |
| W85 | CrowPi2 LCD | Selected |
| W86 | Pirate Audio HAT | Backlog |
| W87 | Generic GPIO buttons | Backlog |
| W88 | Rotary encoder | Backlog |
| W89 | OLED | Backlog |
| W90 | External LEDs | Backlog |
| W91 | Footswitch | Backlog |
| W92 | I2S DAC configuration | Selected |
| W93 | USB audio profiles | Selected |
| W94 | Safe shutdown button | Backlog |
| W95 | Battery and power monitoring | Backlog |
| W96 | Audio latency measurement | Selected |
| W97 | Automatic buffer optimization | Selected |
| W98 | Zero 2 W optimization | Backlog |
| W99 | Real-time scheduling | Backlog |
| W100 | C++ engine | Backlog |
| W101 | Dropout detection | Backlog |
| W102 | Audio device reconnection | Backlog |
| W103 | Crash recovery | Backlog |
| W104 | Power loss recovery | Backlog |
| W105 | Memory-efficient storage | Backlog |
| W106 | Faster startup | Backlog |
| W107 | Hardware diagnostics | Backlog |
| W108 | Interactive sampi-config | Implemented on development |
| W109 | One-line installation | Backlog |
| W110 | Flashable Sampi OS | Backlog |
| W111 | Hardware-specific installation | Backlog |
| W112 | Version numbering | Backlog |
| W113 | Changelog | Backlog |
| W114 | GitHub releases | Backlog |
| W115 | Update rollback | Backlog |
| W116 | Backup and restore | Backlog |
| W117 | Uninstall | Backlog |
| W118 | Factory reset | Backlog |
| W119 | Automated GitHub testing | Backlog |
| W120 | Stable and experimental channels | Backlog |
| W121 | Browser controls | Backlog |
| W122 | Mobile interface | Backlog |
| W123 | Wireless sample transfer | Backlog |
| W124 | Wi-Fi hotspot | Backlog |
| W125 | OSC | Backlog |
| W126 | Remote configuration | Backlog |
| W127 | Network MIDI | Backlog |
| W128 | Remote audio preview | Backlog |
