# Instrument mode

Use Sampi as a dedicated keyboard instrument. A single program can hold
thousands of recordings at different keys and strike strengths. Play softly
for a soft recording and press harder for a brighter one. Sampi plays each
recorded pitch at its original speed and fills the gaps from nearby recordings.

## First use

1. Save your current Sampi project. On the Pi, use the usual Sampi installation
   or update. If you have the new code and an existing virtual environment,
   run `sh install-commands.sh` in the repository to refresh the shortcuts.
2. Run `mkdir -p ~/Sampi/Instruments`. Put one folder of WAVs or one
   `.sampiinst` file per sound inside it. The player uses your own samples.
3. Check what Sampi found. These commands work while a sampler session is running.

   ```bash
   sampi-instrument --list
   sampi-instrument 1 --check
   ```

4. Connect your keyboard and run `sampi --instrument`. To start with the first
   sound, use `sampi --instrument 1`. Both commands start the same player
   as `sampi-instrument`.
5. Press **Q** to exit, or **Ctrl+C** in headless mode. Run `sampi` to return
   to your pad project.

On the Pi, starting either live player closes the previous Sampi audio session,
including a running headless service. It leaves the boot preference unchanged.
The instrument player remembers its last program in `~/.config/sampi/last-instrument`.
The sampler keeps its own last project. The programs share output and controller
preferences. Instrument volume and octave adjustments last for this session.

## Play

| Control | Action |
| --- | --- |
| MIDI keyboard | Play notes with velocity, pitch bend and real key releases |
| Local keyboard or numpad | Play slot 1 or Page pad 1 is the first key. Each following slot adds one semitone |
| Terminal | Play short previews using `Z S X D C V G B H N J M ,` from the first key to the next octave |
| Left / Right or mapped Navigate Left / Right | Previous or next instrument |
| Up / Down or mapped Navigate Up / Down | Shift the computer keyboard and mapped pads one octave |
| Terminal + / − or mapped Volume up / down | Change playback volume by two percentage points |
| Pirate buttons | Left and right change programs. Increase and decrease adjust volume. Follows the display rotation |
| Space or Escape | Stop sounding notes and reset pedal, bend and channel levels |
| Enter | Retry a failed selection |
| Q | Quit |

The keyboard starts at your saved **Pad 1 note**, or C4 on Auto. MIDI uses
the incoming note numbers. Use `--transpose -12` to shift both down one
octave. SSH terminals supply a press without a reliable release, so previews
last up to 700 ms. For sustained playing use a MIDI keyboard or a mapped HID
connected to the Pi. A device-specific HID profile stays independent of the
shared map.

MIDI **CC64** holds notes, **CC7** sets channel volume, **CC11** controls
expression, **CC120** silences that channel, **CC121** resets its controllers
and **CC123** releases its notes. The pedal sustains through the original
recording, up to its natural end. Program Change 0 selects program 1, 1
selects program 2, and so on through 127. Use numbered filenames for stable
ordering. Run `sampi-instrument --list` to see the mapping.

## Use a full sample set

A simple instrument looks like this.

```text
~/Sampi/Instruments/
  01 Studio Grand/
    C3_v040.wav
    C3_v090.wav
    C3_v127.wav
    F#3_v040.wav
    F#3_v090.wav
    F#3_v127.wav
  02 Strings.sampiinst
```

- Use one directory per instrument with the WAVs directly inside it. Point at
  the actual sample subfolder if your pack has several instruments or versions.
- Accepts integer PCM WAV at 8, 16, 24 or 32 bits, mono or stereo, 8–192 kHz.
  Playback uses signed 16-bit samples at the source rate and interpolates
  to the active output rate. There is no 30-second pad limit.
- Names such as `C4.wav`, `Db4.wav`, `Piano_F#4.wav` and `60.wav` identify
  a root note. MIDI note 60 means middle C. For packs that call it C3, use
  `--middle-c C3` when playing or packing the folder. This changes how names
  are read and leaves the audio untouched.
- `C4_v040.wav` covers strikes through 40. The next layer starts at 41.
  `60_127.wav` uses numeric MIDI note and velocity. The highest available
  layer covers remaining velocities. Missing pitches use the closest root
  with ties going to the lower one. Duplicate root and velocity pairs are rejected.
- Use `--library "/path/to/sets"` for a different program directory.
  A direct folder path works too, even outside your library.

### Prepare a fast-loading copy

Run this once on a computer that has the sample set and Sampi installed.

```bash
sampi-instrument "/path/to/Studio Grand" --pack "$HOME/Sampi/Instruments/01 Grand.sampiinst"
sampi-instrument "$HOME/Sampi/Instruments/01 Grand.sampiinst" --check
```

In a source checkout, replace `sampi-instrument` with `.venv/bin/python instrument.py`.
The self-contained file stores its note map, attack audio and tails. Copy just
that file to the Pi. The original folder stays intact. Packing refuses to
replace an existing destination. The packed file fixes the root names to their
MIDI numbers, so the Pi needs no `--middle-c` override.

### SamplerBox-style definitions

Sampi reads a keyboard-oriented subset of `definition.txt` beside the WAVs.
For example, a set with two sampled velocities can use these lines.

```text
%%mode=keyb
%%velmode=accurate
Piano_%notenamev3.wav,%velocity=1,%velolevs=2
Piano_%notenamev9.wav,%velocity=2,%velolevs=2
```

The supported tokens are `%notename`, `%midinote` and `%velocity`.
Use `%velolevs` for ordinal layers. `%%velmode=accurate` scales the
chosen recording by velocity. `%%velmode=sample` preserves the level recorded
in each layer. `%%gain` sets a linear level multiplier. Check the warnings
for ignored options and unmatched files. Multi-voice definitions, embedded
sustain loops, release samples, SFZ and SoundFonts are outside this player.
Use `--release 150` for a 150 ms release.

## Standalone and performance

```bash
sampi --instrument --headless
sampi --instrument --headless --usb-midi --voices 8 --block 512
sampi --instrument --midi all --channel 1
sampi --instrument --no-pirate-audio --no-hid
```

Output selection, rate, channel count, MIDI inputs and Pirate LCD follow
Sampi settings unless overridden. Instrument mode opens only playback. It
does not start microphone capture, the pad bank, virtual audio routes, FX
or the sequencer. The regular player starts no Instrument mode code or workers.

The Pi Zero family defaults to eight voices. Other boards default to sixteen.
A saved block size takes precedence over the fallback of 512 frames on Zero
and 256 elsewhere. Use `--voices` and `--block` to try different settings.
Smaller blocks give the audio callback less time. Start with eight voices and
512 frames on a Zero 2 W.

The first part of each recording is kept in memory, normally 160 ms with
a 32 MiB cap per program for attack PCM. During a switch the current and
pending attacks can briefly coexist. A background reader streams the tails
into a bounded cache. Leave the storage connected. A failed switch keeps
the previous sound playable. Move past the failing entry or retry with Enter.

- **Underruns** indicate playback gaps reported by the output driver. Try
  fewer voices or increase the block size one step.
- **Stream misses** mean a tail page arrived too late. The affected voice stops.
  Check storage speed and try a packed copy on local storage.
- **Peaks limited** counts blocks exceeding the 16-bit range. Lower volume.
- **Stolen** counts voices replaced at the polyphony limit.
