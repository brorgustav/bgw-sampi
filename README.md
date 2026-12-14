# SamplePi

## Play without a microphone

Double-click SamplePi-Demo.command or run `./SamplePi-Demo.command`.
This generates a temporary read-only instrument, independent of your saved bank.
Use Space to repeat and Escape to stop. Try Z with A and 1, then tap 3
on each beat and 2 on beats two and four.

| Keys | Sounds in order |
|---|---|
| 1 2 3 4 | Kick, snare, closed hat, open hat |
| Q W E R | Low tom, clap, rim, bell |
| A S D F | Bass C, Eb, F, G |
| Z X C V | Cm7, Ebmaj7, Fm7, Gm7 |

On the Pi, use `.venv/bin/python sampler.py --demo --headless --midi auto`
with a controller connected. MIDI notes 36–51 trigger the pads.
Run `.venv/bin/python demo.py` to regenerate SamplePi-preview.wav offline.

## Mac 16-pad sampler

Double-click SamplePi.command or run `./SamplePi.command`. Allow microphone access
for the launching app. Recreate the environment if necessary with
`python3.14 -m venv .venv` then `.venv/bin/python -m pip install numpy sounddevice pygame-ce mido python-rtmidi`.
Run tests with `.venv/bin/python -m unittest -v`.

    1 2 3 4
    Q W E R
    A S D F
    Z X C V

Hold Shift and hold a key or click and hold a pad to replace its recording.
Release either to finish. Tap to play, Space to retrigger the selected pad,
Esc to stop all. Each pad holds up to 30 seconds in RAM and plays one voice.
Different pads overlap. Loud mixes can clip. Use headphones to avoid recording
the other pads through the microphone. Closing the window discards unsaved changes.

### Save and restore

After recording, press **Command+S** (Ctrl+S on Linux) and wait for Saved.
This replaces the desktop bank at `~/SamplePi/bank.zip`. Startup restores
it automatically. The archive contains 16 individual WAVs in pad order.
Use `./SamplePi.command --project ~/SamplePi/set2.zip` for another bank.
A missing desktop project starts empty. A damaged one stops startup.

For Pi playback copy the ZIP to the Pi and add `--project /absolute/path/bank.zip`
to the headless service options. Match the recording rate and allow enough
seconds per pad. The headless player restores the bank at startup and keeps
any further recordings in RAM only.

Run `./SamplePi.command --midi auto` to add MIDI. Notes 36–51 correspond to
pads 1–16 in row order. Hold CC64 and a note to record, release either to
finish. For Pi standalone use `--bank --headless --midi auto` in the service
options below. GPIO and terminal controls still address pad 1 only.
The bank requires NumPy. The Pi setup installs it. Copy source files only,
excluding the Mac .venv folder. The CrowPi2 matrix is not wired up yet.

## Original single-pad mode (without --bank or --gui)

Single-take sampler for Raspberry Pi OS. The microphone stays open while running.
Only REC stores audio. No live monitoring, file writes or automatic playback.
A new recording immediately discards the previous take. Exiting loses the take.

## First run on the Pi

Copy the project to ~/bgw-samplepi. Run as your normal user.

    cd ~/bgw-samplepi
    sh setup-pi.sh
    .venv/bin/python sampler.py

Setup installs dependencies, tests the engine and lists devices. To repeat just
the report, run `sh diagnose.sh`. Start with low speaker volume. Enter r plus
Return, say a word, then s plus Return. Use p plus Return repeatedly to restart
the sample, s to stop and q to quit. Playback during recording is ignored.
Recording ends automatically after 30 seconds.

If defaults fail, use PortAudio indices from the Python list, which can differ
from ALSA card numbers. For example, substitute your indices here.

    .venv/bin/python sampler.py --input 2 --output 4 --rate 48000 --block 256

Unique device name fragments also work and may survive reboot better.
Both devices must support the same rate. Try 44100 or an ALSA plug device if
needed. For stereo capture use --in-channels 2 (left channel only). Mono plays
on both speakers by default. Use --out-channels 1 for mono hardware.

## Standalone controls

Connect a MIDI controller before launch. Try the following in a terminal first.

    .venv/bin/python sampler.py --midi auto

Any nonzero Note On restarts the take at original pitch. Note Off is ignored.
Hold sustain (CC64 ≥64) to record and release to finish. A controller without
CC64 needs another recording control. Use an exact quoted port name in place of
auto if multiple controllers are connected. Restart after reconnecting MIDI.

Alternatively use --gpio REC PLAY with two verified free BCM numbers for
individual normally open buttons connected to ground with internal pull-ups.
This does not scan the CrowPi2 matrix. Leave GPIO disabled until wiring is
confirmed. Add --headless to run without terminal input.

## Optional startup on Raspberry Pi OS with systemd

Test the chosen options manually first. The following example assumes MIDI
and working default audio devices. Edit samplepi.env for your setup.

    cd ~/bgw-samplepi
    echo 'OPTIONS="--midi auto"' > samplepi.env
    mkdir -p ~/.config/systemd/user
    cp samplepi.service ~/.config/systemd/user/
    systemctl --user daemon-reload
    systemctl --user enable --now samplepi.service
    journalctl --user -u samplepi.service -n 40

For boot without login, enable lingering with `loginctl enable-linger "$USER"`.
Check device permissions before relying on unattended startup. The service
retries every five seconds after failure. After option changes run
`systemctl --user restart samplepi`. Disable with
`systemctl --user disable --now samplepi`. Disable lingering only if you
enabled it solely for this service.

## Performance checks

Run `python3 -m unittest test_sampler` without any audio dependencies. On the Pi,
test short taps and repeated play triggers. Watch the audio warning counters.
At 48 kHz, 256 frames span 5.33 ms. Try 128 then 64 if stable, or 512 for
dropouts. This is the block duration, not total latency. Capture boundaries
are block-granular and buffered microphone audio can cut off the end of a word.
Leave a short pause before releasing REC. Measure actual response by recording
a button click and speaker onset together with an external recorder.

### Recording edits in 16-pad mode

The microphone keeps up to 50 ms of recent input in RAM while idle.
This audio counts toward the recording limit and may include a sound just
before the button press. The sampler trims the edges around peaks reaching
about −42 dBFS, leaving up to 3 ms before and 20 ms after. Quiet takes
with no qualifying peak retain their full duration. Up to 1 ms of fade
at either end reduces clicks. Retriggering can still interrupt a waveform.

- Cmd/Ctrl+U restores the latest take before trimming and fades, including pre-roll.
- Cmd/Ctrl+Z restores the pad as it was before the latest recording, even after U.
- Only the most recent recording has recovery data. Starting another take
  replaces that history. Saving stores the current edits, not the recovery data.
- Launch with `./SamplePi.command --raw` to skip pre-roll, trimming and fades.

## Per-pad loops in both 16-pad modes

Right-click a pad to start or stop its loop. Press L to do the same for
the last selected pad. If the pad is already sounding, it finishes the
current pass before wrapping. A normal pad tap restarts from the beginning
and keeps looping enabled. Escape or losing window focus stops everything.

MIDI notes 52–67 toggle loops for pads 1–16. Note Off does not stop a loop.
Recording over a pad or restoring its audio stops that pad's loop.
Other pads keep playing. Use headphones to avoid recording speaker bleed.

By default loops repeat at their individual lengths without crossfading.
For timing a phrase by hand, use `./SamplePi.command --raw` to preserve the
record interval. Loop switches are temporary and do not change saved audio.
In the demo try right-clicking Z and tapping A, 1 and 2 over the chord.

## Synchronized looping

Try `./SamplePi-Demo.command --sync`. Right-click Z to start a two-second
chord cycle, then right-click A. The bass waits for the next cycle, plays
for one second and rests for one second. Tap 1 and 2 for immediate drum hits.

- Press T while all loops are stopped to switch modes. MIDI CC80 selects
  sync at values 64–127 and independent looping at 0–63. On the Pi add
  `--sync` to the 16-pad service options. This flag implies bank mode.
- The first loop starts from frame zero and sets the cycle. L, right-click
  or MIDI notes 52–67 queue additional loops. Amber WAIT means queued.
  Toggle again to cancel or stop. The bar above the waveform tracks the cycle.
- Each loop plays at original speed and rests until the next whole cycle.
  A take just over one cycle therefore repeats every two cycles. Playback
  applies short edge fades without changing the saved take.
- Pad taps, Space and MIDI notes 36–51 trigger immediate one-shots over the
  synced layer. They can add volume. Recording still starts and stops manually.
- Removing the first loop keeps the clock running for remaining loops.
  Stop the final loop or press Escape to reset the clock. Sync stays enabled
  until toggled off or the app exits. Banks do not store timing settings.
