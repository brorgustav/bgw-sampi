# Sampi

```text
      (        _____ ___    __  _______  ____       )
   )   )      / ___//   |  /  |/  / __ \/  _/      (   (
  (  (  )     \__ \/ /| | / /|_/ / /_/ // /       (  )  )
 ( )  ) )(   ___/ / ___ |/ /  / / ____// /       )( (  ( )
  \(_/\_)/  /____/_/  |_/_/  /_/_/   /___/       \(_/\_)/
   '----'            ///  SAMPI  ///              '----'
```

Record a sound through a USB microphone, release the destination pad, and play it back at its original pitch. Sampi keeps audio in RAM and can run on a Raspberry Pi without a screen or keyboard.

Play **up to 37 pads** from a terminal, a MIDI controller or both. Each pad holds one sample of up to 30 seconds by default. Hold **Key Mode** and press two pads to [play them together](#shared-key-mode-and-sample-controls). [Per-pad A/B](#two-sounds-on-every-pad) is optional.

For a full keyboard sample set, run **`sampi --instrument`**. The [separate instrument player](docs/INSTRUMENT_MODE.md) handles multiple recorded notes and velocity layers. Save your current project before switching modes.

[Interface guide](UI_GUIDE.md) · [Update Sampi](#update-sampi) · [What changed](CHANGELOG.md) · [Listen to the demo](./Sampi-preview.wav) · [Try it on a Mac](#try-it-on-a-mac) · [Troubleshooting](#troubleshooting)

## Install on Raspberry Pi

You need a Pi running Raspberry Pi OS, internet access and headphones or speakers. Connect a microphone to record physical input. The first test works without MIDI. For the standalone tutorial, connect a USB MIDI controller with a sustain pedal.

> **CrowPi2 status** — The built-in 4×4 buttons have an optional SPI driver and calibration tool. Physical verification is pending. Audio routing and latency still need testing on the device.

### 1. Start the Pi

Already running Raspberry Pi OS? Skip to step 2.

For a fresh install, use [Raspberry Pi Imager](https://www.raspberrypi.com/software/) to write **Raspberry Pi OS Lite** to a spare microSD card. Use the 64-bit version on Pi 4 or 5. Writing the card erases it.

Set the hostname to `sampi`, create a username and password, configure Wi-Fi and enable SSH. Boot the Pi with the card inserted.

Open a terminal on the Pi, or connect from your computer. Replace `yourname` with the username you created.

```bash
ssh yourname@sampi.local
```

**Run the remaining installation commands on the Pi as your regular user.**

### One-command development install

On a fresh Pi with wget, run this as your regular user after the development
branch has been published. The script downloads the repository and opens
the installer. Existing checkouts are protected.

```bash
bash <(wget -qO- https://raw.githubusercontent.com/brorgustav/bgw-sampi/development/install-sampi.sh)
```

For an interactive wizard use a terminal for input. If you prefer to inspect
the script first, download it to a file and run it with Bash.

### 2. Download Sampi

For a fresh install, clone the repository so you can update it with Git.
Once the repository is public, these commands need no GitHub account or token.

```bash
sudo apt update
sudo apt install -y git
git clone https://github.com/brorgustav/bgw-sampi.git ~/bgw-sampi
```

Already installed? See [Update Sampi](#update-sampi) before replacing any files.

### 3. Run the installer

Connect the microphone and audio output first. Start with low volume.

```bash
cd ~/bgw-sampi
bash setup-pi.sh
```

The interactive installer opens a terminal dialog. Use **↑/↓** to select a
row, **←/→** to change a choice and **Space** to toggle a checkbox.
Press **Tab**, then **Enter** for Next. **Esc** goes back. **Q** cancels.
Saved settings are preselected.

1. **Audio** — choose an audio output and a recording source.
2. **MIDI and Bluetooth** — choose inputs and Bluetooth support. For a BLE
   keyboard, choose native and pair it after installation with `sampi-ble`.
3. **CrowPi2 and GPIO** — select the 4×4 buttons, RGB matrix, LCD and
   external record/play pins. For the LCD, enable I²C in `sudo raspi-config`.
4. **Numpad and gamepad** — leave **Auto-connect local HIDs** on to
   follow USB and Bluetooth controllers. You can choose a primary keypad
   or enable a [gamepad](#8bitdo-sn30-pro-gamepad) independently.
5. **Startup and installation** — choose the boot mode, driver set and checks.
   Choose **selected** to install only the drivers needed for your choices.
6. **Review** — press Enter on a setting to revisit it. Press **Tab** to
   highlight **Install**, then **Enter** to start. No packages or settings
   change before you confirm. Disabling features leaves existing packages
   and services in place.

Preview the dialog without installing or saving.

```bash
bash setup-pi.sh --wizard --plan
```

For the original numbered list, use `bash setup-pi.sh --menu`.
Explicit flags skip the dialog unless you add `--wizard`.
For example, `bash setup-pi.sh --rgb --ble native --tests quick` installs
directly. Updates reuse saved choices and keep the existing startup mode.

If the installer cannot use an existing Python environment, it moves it to
`.venv-backup-<timestamp>` and tries once with a fresh `.venv`. You can rerun
`bash setup-pi.sh` without moving folders yourself. Package download errors
do not trigger a backup.

### Add hardware after installation

1. On the Pi, run `sampi-config` as your normal user. Enable the device under
   **Hardware**. For a speaker board, use **Hardware → External hardware → Speaker / DAC**.
2. Press **S**. If anything is missing, choose **Review details** to see
   the packages, services and boot changes, then **Install and save**.
   Enter your sudo password if asked. A working setup saves immediately.
3. Reboot the Pi if requested. Otherwise relaunch Sampi for changes marked
   **Restart**. Sampi never reboots the Pi automatically.

For a device you already enabled, use **Hardware → Check hardware support**.
You can also run either command over SSH.

```bash
sampi-config --check-hardware     # Show what is missing
sampi-config --install-hardware   # Review and confirm repairs for saved devices
```

This checks software and Pi interfaces. A connected device still needs the
correct wiring, permissions and a hardware test. A generic **I2S DAC** or an
external battery sensor needs its own board driver. Sampi only chooses boot
overlays for the specific boards it supports.

**V** in Sampi and **Settings** on the display offer the same check as you
change a setting. On the display, choose **Install + save**. If a password
is required, repeat the change in `sampi-config` from a terminal. Pairing,
MIDI Learn and hardware tests can also offer setup before first use.
A cancelled or failed install leaves the new preference unsaved. Packages
and system changes already applied may remain. Fix the reported problem and
retry. Disabling a device keeps its drivers installed.

Setup backs up `/boot/firmware/config.txt` to a verified `config.txt.sampi-dac-*`
copy before changes. Review any conflicting custom overlays yourself. The
repair command leaves saved preferences, sample projects and startup choices
alone. On a Mac the settings editor skips Pi-specific installation.

<a id="optional-audio-profiles"></a>

<a id="audio-device-priority"></a>

### External hardware and audio output

1. In **sampi-config → Hardware → External hardware → Speaker / DAC**, choose a speaker board
   to enable at boot or leave **Auto** for most setups. Save and review any
   driver changes. Reboot if requested. **Hardware → External hardware → Speaker setup** can
   check a board you already selected.
2. In **Audio → Output → Audio output**, choose where you want sound.
   **Default** follows External hardware. Choosing a device by name always
   takes precedence. You can leave the Pirate Speaker HAT enabled and
   send stereo audio to a USB adapter.
3. Restart Sampi and check **Audio → Audio status**. If the selected adapter
   is unplugged, Sampi waits for it. It won't start playing on another speaker.
   If a replacement has a different name, select it in Audio output.

For a USB adapter without a microphone, choose a separate microphone in
**Audio → Input** or disable recording. An explicit `--input` or `--output`
overrides the saved selection for that launch.

| External hardware | What happens with Default devices |
|---|---|
| `auto` | Tries the last working device, then the system default or available hardware. Handles Pi HDMI conversion when available. |
| `system` | Uses the system default for each unassigned device without Sampi’s Pi HDMI conversion. |
| `hdmi` | Uses the Pi HDMI conversion route. Requires the `vc4hdmi` card. |
| `usb` | Looks for a single USB match for each unassigned physical input and output in use. Choose devices by name when several match. |
| `i2s` | Looks for one supported, already enabled I²S output. |
| `pirate-dac` | Uses the [Pirate Speaker HAT](#pirate-audio-speaker-dac) for mono playback over a stereo I²S bus. |
| `adafruit-bonnet` | Uses the [Adafruit Speaker Bonnet](#adafruit-speaker-bonnet) in stereo. Keeps your saved speaker and microphone choices. |

`sampi-audio` shows the next launch choices. To resume automatic playback
selection, set **Audio output** to **Default** and **External hardware** to
**Auto**. Switching back to Auto leaves installed drivers in place.

**Using a Bonnet with the Pirate LCD still connected?** See
[Keep the Pirate display and mute its speaker](#keep-the-pirate-display-and-mute-its-speaker).

**Switching between a Pirate Speaker and an Adafruit Bonnet?** Save your project
and power off the Pi before swapping boards. After boot, run the command for
the fitted speaker.

| Speaker | Command |
|---|---|
| Pirate Audio Speaker | `sampi-audio pirate-dac` |
| Adafruit Speaker Bonnet | `sampi-audio adafruit-bonnet` |

Review the proposed driver change. Sampi backs up the boot file before
switching its own driver block. If prompted to reboot, run `sudo reboot`
after saving your work. Restarting only the sampler leaves the old driver
loaded. A board without a readable HAT ID needs an explicit selection.
The LCD and buttons have separate settings.

If the correct speaker is already selected, **Settings → All settings → Hardware → External hardware →
Speaker setup** checks its driver without changing your other hardware.
You can also repeat the speaker command. With an older build, use
`sampi-config --install-hardware` and review all proposed changes.
`sampi-audio` without arguments and `sampi-doctor` show driver problems.
A missing microphone can show **Input waiting** while the speaker plays.

A fresh installation uses `auto`. Reinstalling without an option preserves
your choice. For example, `bash setup-pi.sh --audio hdmi` chooses HDMI during
installation. Sampi leaves an existing `ALSA_CONFIG_PATH` override intact.

### Restart Sampi and clean up devices

Open **Settings → All settings → System → Restart Sampi** from the grid or standalone
display. This works even when you haven't changed any settings.

- **Restart now** closes the current session and reopens the sampler in
  the same mode. Audio, MIDI, the virtual input, controllers and displays
  are released before Sampi starts again.
- **Reset USB + restart** lists USB sound cards with their physical ports.
  Cards used by Sampi appear first. Choose one and confirm the reset.
  Sampi closes its devices, resets that card, checks it and restarts.
  The reset briefly disconnects every function on that card. Other USB
  devices are left alone. With no USB card, go back and use **Restart now**.

Finish recording first. If you have unsaved edits, the in-app confirmation
offers to save the project. Cancelling leaves the sampler running. A failed
save cancels the restart. Neither option reboots the Pi.

The System action never waits for a password or an Enter key after closing
the display. If the card is unavailable or USB reset permission is missing,
Sampi still restarts. Look under **System → Startup & recovery → Device
checks** for the result. For a reset with a password prompt, use the
terminal Audio menu below.

The separate `sampi-config` command offers the same choices for an active
headless `sampi.service`. Save your project and stop recording first. This
external command cannot check or save another process's unsaved edits.

### Reset one USB sound card

From the grid, press **A** and choose **Reset USB audio**. In the separate
`sampi-config` command, use **Audio → Reset USB audio**. Pick a card by name
and port, then confirm. Choose **Refresh** to rescan. Inside Sampi the action
stops playback and restarts the sampler. It offers to save a changed project and
blocks a reset while recording. A busy card held by another app stays untouched.

From a shell, use either command as your normal user.

```bash
sampi-audio-reset --list
sampi-audio-reset
```

The first command only lists USB sound cards. The second asks for a number
and confirmation. **R** refreshes and **Enter** cancels. If Sampi has the card
open, use its in-app action or quit it first. You can also run
`python3 usb_audio_reset.py` from the repository.

The reset briefly disconnects all functions of the selected USB device,
including any built-in MIDI or buttons. It uses [usbreset](https://manpages.debian.org/trixie/usbutils/usbreset.1.en.html)
from `usbutils` and may prompt for sudo. Sampi rechecks the port and address,
tries to retain common playback volume and mute controls, and sends silence
to the card’s first playback device. This checks that the device accepts audio.
It cannot tell whether the analog output is audible. Input-only cards are
checked for reappearance without recording. No saved device choice changes.

Only devices visible to both USB and ALSA are offered. If a card is missing,
check `lsusb`, `aplay -l` and `arecord -l`. Check the cable, power and USB hub
if it is missing from `lsusb`. A USB reset cannot bring back an absent device.

### Playback volume

Run `sampi-volume 30` to set the default to 30% and update running samplers.
Run `sampi-volume` to check the default. The sampler shows the active project's
master volume, which can differ. Open **Tab → Settings → Shortcuts → Master volume**,
press **Right** and adjust with **+** or **−**. Press **Right** to finish,
return to the grid and press **K** to save the mix with the project.
For one-point adjustments on the grid, enable **Master volume** under
**Interface → Control strip** and select it with **Left/Right**.
In the legacy line prompt
press Enter after each command.
Use `v 30` to set 30%, `v` to check, or `+` and `-` for five-point steps.
Zero mutes playback. The initial 100% passes audio through unchanged.
Changing volume leaves the audio on your pads intact. Device defaults live
under `~/.config/sampi/`.

#### Link master volume to the sound card

1. Open `sampi-config` and choose **Audio → Output → Link master to device**.
2. Set it to **On**, press **S** and restart Sampi. This option starts off.
3. Check **Audio → Audio status**. **Device** shows the ALSA card and mixer
   in use. **Software** means Sampi is applying the volume itself.
4. Start low with `sampi-volume 15`. The master control, MIDI master CC,
   mapped buttons and encoders all control the same level.

The link runs while Sampi is open. It changes the selected sound card's
playback volume, which can affect other apps on that card. It leaves capture
gain and mute switches alone. Zero always silences Sampi. The level meter
shows the digital signal before the hardware mixer. **Record mix to WAV**
includes the master setting. The separate demo commands and diagnostic
mode use software volume.

When connecting, Sampi starts at the lower of the saved master and the
device level. If **Audio → Startup volume → Apply ALSA volume at startup**
is on, its configured or remembered level replaces the device level for this
first check. The resulting master is saved. After that, use Sampi to adjust
the device. External mixer changes do not move the Sampi control.

If Auto picks the wrong mixer, enter its exact name in **Audio → Startup
volume → Mixer name** and restart. Sampi falls back to software if it cannot
identify a unique output, find a playback mixer or write the level. It checks
again when the device reconnects. Switching the link off leaves the device
at its last hardware level.

### Configure Sampi

Run this as the same user who runs the sampler, without sudo.

```bash
sampi-config
```

The category menu opens directly in `sampi-config` and with **V** in Sampi.
Use **1–9** for the usual categories or **0** for **Advanced settings**.
Use ↑/↓ to select, Enter to open and ←/→ to adjust. **Esc** goes back
one level. **/** finds a setting and **H** shows help.

**Inside Sampi, settings save automatically.** Press **V** on the grid
or open **Settings** on the standalone display. Each arrow adjustment in
the TUI saves immediately. Inside a setting, **Esc** in the TUI or **Back**
(**A**) on the panel keeps the changed value, just like **OK** (**B**).
Back from a character picker returns to the text field first. In the TUI,
**Q** cancels a choice and **Ctrl+G** cancels text entry. Back never
approves a confirmation such as powering off Bluetooth or swapping MIDI CCs.

In the separate `sampi-config` command, Back keeps edits for review.
Press **S** to save them.
An asterisk marks unsaved changes. **Tab** on a category list reviews them.
**R** reverts unsaved changes, **D** restores the selected default, and **Q**
exits. In text fields use **Ctrl+U** to clear the value.

| Key | Category | Settings |
|---|---|---|
| 1 | Audio | Input, gain, monitoring, output, startup volume and setup |
| 2 | Sampler | Recording, trim, trigger, playback, sync, Key Mode and Chords |
| 3 | MIDI & Controllers | MIDI input, channel split, Learn, profiles, numpads and gamepads |
| 4 | Hardware | External hardware, speaker setup, screens, Pirate buttons, GPIO and RGB |
| 5 | Interface | Terminal size, pad layout, colours, strip and grid shortcuts |
| 6 | Storage | Projects, autosave, sample library and configuration profiles |
| 7 | Bluetooth | Paired devices, audio receiver, BLE MIDI, numpads and gamepads |
| 8 | Performance | Profile, voice limit, buffer size and live diagnostics |
| 9 | System | Startup, restart, updates and pending changes |
| 0 | Advanced settings | Audio engine, hardware tests, calibration, benchmarks, diagnostics and reset |

### Find hardware settings

Use the same paths in `sampi-config`, **V** on the grid and the standalone **Settings** menu.

| To change | Open under Hardware |
|---|---|
| Pirate LCD, CrowPi2 LCD, OLED, address or rotation | External hardware → LCD display |
| RGB mode, brightness, rotation or zigzag wiring | External hardware → RGB matrix |
| Font size, grid view, opening screen, colors or terminal FPS | External hardware → Display options |
| Default screen or page order | External hardware → Screen pages |
| Brightness, dimming or sleep | External hardware → Display power |
| Speaker board or driver check | External hardware → Speaker / DAC or Speaker setup |
| Pirate button wiring and gestures | Buttons and GPIO → Pirate mappings |
| CrowPi2 buttons and joystick | Buttons and GPIO → CrowPi2 controls |

**Pirate buttons** is the first row in **Pirate mappings**. Choose **standard**,
**legacy** or **off**. You can prepare bindings before enabling the Pirate LCD.
The direct **Hardware → Pirate mappings** shortcut opens the same settings.

### When settings take effect

**Audio → Input** offers Microphone, Application, Bluetooth + apps, Mixed and
Disabled (playback only, requires a saved project and autosave off). Choose
**Mixed** for microphone and apps. Set **Include Bluetooth** to add phone
audio. The source name shows the full combination on the sampler.
**Monitoring at startup** sets the default. Changing the live monitor
during a session leaves that default alone.

The selected setting shows when it takes effect. **Next launch** applies
when you next start Sampi. Inside the running sampler, **Live** takes effect
immediately. **Restart** saves now and takes effect on relaunch. **Session**
lasts until exit.
**System** indicates a Pi-wide change, including Bluetooth radio power.

Select Custom in **Performance** to edit buffer size and voice count.
Under **Hardware → External hardware**, adjust refresh rates for LCD and OLED
in **LCD display**, LEDs in **RGB matrix** and the terminal in **Display options**.
The FPS settings control background animation. The panel requests a fresh
frame as soon as it processes a control change. Rapid inputs can share one
frame while the screen is busy. Hold and double-tap detection still apply.

Gain, MIDI assignments, input switching and grid appearance can change live.
For settings such as the output device or buffer size, Sampi offers **Later**
or **Restart now** when you leave settings. **Back** here means **Later**
and keeps playback running. Sampi asks once for the saved changes.
You can revisit settings or adjust live controls without being asked again.
Choose **System → Restart Sampi** when you're ready. A new edit that needs
a restart brings back the prompt. Cancelling a manual restart returns to
the menu you opened it from. If another editor changed the
same setting, Sampi keeps the newer saved value. Choose **Discard unsaved**
for a conflicting edit or **Later** for a pending restart, then reopen Settings.
Finish recording and release pedals before restarting. If the project has
unsaved edits, Sampi asks before saving it and restarting. It reopens the
current project unless you chose another path. A failed save leaves a star on
pending edits so you can correct, retry or discard them.

In **sampi-config → Audio → Input**, set **Monitoring at startup** to
**Off** (default), **Record only** or **Live**. For either enabled mode,
choose **Startup monitor %** (default 25%) and save. This applies on launch
in terminal and headless modes, including Bluetooth and microphone input.
The following session controls leave the saved default unchanged. Check compatibility before changing
sample rates. Some system tools require closing Sampi first.

Press **V** or choose **Menu → Settings**. Controls that work during playback
are on their normal settings pages. Use **/** in the terminal editor to find
a setting or locate a command. Finding a command never runs it.

Use **:** on the grid for session adjustments. **Enter** opens the matching
settings page and **Back** returns to the same row. Tempo belongs to the project.
Press **Tab** here for the slot mixer. **W → V** exports the warning report.

For first setup, close Sampi and run `sampi-config --setup`. Select a mic
and speakers. Watch the meter, press **T** for a test tone or **R** to
record and replay two seconds. **+/-** changes only the test volume.
**Enter** stages the selected devices, shared sample format and a starting
buffer (512 frames on Zero, 256 otherwise). The wizard selects Custom
performance and mic capture. Review changes, then press **S** to save.
Escape cancels. **Restore last tested devices** stages the last accepted
test settings. Use **Storage → Configuration profiles** to transfer
preferences in a private JSON file between matching builds. Check device
identities, isolation and project paths before saving an imported profile.

Use **Sampler → Pad settings and FX** for settings stored with a project.
Press **E** for individual pads, **Y** for effects, **G** for projects or
**M** for MIDI Learn. Press **K** to save project edits. Close other sampler
instances before opening audio tools. Standard Pi setup includes the LCD drivers.
The BLE receiver requires its optional setup packages. Headless startup uses the existing service
installer and enables lingering for your account.

Settings live in `~/.config/sampi/`. Confirmed preference resets and repairs
keep private copies of the previous settings in a `backup-*` directory there. When using standalone `sampi-config`,
volume updates live and other edits apply on the next launch. Explicit launch flags, including those in `sampi.env`,
take precedence. For example, `sampi --no-sync` temporarily disables saved
loop sync. An explicit MIDI selection replaces the saved controller route.
Headless startup uses `OPTIONS="--bank"` so MIDI follows your saved controller
route and each project recalls its own Sync loops setting. Sync starts off
by default. Tap tempo can turn sync on. In System, open Overview or Connections to
see the sync state and launch overrides. Standalone `sampi-config` shows
the saved setting and service options, while the running sampler shows
its own flags. Device names and paths are omitted from this list.

Setup and updates back up the two original generated options files with
`--bank --sync` or `--bank --sync --midi auto` in `~/.config/sampi/backup-startup-*/`
before replacing those exact templates. Custom files, including files
with comments, stay intact. Remove conflicting flags from `sampi.env`
to let the service follow the menus.

- `sampi-config --show` prints settings including device names, paths and
  any saved reconnect address. Redact those details before sharing output.
- `sampi --no-defaults` skips the new launch defaults for one session.
  Existing audio device, buffer, volume and MIDI assignment files still apply.
- **Reset settings to defaults** requires typing `reset`. In the shell editor,
  also press **S** to save.
  It leaves sample projects, Bluetooth pairings and startup service files intact.


### 4. Test the speakers and microphone

The installer adds eight commands in `~/.local/bin`. If this is your first install,
run `export PATH="$HOME/.local/bin:$PATH"` in the current terminal. Raspberry Pi OS
normally adds this folder on the next login. Leave the project folder in place.

Start at low volume. Run these commands separately from any directory.

```bash
sampi-demo                 # Play the demo track once without opening the mic
sampi-demo-full            # Record for 5 seconds and play it back once
sampi-demo-full 10         # Record for 10 seconds instead
```

Speak when you see **Speak now!** The recording stays in RAM and is discarded
after playback. Use 1–60 whole seconds. Press Ctrl+C to cancel. Both commands
support `--output`. The recording test automatically picks a shared rate and
input/output channels. It accepts `--input`, `--rate`, `--in-channels` and
`--out-channels`. It prints the chosen format before recording.
For example, try `sampi-demo-full 5 --input 0 --output 1` if those are your
PortAudio device numbers. Stop the startup service before testing if it owns
the devices. To add the commands to an existing installation after updating,
run `sh install-commands.sh` from the project directory.

#### Start the terminal sampler

Run `sampi` from any directory. Use `sampi --help` for options.

```bash
sampi
```

Start at **80×24** for a grid with pad names, playback modes, levels and pitch.
Below 60 columns or 16 rows, Sampi switches to the compact grid. The minimum
is 25×8. Expand to at least 60×16 to use the waveform editor or warning report.
See the [screen guide](UI_GUIDE.md#read-the-grid) for status messages.

Try `sampi --demo` without a microphone. Use **Interface → Pad layout**
in `sampi-config` or press **V** in Sampi. The rectangular grids start with
16 slots. Piano opens 19. Pad 1 starts at the lower left by default.

| Layout | Page 1 | Page 2 |
|---|---|---|
| 3×3 (default) | 1–9 | 10–16 |
| 4×2 | 1–8 | 9–16 |
| 4×3 (4 across) | 1–12 | 13–16 |
| 3×4 (3 across) | 1–12 | 13–16 |
| 4×4 | 1–16 | All visible on one page |
| [Piano](#piano-keyboard-layout) | 1–19 | All visible on one page |

These are the **Auto** sizes. **Interface → Pad layout → Sample slots** also
offers **19, 25, 32 or 37**. Piano shows every pad on one page. The other
layouts add pages as needed. [Map a keyboard](#set-up-one-keyboard) to keep
each key on the same slot across pages.

Use **0** to change pages. In **4×3** and **3×4**, play **1–9** and **F10–F12** on
page one, then **1–4** on page two. In 4×4, use function keys, mapped Play slot
actions, MIDI or the button matrix for pads above 9. Desktop also supports
clicking a pad. **J** toggles calculator mappings independently of layout.
On the Piano grid, use **Shift** with any shortcut letter that plays a pad.

1. Press **R**, press a pad number, make a sound and press **R** again to finish.
2. Tap **P** or **Space** to play. Pick another pad and record another take.
3. Press **L** to loop the selected sound. Select another pad and play over it.
4. **S** stops the selected slot. **Esc** stops all. **T** toggles sync while idle.
5. Press **K** to save the current project. Wait for **SAVED**. See
   [Switch projects](#switch-projects-with-g) for how Sampi chooses the startup project.
6. Press **Q** to exit. If prompted, press **Q** again to discard unsaved takes.

Recording replaces the selected slot. Moving during recording leaves the
take on its original slot. **U** undoes the last recording and **I** restores
its untrimmed audio. **Left/Right** selects a strip setting. **+** or **Up**
increases it and **−** or **Down** decreases it. For the original single-pad
prompt use `sampi --line` with r, s, p and q followed by Enter.

### Trim a clip while listening

Select a recorded slot and press **Z**, or press **Enter** in the slot mixer.
Move **Start** to play from the new start point through **End** once.
Move **End** to hear up to the last **250 ms** of the retained audio.
Each new position restarts playback, even after the sample has finished.
Sending the same value again leaves playback alone.

The control strip, numpad, MIDI knobs and standalone wave editor all work
this way. Playback follows the pad’s pitch, level, pan and mute settings.
A running loop or sequence keeps time underneath and becomes audible again
when the clip finishes. Press **P** to replay or **L** to loop. **J** previews
the **seam only**. This half-second mono preview plays across the loop join
at the pad’s pitch and level with its crossfade. It skips any Sync rest. It uses the pinned loop if set, otherwise the trim.
It leaves playing voices and the loop switch alone. **S** stops an active
join preview first, or stops the slot when there is no preview.

Waveforms automatically scale vertically to the loudest visible peak
inside the cut. **+** and **−** still zoom in time. Quiet recordings
can fill the preview too, so use the input meter and **CLIP** warning
to check recording level. The display leaves the sample and playback
volume unchanged.

On the strip, **Start** and **End** zoom around the cut on clips longer
than two seconds, up to 16×. A fine nudge (**<** or **>**) shows the exact
frame. In **Z**, use **,** or **.** for the same close-up. The **1:1** view
shows one frame per column for three seconds, then restores your previous
zoom. The locator shows which part of the full recording is visible.
On the standalone **Wave editor**, adjust **Start**, **End** or a loop
marker, then change **Zoom**. It stays on the last marker you moved.
Enable **Fine** to see individual frames while moving a marker.

Above the waveform **S** and **E** mark the trim. Below it **[** and **]**
mark a pinned loop. The vertical line tracks playback. **XF** gives the
crossfade in milliseconds.
The waveform stays open when you retrigger a pad. Play a different sample
from MIDI or a numpad to edit that clip immediately. Each slot keeps its own
markers. Function keys select slots silently, up to the number your terminal supports. The grid, LCD, RGB matrix and mixer
follow the last pad you hit, including MIDI notes. Releasing a note leaves
that pad active. Key Mode keeps its root sample.

- **Up / Down** selects the start or end marker. The highlighted waveform is the audible region.
- **Left / Right** moves by 1% of the clip. **, / .** moves one frame.
- **CC77** selects a slot. **CC82** moves the start and **CC83** moves the end.
  The markers stay at least one frame apart. Use **M** to change assignments.
- **CC84** nudges the start and **CC85** nudges the end. Use relative
  two's complement encoders. Send **1** to advance one frame or **127** to
  go back one frame. Values 1–63 move forward, 65–127 move back by 128 minus
  the value, and 0 and 64 do nothing. At 48 kHz one frame is about 21 µs.
  Keep ordinary absolute knobs on CC82 and CC83.
- **Backspace** restores the whole clip. **0** also resets it outside calculator
  mode. In calculator mode digit keys keep their pad mappings, including page
  switching. **Z** or **Esc** returns to the grid. **K** there
  saves the full recording and markers. WAV export includes only the audible region.

**CrowPi2 waveform** — With the RGB matrix or LCD enabled, open **Z** to keep
the waveform visible. Use **+** and **-** to zoom around the selected edge.
The terminal can zoom down to one frame per column for long clips. Outside
the editor, a MIDI trim adjustment shows the waveform for three seconds.
A fine adjustment shows up to 1,024 frames on the LCD and 4,096 on the matrix. Recording and
arming take priority, then the usual display returns.

- The matrix shows the full clip through 4× editor zoom. Beyond that it
  shows four times the LCD time span, centered on the selected edge when possible.
  Cyan bars show the kept audio and dim bars show the rest.
  Green at the top marks the start, red at the bottom marks the end, and
  white marks the active edge. Markers outside the zoomed view are hidden.
- The LCD shows the slot, **STA** or **END**, and the exact frame number.
  Its second line shows 16 waveform bars. Brackets mark the boundaries
  and a vertical line means both edges share one column.

Replaying a synchronized loop with **P** in the trim view plays the clip once
from its start and rejoins the shared beat after it finishes. Other slots keep time.
The sample editor's trim command cuts the recording itself. The recording
threshold (CC71) affects new takes only.

**Run `sampi` to use the grid and your MIDI keyboard together.** Sampi checks
for MIDI inputs every two seconds, including USB and connected Bluetooth
controllers. It skips MIDI Through. Pair and connect Bluetooth devices first
with `sampi-ble`. You can connect a keyboard while the grid is open.

Try `sampi --demo` for preloaded sounds. The MIDI line shows the last note
you pressed. Use the octave buttons on your keyboard to reach **48–63**
for slots 1–16. In live mode, record slot 1 with **R → 1 → R**, then play
note **48**. Notes **64–79** toggle loops on a standard project.
With the default MIDI map, the loop notes follow the active play range.

| Active slots | Play | Loop |
|---|---|---|
| 16 | 48–63 | 64–79 |
| 19 | 48–66 | 67–85 |
| 25 | 48–72 | 73–97 |
| 32 | 48–79 | 80–111 |
| 37 | 48–84 | 85–121 |

Use `sampi --no-midi` for terminal controls alone, `sampi --midi auto` for
the first controller or `sampi --ble nanoKEY` for a specific Bluetooth port.
Keyboard and MIDI share one project, loop clock and recording input. The screen shows
the selected pad's MIDI notes, pedal state, queued loops and recording status.
Finish a gated MIDI recording by releasing the note, and a terminal recording
with R. Esc stops either. Use the headless examples below to run without the grid.

### Expressive MIDI and clock

Open **sampi-config → MIDI & Controllers → Playing and pedals**.

- **Pitch bend** defaults to ±2 semitones. Choose 0 to disable or up to 24.
  A wheel affects its own port and channel in Key Mode and on MIDI-triggered
  pads. Synced loops keep their timing. Pad settings stay unchanged.
- **Pedal action** changes the mapped Record CC (CC64 by default) between
  Record, Sustain and Off. Sustain holds gated notes until release. Values
  2–127 engage it, 0–1 release it. One-shots and loops retain their behavior.
- **Knob pickup** waits for an absolute controller to reach or cross its
  current setting. It covers pad, mixer, FX and strip values. Relative
  encoders, buttons and mode selectors still respond immediately.

In **Clock and projects**, both features start off.

- **MIDI clock output** sends Start, 24 clocks per beat and Stop with the
  internal sequencer. Choose an output or **Virtual: Sampi Clock**. Other
  apps can subscribe to that port. External clock is never echoed. Open
  **System → Overview** in the running sampler to see the output state.
- **Program Change projects** uses ZIP files beside the active project. In
  **Numbered**, programs 0–127 match filename prefixes 001–128, for example
  `001 Drums.zip`. Duplicate numbers are rejected. **Alphabetical** uses
  case-insensitive filename order, starting at program 0. Sampi reads the
  next project in the background. Finish recording and save first. A failed
  load or a new edit keeps the current project. Switching stops existing voices.

### MIDI pad lights

If your controller accepts LED feedback, choose **MIDI & Controllers →
MIDI pad lights → LED output**. Leave it off unless you know which port
controls the lights. A synth or a MIDI loopback can play the messages as
notes or route them back to Sampi. Use a dedicated LED port or channel.

1. Choose **Note** for Note On velocities or **CC** for controller values.
   Set the channel your controller expects. The default is channel 1.
2. **First LED** is the address of pad 1. Set it to −1 to follow the
   first pad note (normally 48) or start at CC0. Higher pads use
   consecutive addresses. For a fixed start use 0–109 for notes or
   0–101 for CCs for 19 pads. For all 37 lights start at 91 or lower for notes
   and 83 or lower for CCs. Higher saved starts light only the pads that fit.
3. Set the values to match the controller's palette or brightness range.
   Zero turns a light off. The defaults are 12 loaded, 48 selected,
   96 playing, 3 muted, 64 armed and 127 recording. Recording takes
   priority over mute, then playing, selection and loaded state.
4. Save and restart Sampi. Open **MIDI & Controllers → MIDI activity**
   in the running sampler to see the connection state. Only the chosen
   output receives feedback. Sampi waits when two ports match the same
   name, reconnects when one is available and clears lights on normal exit.

Short hits flash for at least 75 ms. A Key Mode pair lights both pad
numbers. An optional A+B pad lights one. LED feedback is independent of audio output and MIDI clock. This
supports ordinary Note or CC messages. Controllers requiring a proprietary
lighting protocol need their own setup.

### Bluetooth adapters and connections

In `sampi-config`, open **Connectivity → Bluetooth devices → Live connections**.
Inside Sampi, choose **Settings → All settings → Connectivity → Bluetooth status** on the
terminal or panel. **Devices** manages paired devices and **Pair phone**
starts audio pairing. You can also press **?** on the grid and search for
**Controller status** to include MIDI and keypad activity.
Each radio shows its power, connected devices (+), offline pairings (−),
MIDI, keyboard or audio role, battery when reported, and the active sampler
audio route. Data refreshes every three seconds while visible. On older
installations, rerun setup to add the system Python D-Bus bindings.

**Connectivity → Adapter** defaults to Auto. To use one particular radio, choose
its address, save and restart Sampi. The [BlueZ adapter](https://manpages.debian.org/trixie/bluez/org.bluez.Adapter.5.en.html)
and [device](https://manpages.debian.org/trixie/bluez/org.bluez.Device.5.en.html)
properties identify the radio even after USB devices change order. The
selection applies to discovery, pairing, saved connections, BLE advertising,
the nanoKEY bridge and automatic A2DP capture. If the radio is missing, plug
it in or choose Auto. Sampi leaves ambiguous audio sources alone. Already
connected system MIDI and keyboard inputs still follow their input filters.
The master power switch continues to control all Bluetooth radios.

### Bluetooth power

Open **sampi-config → Connectivity → Bluetooth power → Enable Bluetooth**.
The default is **On**. To save power, select **Off**, press **S** and confirm.
Use SSH over Wi-Fi or Ethernet, or a wired keyboard. Switching off disconnects
**all Bluetooth devices on this Pi**, including Bluetooth keyboards and USB
Bluetooth adapters. You may be prompted for sudo to run `rfkill`.

Sampi skips BLE MIDI, Bluetooth numpads, Bluetooth gamepads and phone audio routing.
Bluetooth + apps falls back to application capture. USB audio, USB MIDI and
Wi-Fi remain available. Restart any separately running sampler to reload its
settings. Paired devices and controller mappings are kept. Save **On** to
unblock the radios. Reconnect devices as needed. Sampi leaves the radio state
alone on ordinary launches with Bluetooth enabled.

Check the soft block with `rfkill list bluetooth`. If a boot-time permission
error leaves the radio on, run `sudo rfkill block bluetooth`. To recover a
wireless keyboard from SSH, run `sudo rfkill unblock bluetooth` and save
**On** in Sampi before the next launch.

### Sample Bluetooth audio from a phone or computer

On Trixie, close Sampi and disconnect Bluetooth senders. Use your normal Pi
login and keep your current output settings. In `sampi-config`, set
**Audio → Input → Input mode** to **Bluetooth + apps**, press **S** and accept
setup. You can also use the project installer from the checkout.

```bash
bash setup-pi.sh --bluetooth-audio
sampi-a2dp status
sampi-a2dp pair Sampi
```

Already have the receiver packages and a working user audio session? After
updating, use `sampi-a2dp setup` to apply the capture rule separately.
Ordinary updates leave the receiver policy alone. The full installer requests
BlueZ, PipeWire, PipeWire-Pulse, WirePlumber, the Bluetooth SPA plugin and
PulseAudio tools. Resolve any BlueALSA conflict first. Setup checks for
running competitors and refuses package removals. It does not configure
ALSA, change the default sink, enable lingering or alter seat monitoring.

**Pairing** uses one interactive bluetoothctl agent for up to three minutes.
Omit the name to preserve the current alias. Check that status shows Audio Sink
advertised. Choose **Connectivity → Pair device → Phone or tablet** in
`sampi-config`, then select the receiver in the phone’s Bluetooth settings.
Sampi starts the pairing agent, opens discovery for up to three minutes and
closes discovery after pairing. Confirm the displayed device to trust it for
reconnection. For an already paired phone, choose **Connect**.
Open **sampi-config → Connectivity → Bluetooth devices** to see paired devices and
receiver status or choose **Set up receiver**. Select a device for Connect,
Disconnect, Forget and audio reconnection options. Forget asks for confirmation.
The **Pair device** menu also offers MIDI controller, Numpad, Gamepad / 8BitDo and Advertise MIDI.

**Verify silence before relying on it.** Start phone playback with Sampi closed.
**Pair inside Sampi** — Press **O** for Inputs, then **B**. Select the displayed
receiver on your phone within three minutes. Check the device name and address
before pressing **Y** to trust it for reconnection or **N** to skip trust.
With a four-way controller, choose **Trust device** on the LCD or **Yes**
in Inputs, then press **Right**. Each new phone starts on Skip trust or No.
Esc cancels discovery without removing an existing pairing. Press Esc after
completion to return to Inputs. On **Source**, press **Right**, choose **Bluetooth**, then press **Right** to record
from it. Pairing alone leaves the current input and monitoring unchanged.

Run `sampi-a2dp status` as the same user. Expect an A2DP capture source and
no Bluetooth playback warning. Stop playback if you hear it through speakers.
The [WirePlumber Bluetooth rule](https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/bluetooth.html)
sets the media source role to input for incoming A2DP. It applies to this
user's WirePlumber 0.5 session. A file on disk cannot prove the live route.
Another session, an external loopback or a legacy playback stream can still
send audio to speakers. Legacy routing mutes the phone stream on normal exit
and never explicitly returns it to speakers. Reconnect after applying the rule.

1. Run `sampi --bluetooth-audio`. Select the Pi on the phone and play audio.
2. Press **O** to check routing. Allow a few seconds. Use one sender at a time.
3. Press **R**, choose a pad number and press **R** again to finish. Press **P** to preview after disconnecting.
4. Reconnect and verify capture, then quit while streaming and check silence again.
   Repeat after reboot. Use `sampi --no-virtual-input` for a mic session.

**Recovery**. Run `pactl info`, `wpctl status` and `sampi-a2dp status` as the
sampler user. Check the user session before changing any headless settings.
The rule lives in `~/.config/wireplumber/wireplumber.conf.d/90-sampi-a2dp.conf`
(or under `$XDG_CONFIG_HOME`). Setup backs up older managed rules beside it
and refuses custom files. To roll back, disconnect senders, close Sampi, move
the managed file outside the directory, restore any previous backup to the
original filename and run `systemctl --user restart wireplumber.service`.
This may restore automatic playback. If cleanup failed, inspect
`pactl list short modules` and only unload confirmed stale Sampi loopbacks
before their null sink. Never remove unrelated modules.

### Switch recording sources during a session

Press **O** on the terminal grid. On **Source**, press **Right** to edit,
use **+ / −** to preview a source and **Right** to apply it or **Left** to
cancel. **Enter** retries the current source. Use **↑/↓** to select a row.
Finish recording and release the pedal before switching.

| Source | What you record |
|---|---|
| Mic | Physical microphone |
| Apps | Applications sent to Sampi-Input |
| Bluetooth | Incoming Bluetooth audio and apps sent to Sampi-Input |
| Mic + Apps | Equal parts mic and Sampi-Input |
| Mic + Apps + BT | The same mix with automatic Bluetooth routing |

The BT label shows the chosen route. Open **O** for receiver status.

Use headphones to avoid microphone feedback. Monitoring starts muted unless you change **Audio → Input → Monitoring at startup**.

- Click **Monitor** on the main pad grid in mouse-enabled terminals, or press
  **'** (apostrophe) on the grid or input screen to toggle live monitoring,
  including while idle. First use is 25%, then it recalls the last level.
- **O → T** toggles recording-only monitoring. It stays silent while armed.
- In **O**, press **Right** on **Monitor mode** and use **+ / −** to choose Off, Record only
  or Live. Adjust **Monitor level** separately. **M** mutes either mode.
  Input Gain affects the recording. Monitor level affects only what you hear.

**R** arms a take. Press a pad and then **R** to finish. **P** previews and **S** stops playback. **Esc** goes back. Opened sources stay available until exit.
The main view shows a cached waveform and trim markers when space permits.

### Recover an interrupted recording

If a microphone disappears or the virtual capture reader stops during a
take, an occupied pad keeps its original sound. A pad that was empty keeps
the captured fragment. A take still waiting for its threshold is cancelled.

1. Open **O → V** to review the latest partial take from an occupied pad.
2. Press **P** to preview or stop. **Esc** returns without deciding.
3. Press **K** twice to replace the original. **U** on the grid undoes it.
   **D** twice discards the partial take and its unchanged recovery WAV.
4. For virtual input, go back to **O → Source** and press **Enter** to retry.
   For a microphone, reconnect it. **K** on the grid saves your project.

Sampi writes a WAV under **Recovered** in your sample library in the
background, including in headless mode. If the project has changed or you
restarted Sampi, load that WAV through **E → L**. A **Partial in RAM**
warning means the recovery file could not be saved. Review the take
before quitting or changing projects. Headless project sessions retry a stopped
virtual reader after two seconds, with longer waits up to 30 seconds.

### Record audio from another Pi application

Run these commands as the same user who runs the desktop apps, including over SSH.

```bash
pactl info
sampi --virtual-input
```

1. Start playback in the other app. In Sampi press **O** then **A** to list playing streams. **R** refreshes this list.
2. Select a stream with the arrows and press **Enter**. Each **[IN]** stream goes to Sampi instead of its speakers. Multiple streams mix into one mono recording.
3. Press **Esc** twice, press **R**, choose a slot to record and **R** again to stop. Use **P** to play and **K** to save.
4. Use **O**, **A** and **Enter** again to return an app to its output. On normal exit Sampi restores routes it moved and removes the temporary input.

You can also send a WAV file directly from a second terminal while Sampi is running.

```bash
paplay --device=sampi_input ~/music.wav
```

To make this the default, open `sampi-config`, choose **Audio → Input → Input mode → Application** and save with **S**. Use `sampi --no-virtual-input` for a microphone session.

The installer includes the client tools in `pulseaudio-utils`. If `pactl info` fails, check that PipeWire with PulseAudio support or PulseAudio is running in your user session. A bare Pi OS Lite installation may lack that server. Apps using exclusive ALSA devices bypass the picker. If playback is busy, check `sampi --list` and use `--output` with a shared output device.

### Check intermittent triggers with reverb

For pitched loops on a Zero 2 W, close other audio workloads for a baseline and run

```bash
sampi-benchmark --loop-test --voices 4 --block 512
```

This compares idle, normal loops, pitch down five semitones, a 5 ms loop
crossfade, then the same loops with 50% reverb. Each row times 1,200 stereo
blocks after 50 warm-up blocks. **Late** counts timed renders over budget.
**Bad** counts unexpected silence on either channel or an incorrect loop
position, including during warm-up. The test runs offline, uses synthetic
samples and leaves audio settings alone. Try `--block 1024` to compare.
Use the live report below to check the actual audio streams.

Run `sampi-benchmark --reverb-test` for five offline comparisons at 48 kHz.
Each case sends 600 mapped MIDI and simulated button triggers across four pads.
The cases cover 0%, 1% and 50% wet at 512 frames and 50% at 1024 and 2048.
**Missed** counts unexpected playhead positions or silent output blocks.
**Late** counts render calls over the frame budget. This test leaves the audio
devices, project and latency settings alone. It cannot detect physical input loss
or actual PortAudio underruns.

For live measurements run `sampi --audio-report --block 512`. Try the same
pattern with reverb off, at 1% and at 50%. Press **W** then **V** after each
case to export a report. **Z** resets stream statistics. Percentiles use the
latest 1024 callbacks per stream. Average and worst cover the full interval.
Session totals for mapped triggers, project lock wait and FX time persist until exit.
Rejected means an empty slot or a slot currently recording. Accepted includes
loop toggles, muted pads and retriggers that replace an earlier voice before the
next block. It does not prove a sound reached the speakers. Compare with output
underflows and callback errors. Check `vcgencmd get_throttled` and
`vcgencmd measure_temp` during playback on a Pi.

### Diagnose audio without displays

Run `sampi --safemode` from the Pi console or SSH. Like `sampi`, this
replaces a running session. Play the same pads with MIDI or a connected
keyboard or numpad. Press **Ctrl+C** for callback timing, input overflows,
output underflows and pad counts. No terminal grid or hardware menu opens.

- The diagnostic uses your usual project, sound devices, monitoring, FX and
  MIDI/HID assignments. Run `sampi --safemode --play-only` to compare the
  same saved project without capture. Use `sampi --safemode --demo` for
  generated pads without a microphone.
- Compare the slowest callback with the block time printed at startup.
  A 25 ms callback using just 2 ms of thread CPU spent much of that time
  waiting or off the CPU. The lock wait and FX peaks are independent
  session maxima. Stream losses and recoveries are counted separately.
- Displays, GPIO accessories, hardware mixer setup, menu buttons, project
  switching and background saves are off. **Recordings and edits are
  temporary.** The next normal launch uses your saved setup.
- Compare with **W** in a normal session at the same sample rate and block
  size. To fix the block size for one test, append `--block 512` to both
  commands. If the diagnostic runs cleanly, test a normal session with
  `sampi --no-pirate-audio` to isolate the LCD.
- `--safemode` is a one-run diagnostic. `--safe-mode` opens the existing
  recovery session with a temporary project and automatic audio.

### Run a reliability session

Launch `sampi --audio-report` for the TUI or add `--audio-report` to your
usual headless command. Play pads and Key Mode while recording and looping.
Sampi writes a report to `~/Sampi/warnings-*.txt` on the first control-loop
poll after 30 minutes, or on an earlier normal exit. Playback continues
after the timed snapshot. Resetting the warning monitor before the snapshot
also restarts the measurement period. **W** then **V** still exports manually.

The report includes the board model, callback times, load, reported latency,
device names and the last 32 recovery events. **Over budget** counts callbacks
that took longer than their own frame duration. A slow callback indicates
timing pressure. Use the PortAudio warning counts to check for actual
reported overruns or underruns. Virtual app capture has no PortAudio input
callback. Reports contain no samples or MIDI data.

### Recording feedback

During capture the grid, desktop, Record page and small screens show the target
pad and progress. A timed recording uses its own length. **WAIT** means the input has
not reached the trigger threshold. **IN CLIP** stays on through a clipped
take and for three seconds after it finishes. Reduce input gain before the
next take. **MIX CLIP** identifies clipped resampling, including just after
a take ends. **OUT CLIP** flags full-scale output separately. On a two-line
display the Recording page keeps the clip warning beside the pad number.

### Automatic dropout reports and buffer calibration

Open **sampi-config → Performance → Audio reliability**. Both settings start
off. Save and restart the sampler to apply them.

- **Capture dropouts** writes a text snapshot to `~/Sampi/dropout-*.txt` on
  input overflow, output underflow, stream loss or callback failure. One
  second of digital silence with active voices also triggers a snapshot when
  master volume is above zero. The report labels this separately because
  silence can be intentional. Sampi writes at most once per minute and
  keeps eight automatic files. Reports include device names, timing,
  levels of activity and recent events. They contain no recorded audio.
  **W** shows the last filename or write error. **W → V** saves a separate
  manual report. Session reports still include output dropout capture.
- **Auto buffer calibration** watches actual callback deadlines. After two
  consecutive 10-second windows with repeated gaps or late callbacks, it
  learns one larger size for the next launch, up to 2048 frames. It also
  learns from six or more output gaps spread across at least three
  10-second windows within three minutes. If the selected mic is offline at startup, Sampi can
  still measure the output. It keeps a separate result for the missing mic
  and stops learning for that setup when the mic connects. It never
  switches mid-take. A bigger buffer can add latency. **W** shows a pending
  change. Device, rate, channel, voice-limit and starting buffer combinations
  have separate results. Disabling calibration uses your normal profile again.
  An explicit `--block` bypasses learning. The cached recommendations are in
  `~/.config/sampi/buffer-calibration.json`.

For an initial comparison with physical input and output, close the sampler
and run `sampi --optimize`. This silent stress test checks warnings, load
and the 99th percentile of callback time against each callback's deadline.
It saves the fastest stable result for the **Custom** profile.

### Monitor audio warnings

For recurring USB audio gaps, compare the same session with and without
`--audio-latency high`. This asks PortAudio for more buffering on both
physical streams for one launch. It can add noticeable delay. Check the
reported latency to see what the driver supplied. The default remains low.

**Max gap** measures time between callback starts. **>1.5 blocks** counts
intervals longer than 1.5 times the previous block duration. These intervals
can include driver buffering or scheduling delays and do not count lost
samples. **CPU** on each **worst** row shows the callback thread's CPU time during the
longest callback. A much shorter CPU time than elapsed time suggests that
the thread spent much of that callback waiting or descheduled.


Press **W** on the grid to open the live audio monitor. Press **W** again
to return. Audio and MIDI keep running. The grid also shows separate In
and Out counts during playback and synchronized loops.

1. Press **Z** in the monitor to clear counters and history after startup.
2. Play or record for 20–30 seconds. Check whether input or output rises.
3. Press **V** to save a report in `~/Sampi/warnings-*.txt`. The report
   includes device names, trigger sources, pad numbers and timing. Review
   names before sharing. The report contains no recorded audio.

The monitor identifies pads waiting for Sync, muted or excluded by solo,
or set to zero level. It counts dropped and zero-filled frames separately
for the microphone/app mix and the monitor feed. A quiet PCM block still
counts as input. **Waiting for virtual PCM** means data has stopped arriving.

If the meter moves but the speaker stays quiet, check the selected output,
master volume and **Hardware mixer**. The mixer lookup runs in the background
and only reads supported ALSA playback controls. A report keeps recent
output snapshots and a short window around the latest incident. The meter
measures the outgoing samples. Only a listening test checks the speakers.

The monitor shows flagged audio callbacks since reset and roughly the last
ten seconds, the stream load and sampled peak, reported latency and recent
events. Load is the fraction of the audio processing time budget used by each
stream, sampled twice per second. It is separate from system CPU usage.
Block duration describes one buffer. It is not end-to-end latency.

- **Input overflow** means captured audio was dropped.
- **Output underflow** means playback ran short of audio.
- A callback with several flags adds one stream warning. Each flag also has
  its own count. Output priming alone is informational.

If warnings keep climbing, finish recording, save and quit. Try
`sampi --block 512` if you currently use 256 frames, then repeat the same
test. Larger buffers can reduce dropouts at the cost of more latency.

### Terminal colors

**Hardware → External hardware → Display options → Color theme** offers Studio, classic, bright and
mono. Studio uses colored pad tiles, a highlighted live value and a
separate armed state on 256-color terminals. It falls back to basic colors
when needed. You can still identify states by their labels. The active pad
keeps its playback color and gains a highlighted background.

On the full grid, click the bracketed arrows to browse and adjust.
With **Per-pad A/B** enabled, click **A**, **A+B** or **B** above the strip to edit
one layer or both.
Mouse support depends on your terminal. Keyboard and controller shortcuts
work alongside it. When space permits, linking two sounds or adjusting
their balance shows both waveforms. Trimming uses the full width.

### Fast sampling and pad editing

Use these shortcuts on the local grid. Over SSH, open **Tab → Edit pad → Pad tools → Copy / paste** for
**Copy pad**, **Paste pad** and **Paste sound only**. SSH terminals do
not report ordinary key releases, so these edits are menu-only over SSH.
A keypad plugged into the Pi still supports held keys. **H** lists shortcuts.

| Keys | Action |
|---|---|
| Ctrl+Y | Copy the active pad, including its audio, settings and level |
| Ctrl+P | Paste the copied pad into the active slot |
| Ctrl+A | Paste the trimmed sound only, keeping destination settings and resetting ranges |
| Ctrl+N | Record the input into the next empty slot, wrapping after 16. Press again or R to finish |
| Ctrl+R | Resample the mix into the next empty slot. Press again or R to finish |
| { / } | Open the previous or next project ZIP in this folder. Save with K first |
| < / > | Fine decrease or increase on the control strip. Shift+Down/Up also works in supported terminals |

On a local terminal, hit the source pad, press **Ctrl+Y**, hit the destination
pad and press **Ctrl+P**. Paste is immediate by default. If confirmation is
enabled, press Enter to replace an occupied pad or Esc to cancel. **U** undoes
a paste. The clipboard survives project switches.
Resampling captures mono after master effects and before metronome, monitoring
and output volume. It ignores the mic and input trigger threshold. Finish
recording and leave Key Mode before starting either next-empty action.

**Back** is the last choice in navigation lists. Press Up from the first
item, then Enter (B on the standalone display) to return one level.
In a text prompt, use Up or Down to select Back and Enter to cancel.
The live MIDI editor discards unsaved edits when you select Back.

In **Interface → Control strip**, give each control a priority from 1 to 99.
Lower numbers come first, ties follow the original order and zero hides a
control. Keep at least one visible. **Menu** always comes last on both strips. The LCD follows the same order.
**Master volume** starts hidden. Give it a priority to adjust the whole project
in 1% steps from the pad, loop and Key Mode strips. **Level** changes one pad.
The two-arrow reset leaves Master volume alone.
In the TUI, press **Tab** to open the same menu as the LCD. Use **+** or
**Up** to move up, **−** or **Down** to move down, **Right** to open the
highlighted item and **Left** to go back one level. While editing, **+**
increases the value and **−** decreases it. **Right** finishes the edit.
**Right** and **Enter** both select the highlighted option, including in
confirmation lists. Select the named action to proceed or **Left** to cancel.

The playback strip edits the selected sample. **Menu → Settings → Shortcuts**
offers master volume, tempo, input source, monitor mode, Bluetooth devices
and a lock for the last pad you played. Press **Right** on **Lock pad**
to toggle it. For other values, select a row with **↑/↓**, press **Enter**,
adjust with **↑/↓** and press **Enter** again. Confirm a source change with
Enter or cancel with Esc.
**Menu → Settings → All settings** opens the full configuration categories.
**Menu → Record** starts with **Arm pad**. **Take options → Record defaults** opens
**Settings → All settings → Sampler → Recording** for normalization, trigger and trim.
Use **Settings → Audio → Input** for gain and monitoring. The recording strip shows
Input, Input gain, Monitor level, Threshold and Menu.
Use headphones before raising monitoring. Fine adjustment uses one frame
for trim, one millisecond for envelopes and one point for pad level or gain.

Under **E → Playback**, assign matching choke groups (1–16) to pads that
should cut each other off, such as open and closed hi-hats. Zero disables
choking. Muted and solo-excluded hits leave other pads playing. If you use
a silent pad as a stop button, turn on **Sampler → Playback → Muted hits
can choke other pads** in `sampi-config`. For audible loop seams, start with a 5 ms crossfade. It blends the
two edges without changing loop length and is limited to half the clip.
Both options start off and are stored in the project.

**Hardware → External hardware → RGB matrix → RGB mode → sequencer** shows one 16-step page
from the bottom left. It follows the playhead during playback and shows
the selected editor page when stopped. Green marks the active pad, blue marks other hits and the cursor
is cyan or yellow on an active hit. Recording temporarily shows the meter.
MIDI CC74 keeps its previous four-mode mapping.

**Project history** keeps the previous five saved versions per project in
`.sampi-history/<project filename>/` beside the project. This includes autosaves.
Save current edits, press **G**, then **H** and select a version to open a
separate restored copy. The current file stays intact. Allow disk space
for up to five extra project files. Keep separate backups for storage failure.

### 8BitDo SN30 Pro gamepad

1. Run `sampi-config` on the Pi. If Bluetooth power is off, set
   **Connectivity → Bluetooth power → Enable Bluetooth** to **On** and save.
   Then choose **Connectivity → Pair device → Gamepad / 8BitDo**.
2. With the SN30 Pro off, hold **B + Start** to turn it on. Hold the small
   **Pair** button for **3 seconds**. See the [8BitDo manual](https://support.8bitdo.com/Manual/sn30-pro/).
3. Choose **Scan for gamepads** and select **8BitDo SN30 Pro**. Confirm
   pairing and trust, then press **B** when prompted. If already paired,
   use **Show known devices**. Press **S** to save and exit.
4. Start `sampi`, or try `sampi --demo --headless --gamepad --no-midi` with
   the built-in sounds. Press **B** to play slot 1. **Ctrl+C** ends the demo.

| SN30 Pro | Default action |
|---|---|
| B, A, Y, X | Play the four slots in the current group, in that order |
| L1 / L3 (left stick click) | Next / previous group of four. The final group stops at the last pad |
| D-pad or left stick | Left/right browse the strip. Up/down adjust |
| Start | Open menu. In menus B confirms, A or Start goes back |
| Select | Stop sounds |
| R1 | Arm recording. Hold a face button to record into that slot and release to finish. Double-tap R1 to latch |
| L2 | Tap to toggle Key Mode. Hold and tap up/down for octaves or left/right for semitones |
| R2 | Sequencer play/stop. Press with R1 to record the sequence |
| R3 (right stick click) | Toggle Loop |

The gamepad starts on slots 1–4. Changing groups keeps the selected sample
until you play another pad. Each gamepad has its own group. All use the same
saved button assignments. In the terminal, press **H** and find **Gamepad**
to see those assignments.

**Test or remap** in **MIDI & Controllers → Gamepad**. **T** identifies a
press, **L** learns a control and offers actions, and **B** in the separate
`sampi-config` command opens pairing. Choose **Group pad** to follow L1 or
**Play slot** for a fixed slot. To reduce accidental scrolling, raise the
threshold or disable **Left stick navigates**. Save and relaunch Sampi.

**Troubleshooting over SSH**

- `sampi-gamepad --list` shows recognized devices and the detected layout.
  `sampi-gamepad` watches presses and releases until Ctrl+C. The monitor
  opens no audio devices. Stop a running sampler first for a silent test.
- If the letters are reversed, set **Button layout** to match the power-on
  combination, **SN30 Pro B + Start** or **SN30 Pro X + Start**. Try **T**
  again. Use the same mode each time you connect.
- If input is missing, check **Bluetooth power**, the paired device's
  connection and the Pi user's input permissions. Use **Hardware → Check
  hardware support** to repair drivers. The installer also supports
  `bash setup-pi.sh --gamepad`. Gamepads use local Linux input independently
  of BLE MIDI.
- **Gamepad input → Auto** follows **Auto-connect local HIDs**. **On**
  works even with keyboard discovery disabled. `--gamepad` and
  `--no-gamepad` override this for one session. USB gamepads also work.
  With **Reconnect trusted controllers** enabled, Sampi periodically
  retries trusted Bluetooth gamepads. Wake a sleeping SN30 Pro with Start.

### Function keys and calculator mode

Switching to 3×3, 4×3 or 3×4 puts the first MIDI note (slot index 0) at bottom left. Notes run left to right, then upward. In **sampi-config → Interface → Pad layout → First pad corner**, choose Bottom left (default) or Top left. This applies to each page in the TUI, desktop and RGB pad views. Pad numbers and MIDI assignments stay the same.

On the default 3×3 grid, **0** switches between **Pg1** (1–9 play slots 1–9)
and **Pg2** (1–7 play slots 10–16, 8 and 9 are inactive).
Changing pages moves the highlight silently.
**F1–F12** select and immediately play slots 1–12, including in calculator mode. Terminals supporting **F13–F16** can play the remaining slots. An empty slot is ready for **R**.
On the terminal number row, **1–9** restart One Shots and start/release
Gates on successive taps. **Hit any looping pad to stop it. Hit it again
to restart it.** This includes temporary loops started with **L**, even
on a Gate or One Shot. Lifting a key leaves the loop running. Function
keys, mapped pads and MIDI pad notes use the same toggle.
**Ready** on the Loop strip means a temporary loop is paused. Use
**Loop → Down** or **S** to clear it. **P** auditions an active temporary
loop and rejoins its clock. Key Mode’s **Key loop** follows held notes.

**←/→** browses the control strip. **↑/↓** adjusts the displayed value.
Press **Home** to reset just that value in the terminal, including over SSH.
The default order is Level, Pitch, Start, End, Playback, Pan, **Attack**, **Release**, **Mute** and Menu.
Changing **Level** replays the trimmed sample at the new volume. In Key
Mode, held notes retrigger at their own pitches. The preview leaves the
sequencer and loop clock alone. Master volume changes stay silent.
On **Mute**, press **↑** to silence the pad and **↓** to bring it back.
This works for loops and Key Mode too. A custom strip keeps its saved order.
**Attack** fades the selected pad in. **Release** fades it out at the end of
the sample or when you let go of a gate. Both range from 0 to 5000 ms.
New pads start at **5 ms** for both fades to soften clicks. Saved pads
keep their settings, including 0. Raw capture starts with both fades at 0.
The project saves the fades per pad and leaves the original audio intact.

In **Key Mode**, select **Attack** or **Release** and play notes as you
adjust. The envelope stays visible when you play on the strip. You can
also use mapped note keys while editing either fade in **Pad** on the
standalone display. In the terminal, open **E → Envelope** and use
**+ / −** to adjust while playing, or **Enter** to type an exact time.
In the slot mixer the note keys preview while a fade row is selected.
**P** previews the first key. Use **Gate** or **Key loop** to hear Release
as you lift a key. On SSH, tap the same key again to release. One-shots
fade at the end of the sample.

- Tap **↑/↓** or **Navigate Up/Down** to move by 1 ms from 0 to 10,
  by 2 ms from 10 to 50, then by 10 ms. Hold to move faster. Each
  repeat can change the fade by up to 250 ms. Lift and tap to dial in
  the last few steps. Use **< / >** for 1 ms anywhere.
- On a saved pad, select **Attack** or **Release** and press **Home**
  or **Navigate Up + Down** to restore that fade to its default.
  Press **K** on the grid to save the project.
- **CC80**, **CC81** and the strip knob use a new curve. Values 0–10
  correspond directly to milliseconds. Further up, the steps get
  larger, reaching 5000 ms at 127. Check old controller automation
  if you rely on the previous linear response.

Open **E** for detailed pad settings. If you have a custom strip, enable
Attack and Release under **sampi-config → Interface → Control strip**
by giving each a nonzero priority.

To loop the current pad, browse to **Loop** with **Navigate Left/Right**.
**Up** starts the loop and **Down** stops it. The strip stays on Loop
so you can press Up again. **On Free** plays continuously. **On Sync**
follows the beat. **On Rest** shows the gap before the next repeat.
**L** toggles the same live loop in the terminal. To make every pad hit
toggle looping, set **Playback** to **loop** and save the project.

On the default strip, **Loop** appears for a looping pad or one with
**Playback** set to **loop**. To keep it available on every pad, give
**Loop** a nonzero priority in **Interface → Control strip**.
In Key Mode this becomes **Key loop**. Up repeats the notes you hold
and Down stops the repeats. If the strip has a separate Key loop position,
use that one in Key Mode. Your saved strip order stays intact.

Trim steps scale with clip length. Input gain and automatic normalization affect new recordings across slots. **:** then **Tab** opens the mixer.
**?** finds actions like Duplicate and Performance view. **H** opens help.

Open **sampi-config → Interface** or the same settings inside Sampi.
Choose **Grid shortcuts** for digits or **Letter shortcuts** for A–Z.
Pick an action to swap it with its previous letter. **Off** frees the key.
Press **D** to restore one key. The grid updates immediately inside Sampi.
In the shell editor, **R** reverts unsaved changes and **S** saves.
Letter bindings apply to the grid. Text input, editor shortcuts and numpad
assignments remain independent. **?** finds actions by name and shows
the current bindings. **Esc** on the grid always stops all audio.

Use **Interface → Shortcuts** to arrange the shared menu. Zero hides
an entry. Smaller numbers come first and ties keep the listed order. Keep
at least one entry. Open it via **Tab → Settings → Shortcuts**, the standalone
main menu or a custom shortcut.

Try the numpad with built-in sounds before recording.

```bash
sampi --demo --calculator
```

Turn on Num Lock. Press **H → Left** to see the calculator assignments.
**J** toggles the terminal shortcut layout. The table shows the default
physical keypad bindings. In the TUI, typing **+** or **−** navigates the
strip and menus, including over SSH. Custom keypad assignments stay in
place. To run once without local HID controllers or
calculator shortcuts, use `sampi --no-calculator`.

| Default key | Action |
|---|---|
| 1–9 | Play the corresponding pad on this page. In 3×3, 8 and 9 are inactive on page two. |
| 0 | Change pages without playing or stopping audio |
| Enter | Arm, then hold a pad to record. Double-tap Enter to latch. In an SSH terminal, press Enter again to finish. |
| Decimal | Toggle looping for the selected slot |
| Divide (/) | Toggle Key Mode |
| Multiply (*) | Toggle loop sync while loops are stopped |
| Minus (-) on the keypad | Reverse the selected sample |
| Plus (+) on the keypad | Tap tempo. Hold with Up/Down to browse steps, Left/Right for fine tempo, Undo for sequencer undo, or Sequencer undo to clear the pattern |
| Esc (terminal) | Stop all sounds and finish any recording |
| K (terminal) | Save the project |

With the default 3×3 layout, the terminal and RGB matrix use three columns.
The page follows the selected slot. **F12** followed by **1** plays slot 10.
The grid shows key and pad numbers together when they differ.
Saved key overrides take priority. To play pad 9 on either page, map **9**
to **Play slot 9** instead of the default **Page pad 9**.

```text
Page 1        Page 2
7  8  9       16  -  -
4  5  6       13 14 15
1  2  3       10 11 12
```

Press **0** to keep the same physical position on the other page where
possible. From 8 or 9 it selects slot 16. Use **H** to see your active map.
On an empty slot a trigger simply selects it for recording.
Recording replaces the selected take. Test your layout in demo mode first.

The **4×3** layout has four columns and three rows. **0** keeps the
highlight in the same column and moves it to the bottom row by default.
For example, pressing **0** on pad 10 highlights pad 14 without playing it.

```text
Page 1          Page 2
 9 10 11 12      -  -  -  -
 5  6  7  8      -  -  -  -
 1  2  3  4     13 14 15 16
```

Choose **3×4 (3 across)** for four rows of three. Pad 1 starts at the
bottom left. Press **0** to switch pages without playing a sound. The
highlight stays in its column, moving to the nearest occupied row if needed.
For example, pad 10 goes to pad 16 and pad 11 goes to pad 14.

```text
Page 1        Page 2
10 11 12       -  -  -
 7  8  9       -  -  -
 4  5  6      16  -  -
 1  2  3      13 14 15
```

#### Piano keyboard layout

Choose **Settings → All settings → Interface → Pad layout → Piano** in Sampi or
**Interface → Pad layout → Piano** in `sampi-config`. On the same page set
**Sample slots** to **Auto** for 19 keys or choose **19, 25, 32 or 37**.
The Pirate LCD shows longer keyboards in two sections, low notes below high
notes. Play in order across the lower section, then start again at the left
of the upper one. A wide terminal can show one continuous keyboard.

![Pirate LCD showing 25 pads with two layers, 32 pads and 37 notes](docs/pirate-piano-expanded.png)

Set **Pad 1 note** on the same page. **Auto** follows the Key Mode root
(C4 by default). Choose **A3** to start three semitones lower. Now pad 1
plays A3, pad 4 plays C4 at the original pitch and pad 19 plays D♯5 with
default tuning. The two rows move to match. Numbered pads, learned keys,
recording destinations and incoming MIDI notes keep their assignments.

The Piano grid stays at the chosen starting note when you transpose a pad
or change Korg's white or black key offsets. **Show transposed keys** on
the same page brings back the pitch-following display. This is a visual
preference. Changing the keyboard octave still moves to the next range.

The picker leaves room to go up one octave. On a 37-key board, G5 is the
highest suggested start. If you expand an older layout, Sampi keeps your
saved starting note. If **Lower Pad 1 note** appears, choose a lower start
to bring the top keys into range.

With the default C4 start the grid looks like this.

```text
   02  04      07  09  11      14  16      19
 01  03  05  06  08  10  12  13  15  17  18
```

- **Pad mode** shows sample numbers. Play pads 1–19 in order with
  `Z S X D C V G B H N J M , L . ; / ' \`. Press **Shift+H** in the terminal
  to see the key map. Press **R** to arm recording, then press the key
  for the destination pad.
- [Map a keyboard](#set-up-one-keyboard) or use MIDI for slots 20 and up.
  The terminal typing shortcuts stay on the original 19 keys.
- **Key Mode** plays one sample across the keyboard. Play a recorded pad and
  press **Shift+C** in the terminal, **K** on the desktop, or your mapped
  **Key Mode** button. With the default root, **Z** plays C4, **comma**
  plays C5 and **backslash** plays F♯5. Press **0** to change octave.
  Toggle Key Mode again to return to pads.
- **Terminal** uses Shift for the letter shortcuts that overlap the pads.
  Use **Shift+H** for Help, **Shift+G** for Projects, **Shift+V** for Settings,
  **Shift+L** for Loop and **Ctrl+E** for Sequencer. Press **Shift+quote**
  (`"`) to toggle monitoring. Change input gain
  under **O → Input gain**. Text entry and editor keys work as usual.
- **Desktop** uses **Ctrl+L** (or **Cmd+L**) for Loop.
- On a **headless Pi**, enable **MIDI & Controllers → USB HID → Input options → Setup →
  Auto-connect local HIDs**. A learned key assignment takes priority over
  its Piano note. Physical keyboards report releases for gates. In an SSH
  terminal, tap the same key again to release a gate.

Piano places pad 1 at the left of the lower row for a natural note or
the upper row for a sharp. Your first pad corner still applies
when you switch back to a rectangular grid. For 19 keys the 8×8 RGB matrix
keeps its first 12 blocks and uses two LEDs per sample for slots 13–19.
For 25 or 32 keys it uses two LEDs per pad, and for 37 it uses one.

**Project compatibility.** Increasing the size opens empty slots immediately.
To use fewer, reopen the project after saving. A project with more saved
pads keeps them all, even if your next keyboard is smaller. Simply trying a
larger layout preserves the old project size on save. Using the extra pads
for audio, settings, sequence events or mute groups expands the file.
Use **Save As** first if you need a copy for an older build.

#### Set up one keyboard

Open **Settings → Controllers → USB HID** in Sampi, or **MIDI & Controllers
→ USB HID** in `sampi-config`.

| What you want to do | Choose |
|---|---|
| Find out what a button does without playing it | **Check a key** |
| Map a row of pads and navigation buttons | **Map keyboard → Quick setup** |
| Give an action a second shortcut | **Map keyboard → Map one key** |
| Move an action to a different key | **Map keyboard → Map by action** |
| Inspect or change a saved device | **Saved keyboards → device name → Assigned keys** |
| Change the default controls for keyboards without their own assignments | **Shared keymap** |

**A keyboard with its own map only runs the actions assigned to it.** If
you map just one key, Sampi ignores every other key on that device, including
the usual number row, F-keys, arrows and automatic Piano notes. For standalone
use, include **Four arrows** and **Open menu** if this is your only controller.
Other keyboards without a custom map keep the shared controls. SSH still
uses the terminal shortcuts.

1. Connect the USB keyboard or numpad to the Pi, or pair a Bluetooth
   keyboard first. Leave **USB HID → Input options → Setup → Auto-connect local HIDs** on.
2. Choose **Map keyboard → Quick setup**.
3. Choose **Pad layout → Piano** to reveal **Starting note**. Choose
   **Sample slots** and the first note. For example, 37 keys starting at A3
   reach A6. The range preview follows your choices. Layout, size and
   starting note are shared with **Interface → Pad layout**. Only this
   keyboard gets the new bindings. The MIDI root stays the same.
4. Leave **Slots** checked for a full run. Add **Four arrows** and
   **Open menu** for a standalone board. **More actions** lets you add
   individual controls, such as **Play & record → Loop**.
   Use **Space** in the terminal or **Right** on the controller to toggle.
5. Choose **Start**. At **Press a key**, tap one physical key per prompt.
   The first press selects the keyboard. Check its name and ID on screen.
   Slots come first, then controls in the order you checked them.
   **Quick setup** moves each action you relearn off its old keys on
   this keyboard. Skipped actions keep their keys unless you reuse one
   for another action. Use **Map one key** to keep two shortcuts.
6. **Review changes** shows each new assignment and what it replaces.
   **Undo last edit** steps back. Choose **Apply** once to activate the map in Sampi.
   In `sampi-config`, press **S** to save for the next launch. If Sampi has
   isolated your keyboard, use the running sampler's Settings.

**Mapping Escape** works during capture. Press the physical **Esc** key on
the keyboard connected to the Pi to assign the current step. Press it again
during that pass to pause. To pause without assigning a key, use **Esc**
over SSH, press **B** on the Pirate panel or wait 15 seconds. On a rotated
panel, use the button shown on screen. Choose **Undo last key**, **Skip this
action**, **Review now** or **Cancel setup**. **Back** from **Paused**
continues where you left off.

On review, **Menu keys** shows how many of the four directions and
**Open menu** are mapped. Select it to add only the missing actions.
This pass skips keys already in use and asks you to try another key.
Choose **Map more keys** for other actions. Your existing navigation
keys stay active until Apply. If the keyboard driving the menu would
lose navigation, choose **Add menu keys**. **Apply anyway** keeps the
smaller map and lets a different controller take over immediately.

![Quick setup starting at A3, physical Escape learned on slot 1 and the pause options](docs/keyboard-range.png)

**Check a key** listens for a physical button on the Pi. The screen identifies
the keyboard and shows the assignment source. **KP 1** is keypad 1, **Row 1**
is above the letters, **KP Enter** is on the keypad and **Return** is the
main Enter key. Choose **Check another key** or **Edit this key**. Editing
here creates or changes a map for that keyboard. **Manual** identifies
keys previously assigned to that specific numpad under input options.
**Shared** and **Piano auto** only apply to keyboards without their own
assignments. Changing a shared shortcut never fills a gap in a device map.

**Map one key** asks for the key first. Other keys with the same action stay
assigned. **Map by action** asks for the action first. For example, choose
**Navigation → Navigate Left**, then press **P**. If **Z** used to go left
and **P** used to toggle Loop, review shows both changes. **Undo last edit**
restores both keys in one step. The other keyboards keep their assignments.

Each keyboard can use the same key for a different action. Sampi identifies
Bluetooth keyboards by address and USB keyboards by serial number when
available. A **Port** label means you should reconnect the same model to
that USB port. Keep devices without serial numbers on separate ports.
If the keyboard disconnects during capture, reconnect it to continue the
same pass. After a timeout, choose **Continue** to resume.

To edit a saved keyboard, choose **Saved keyboards → device name → Assigned keys**.
Open a key to change its action. **Remove mapping** removes one assignment.
**Disabled** explicitly silences a key,
including one assigned to the same device under **Devices and pairing**.
Choose **Clear mappings → Apply** to remove the wizard map. If that device
has manual assignments too, those remain active. Remove its last assignment
to restore the shared map. Other keyboards and MIDI assignments stay intact.

#### Learn all sample slots

1. Connect your keyboard or numpad to the Pi. Open **Settings** in Sampi
   or run `sampi-config`. Choose **Interface → Pad layout → Sample slots**.
   **Auto** follows the current project and layout. Choose a specific size
   to learn just that many keys.
2. Open **MIDI & Controllers → USB HID → Shared keymap → Learn all sample slots**.
3. Press the key for slot **01**, then **02**, and continue in order.
   Each accepted key advances one slot. If a key is already in this draft,
   Sampi shows its slot number and waits for another key.
4. A physical **Esc** maps the current slot. Press it again to pause, or
   pause directly with **Esc** over SSH or panel **B**. After 15 seconds
   without a key the same options appear automatically. Continue, skip a
   slot, undo the last step or choose **Review now** for a smaller keypad.
5. On **Review keys**, select any row to redo it. **Apply** replaces only
   the keys shown. **Cancel setup** or Back from the review discards the
   draft. In-app Settings saves once when you apply. In `sampi-config`
   press **S** to save for the next launch.

Each learned key uses **Play slot** and follows the same sample across pages.
The shared map keeps other shortcuts and device-specific overrides. Check
the previous actions in the review before replacing navigation or Record.
Use **Save keymap** to keep a named copy. The terminal shortcut map and
MIDI note assignments are separate.

#### Map your own keypad

1. Run `sampi-config` or open **Settings** in the running sampler.
   Go to **MIDI & Controllers → USB HID → Shared keymap → Learn by action**.
2. Choose **Navigate Left** or open an action group and pick a function.
   Press **Enter** or **Right**. Brackets show current keys, such as `[Left]`.
3. Press the desired numpad key within 15 seconds. For example, press **4**.
   If it already plays **Page pad 4**, choose **Replace** to reassign it.
   The new key replaces all previous shared bindings for the chosen action.
   Learning an existing key again keeps that key and drops its duplicates.
   **Cancel** leaves every binding unchanged.
4. In the running sampler, Settings saves and activates each binding
   immediately. In a separate `sampi-config` session, press **S** to save
   for the next launch. You can learn Left Ctrl and Left Shift separately
   if your keyboard sends those keys to the Pi.

On a one-page layout, **Page pad** and **Play slot** for the same sample
count as one action. They stay independent on multi-page layouts. **Unmap a
key** clears one shared assignment. To assign several keys to one action,
open **Shared keymap → Performance keys**, then a physical key group such as
**Modifiers & locks**. Pick a key, a group and an action. **Back** leaves the
assignment unchanged while browsing. In Piano, **Auto slot** identifies a
shortcut supplied by the layout. **Use Piano shortcut** restores it when available.

**Remove leftover bindings** in **MIDI & Controllers → USB HID → Shared keymap → Remove duplicates**. Each row shows the key to keep. Open it to see every binding
or make an exception with **Keep all**. When one custom key shares an action
with factory keys, the custom key is suggested. For several custom keys or
only factory keys the initial suggestion keeps them all.

Choose **One per action** to propose one key for every duplicate, preferring
custom keys in list order. Review the rows, scroll to **Unassign**, then
confirm. Back before confirmation leaves the map alone. The running sampler
auto-saves. In `sampi-config`, press **S** to save. **Page pad** and **Play
slot** are kept separate on multi-page layouts. Device overrides, the menu
hold gesture, built-in Piano shortcuts, terminal shortcuts and MIDI remain
independent. Use **Save keymap** first to keep a copy.

To duplicate a sample, learn **Copy pad** and **Paste pad** on two spare
keys. On the grid, use the same keyboard or keypad for both parts of each gesture.

1. Hold **Copy pad**, tap the source pad, then release Copy.
2. Hold **Paste pad**, tap one or more destination pads, then release Paste.

Tapping either key alone changes nothing. The pad taps stay silent, including
in Key Mode. **Undo** restores the previous pad. Locked pads stay protected.
Enable **Sampler → Playback → Confirm paste & duplicate** to ask before
replacing a sound.

You can also learn **Sample library**. Tap it to browse. On the grid, hold
it and tap **Navigate Up** for the next WAV or **Navigate Down** for the
previous WAV. Hold the direction to keep stepping and release either
key to stop. This immediately **replaces the selected pad** and previews it.
**Undo** brings its previous sound back.

Play the destination pad first, then tap **Sample library**. Its current
WAV is marked with the pad number, such as **[04]**. Playing a note or
tapping **Sample library** again stops the preview and closes the browser.
Press **Paste pad** once while browsing to put the
highlighted WAV there immediately and return to the pad grid.
This leaves the clipboard intact. To take a sound back to the grid instead,
press **Copy pad** once or open the WAV and choose **Copy sound**. Back on the grid, hold
**Paste pad** and tap the destination. In the terminal WAV browser, **C** or
**Ctrl+Y** copies the preview. Paste via **Tab → Edit pad → Pad tools → Copy / paste → Paste pad**.

The learned key joins any other keys for that action. **Disabled** unmaps a
key. The shared map leaves MIDI assignments and device overrides intact.
If Sampi has isolated your numpad, use its built-in Settings to learn from
it. For USB or Bluetooth keys on the Pi, leave **Setup → Auto-connect local
HIDs** on. **Numpad mode** enables the calculator layout for terminal input.

**Performance keys** still lets you select a key and choose its action.
Press **L** or choose **Enter → Learn a key press** to find the key by
pressing it. **D** on a key row restores the default. Use **Devices and
pairing** for a device-specific override.

**Page pad** follows the current page. For 4×3 or 3×4 you can map three
extra keys to **Page pad 10**, **Page pad 11** and **Page pad 12**. Those
keys stay silent on page two. **Play slot** always triggers a specific slot.
Old select-only mappings now play their original slots. Press **H** in
`sampi` to check the layout, or **Shift+H** on Piano.

**Save a keymap** under **MIDI & Controllers → USB HID → Shared keymap**. This works in
`sampi-config` and in the sampler's Settings menu.

1. Choose **Save keymap**. Type a name or leave it blank for the next
   number. On the display, choose **Save as Map 1** or **Enter name**.
2. Open **Saved keymaps**, pick a name and choose **Load**. Review the
   number of assignments that will change and confirm.
3. In standalone `sampi-config`, press **S** to make the loaded keys your
   defaults. In the running sampler, Settings saves and applies the
   performance keys immediately. Changes to device setup or the menu
   hold key still take effect after restart.

**Replace** updates a named copy with your current keys. **Delete** removes
only the saved copy. Both ask first. Saving a copy captures the keys shown
in the editor, including edits you haven't yet applied.

Each map stores the shared performance keys, including the four Navigate
actions, and the optional Shift key. Older maps load their performance
bindings and ignore the retired menu overrides. Pairing, keyboard isolation,
extra controller overrides, MIDI and sample projects stay as they are. Copy a map from
`~/.config/sampi/keymaps/` into the same folder on another Pi to share it.
`sampi-backup` includes this folder.

The **Backspace** key (often marked ⌫ or Back) defaults to Escape during
performance. It deletes a character in text entry. To use it for Back in
menus, assign it to **Navigate Left**. It will also browse the strip.

In **MIDI & Controllers → USB HID → Shared keymap → Performance keys**, press **G**. Press
four keys for **Navigate Left**, **Navigate Right**, **Navigate Up** and
**Navigate Down**, in order. Review the keys and choose **Apply**, then **S**
to save. For example, use divide and multiply to browse, plus and minus to
adjust. These four keys take over their previous performance actions.
You can also use **L** to map a single key.

- The keypad and TUI arrows use the same control strip. Left and Right
  browse settings. Up and Down adjust the value. The other pads stay
  playable. Arming a recording changes the controls to the Record strip.
- Press **Navigate Up + Navigate Down** together on one keypad to reset
  the current strip value and stop repeating. Either order works. For
  example, Pitch goes to 0 st, Level goes to 100%, and Start moves to the
  beginning without changing End. On the Record strip, Input returns to
  the startup source, Input gain to 100%, Monitor level and Threshold to Off.
- Use **Navigate** or the MIDI strip knob to see the waveform and the
  selected control on the display. Level has a 100% mark. Pitch and Pan
  have a center mark. Attack and Release show the fade shape. The 16×2
  LCD shows a compact version above the exact value.
- Changing **Pitch** or **Fine tune** replays the cut at its new pitch.
  Moving **Start** plays through to **End**. Moving **End** previews the
  tail. The overlay clears 1.5 seconds after your last adjustment.
  Playback continues until the clip ends.
- Choose **Menu** at the end of either strip and press **Up** to open the
  main menu. **Settings → Shortcuts** includes Lock pad, volume and tempo.
- On a Pi-connected keypad, Navigate acts immediately. Hold for 360 ms
  to repeat. Left and Right speed up one item at a time. Up and Down
  accelerate exponentially on long ranges like Attack, Release and Glide.
  Trim stays relative to the clip length and Pitch moves one semitone at
  a time. Toggles and mode changes fire once per press.
- Keep holding Up or Down while playing notes. **Master** keeps adjusting
  across pad changes. A pad setting stops repeating when you select another
  pad, so you can release and press again to edit the new sound.
- MIDI navigation buttons, Pirate Audio button repeats and the CrowPi
  joystick also accelerate on the strip. Over SSH, keep the arrow down
  so the terminal sends repeating keys. A pause resets the speed.
- Hold **Switch page** (default 0) for 550 ms to open the main menu instead
  of turning the page.
- In menus, **Up/Down** move through items or adjust a value. **Right**
  opens or confirms and **Left** goes back. Use a fresh press for each
  level. The same four keys work on the main menu and in submenus.
- In an SSH terminal use **Tab** to open the menu, **+ / −** to move or
  adjust and **Right** or **Enter** to confirm. Terminal key releases
  are unavailable.

Existing **Quick Control Strip** mappings carry over to the four Navigate
actions. An old **Control strip** mode key becomes **Open menu**. Press it
once for the main menu or hold it from the grid for **Shortcuts**.

Example: map **1** to **Play slot 1**, **Enter** to **Play selected**,
**0** to **Record / finish** and **Decimal** to **Stop all**. Keep an
accessible stop key. Terminal Esc stops playback on the grid.

A physical **Escape** key on a directly connected Pi keypad is also
assignable. Inside the menu, **Navigate Left** is the keypad's Back action.

#### Where to plug in the keypad

Plug a USB keypad or keyboard into the Pi, or connect a Bluetooth device
to Linux. Start `sampi` and try **1–9** to play, **0** to change page and
**F1–F12** for slots 1–12. The arrow keys adjust the control strip.
You can also plug it in after launch. No device selection is needed.

For a standalone check, start this over SSH with no controllers connected,
then plug in the pad and press **1**. End the demo with **Ctrl+C**.

```bash
sampi --demo --headless --no-midi
```

- **On the Pi** the TUI, desktop and headless sampler look for local
  controls about once a second. Disconnecting a controller releases its
  held notes. Reconnect it to play again. A missing saved pad does not
  block other devices. Bluetooth devices must be connected to Linux.
  Sampi never pairs an unknown device automatically.
- **Over SSH** your remote keyboard uses the normal terminal shortcuts.
  A pad connected to the Pi works at the same time. SSH cannot provide
  physical key releases or distinguish the number row from a numpad.
- **To remap a button**, open **MIDI & Controllers → USB HID → Shared keymap → Performance keys** in `sampi-config`. Press **L**, press the physical key on the Pi,
  choose an action and save. **Row 1** and keypad **1** can do different
  things. Letters, media keys and supported controller buttons can be
  assigned here too. For gamepad buttons and sticks use **Gamepad** instead.

Under **MIDI & Controllers → USB HID → Input options → Setup** choose how keys are shared.

- **Auto-connect local HIDs** is on by default. Sampi takes exclusive
  control of detected dedicated numpads, including the USB 8BitDo Retro
  18, while running. Ordinary keyboards are shared. To share a dedicated
  pad, select it as **Primary keypad** and leave **Isolate whole primary**
  off. Saved device mappings and isolation settings take priority.
- **Isolate mapped keys** optionally hides assigned controls on shared
  keyboards while passing other keys through. It requires write access to
  `/dev/uinput`. If forwarding is unavailable the keyboard stays shared.
  Dedicated numpads can be isolated without `uinput`.
- **Isolate whole primary** sends every key from the selected interface
  only to Sampi. Choose a dedicated device with a stable ID for this.
  Exiting Sampi releases it.

For one session, `sampi --no-auto-hid` turns off discovery, while
`sampi --auto-hid` enables it. To use one specific keypad, pass
`sampi --numpad /dev/input/by-id/…-event-kbd` with the actual path from
`ls /dev/input/by-id/*-event-kbd`. The installer includes `python3-evdev`
when automatic input is enabled. If the grid reports **HID access denied**,
check that the Sampi user can read the device under `/dev/input/`.

#### Use multiple controllers together

1. Run `sampi-config` and open **MIDI & Controllers → USB HID → Input options → Devices and pairing**. Keep the primary keypad and
   add a USB or already paired numpad, or choose **Pair Bluetooth keypad**.
   Each needs a distinct stable ID. Two identical USB devices that expose
   the same ID cannot be assigned separately.
2. Select an additional pad to name, enable, isolate or remap it. It follows
   **USB HID → Shared keymap → Performance keys** until you give it its own assignments.
   Then only its assigned keys work. **Map keyboard** takes priority when
   both editors assign the same key. Use isolation for dedicated pads on
   the local console to prevent duplicate keystrokes.
3. Enable **Independent selection** on a second pad to give it its own
   selected slot and page. For example, press **0** on that pad to reach
   slots 10–16 without moving the grid. Playing a pad then updates the
   grid and GPIO target. Both pads use the same project.
4. Save with **S** on the main screen and relaunch. Try
   `sampi --demo --midi all` with both pads and a MIDI keyboard. The grid
   shows the controller status. An explicit `--numpad` uses just that local
   device for the session unless you also request `--auto-hid`.

For standalone use, try `sampi --headless`. Use `--no-midi` for local
controllers alone. Configure
a **Save project** key or enable project autosave to restore pad assignments at
startup. [Recording auto-save](#auto-save-recordings) keeps individual WAVs.
Only the device that started a take can finish it with **Record / finish**.
Disconnecting it releases the take. Other inputs stay active. Sampi retries
when Linux makes the device available again. **Stop all** affects everyone.

#### Bluetooth numpad on the Pi

1. Close Sampi if it is using keypad isolation. Put the numpad in pairing mode.
2. Run `sampi-config` and select **Connectivity → Pair device → Numpad**. You can also
   press **B** under **MIDI & Controllers → USB HID → Input options → Setup**.
3. Choose **Scan for numpads** or **Show known devices**. The list includes
   other Bluetooth devices. Check the name and address before connecting.
4. Confirm pairing and trust. If shown a passkey, type it on the numpad and
   press its Enter key. Existing bonds are reused.
5. Turn on Num Lock and press **1** on the numpad when prompted.
6. Press **Enter** for **Primary input - isolated**. This enables calculator
   mode and replaces the previous primary keypad. Only Sampi gets this pad's
   keys while the pad is active. Exit Sampi to release it.
   Choose **shared** to allow typing in other apps, or **Keep current settings**
   to pair without changing inputs. MIDI settings stay unchanged.
7. If you already have a primary keypad, **Additional input** keeps it active.
   Use this choice to preserve an extra pad's custom mappings. Switching an
   extra pad to primary removes its extra profile and uses the primary mappings.
8. Press **S** to save. Start `sampi --demo` and press **1** to test playback.

After reboot, start Sampi and wake the numpad by pressing a key. While its input device is missing, Sampi retries the
saved paired and trusted Bluetooth address every 15 seconds. Check
**?** and search for **Controller status**. If the device is missing from
`bluetoothctl devices Paired`, repeat pairing.

Pairing and trust apply to the Pi immediately. Cancelling leaves the Sampi
settings unchanged but does not remove a Bluetooth bond. To return to USB,
select your USB device in **MIDI & Controllers → USB HID → Input options → Setup** and save again.

##### Manual setup and missing packages

If Bluetooth tools are missing or the service is off, run the first two
commands below. Use the wizard again or continue with manual setup.

```bash
sudo apt install bluez python3-evdev
sudo systemctl enable --now bluetooth
bluetoothctl
```

Inside bluetoothctl, run `power on`, `agent on`, `default-agent`, then
`scan on`. Find the numpad and substitute its address below. Follow any
passkey prompts on the numpad. Skip pairing if already paired.

```text
pair AA:BB:CC:DD:EE:FF
trust AA:BB:CC:DD:EE:FF
connect AA:BB:CC:DD:EE:FF
scan off
quit
```

Run `sampi-config` → **MIDI & Controllers → USB HID → Input options → Setup**, enable **Numpad mode** and
select **Primary keypad** → `bt:AA:BB:CC:DD:EE:FF`. For a dedicated pad,
enable **Isolate whole primary** to prevent double input. Save with **S** and start
`sampi`. Or try `sampi --demo --numpad bt:AA:BB:CC:DD:EE:FF --exclusive-numpad`.

The picker requires a connected, readable device reporting a Bluetooth
address and numeric keypad keys. A keyboard sending only top-row digits
can use **Auto-connect local HIDs** instead. Sampi retries the selected interface every
half second while disconnected. Wake the pad to reconnect. If Linux still
shows it disconnected, run `bluetoothctl connect AA:BB:CC:DD:EE:FF`.
You can keep Sampi running during this step.

### USB MIDI host on Raspberry Pi

1. Plug a class-compliant MIDI keyboard into a USB host port on the Pi.
   Use the USB data port with a host adapter on a Pi Zero. Use a powered
   hub if the keyboard needs more power.
2. Run `sampi --demo --usb-midi` and press note **48** for the kick.
   Check the MIDI line for the last note. Try octave down if you see 60.
3. Press **Q** and run `sampi` to record. Plain Sampi listens to both USB
   and connected Bluetooth MIDI inputs. Use `sampi --usb-midi` for USB only.
   You can plug in or reconnect keyboards while Sampi is running.

| Slot | Play / record | Toggle loop |
|---|---|---|
| 1–4 | 48–51 | 64–67 |
| 5–8 | 52–55 | 68–71 |
| 9–12 | 56–59 | 72–75 |
| 13–16 | 60–63 | 76–79 |

By default all channels, including channel 10, use the same starting note
for a given mapping. Key Mode keeps its own root.

**Note 64** toggles the first loop. **CC64** is the sustain pedal.
Press **M** to review or change saved mappings. Use the arrows and Enter.
Existing custom mappings override these defaults.

#### Keyboard/Pad Channel split

If your controller sends pads and piano keys on different MIDI channels,
turn on **MIDI & Controllers → Keyboard/Pad Channel split → Enable split**.
This works in `sampi-config` and in the running sampler's Settings. It starts
off. In the running sampler, changes apply immediately to new notes.

1. Set **Pad channel** to the controller's pad channel. The default is **10**.
   Pads use the normal play, record and loop ranges, with no octave offset.
2. Leave **Keyboard channel** at **All others**, or choose a single channel
   such as **1**. Other channels then ignore notes. CCs, clock, and Program
   Change keep their existing mappings. Device filters still apply.
3. With the default note map, hit **48 on channel 10** to play pad 1.
   Play **60 on channel 1** for its Key Mode root or **72** for an octave up.
   Hit **49 on channel 10** to use pad 2 for the next key. Held notes keep
   their original sound until released or stopped by the pad's playback rules.

A numpad or physical pad hit can also choose the sound. An empty pad or
a page change leaves the last played sample in place. Before your first hit,
the keyboard uses the selected pad if loaded. The grid marks the keyboard
target and **MIDI activity** shows the two channels. You can play pitches
without turning on local Key Mode. A MIDI pad hit exits a local Key Mode lock.
While Record is armed, choose the recording slot with a pad.

For one session with pads on channel 10 and keys on channel 1, use
`sampi --channel-split --pad-channel 10 --keyboard-channel 1`.
Use `--keyboard-channel 0` for all non-pad channels or `--no-channel-split`
to bypass the saved split.

#### Teach Sampi a MIDI key or pedal

1. Finish recording and release your pedal. Press **M** in the grid.
2. Select **First play note**, press **L**, then play the key for slot 1.
   Each following note triggers the next slot. The highest start is 128 minus your slot count.
3. Repeat for **First loop note** if needed. The two ranges must be separate.
   To learn a pedal, select **Record CC**, press **L**, then press the pedal.
4. Press **Enter** to save for all controllers, or **Esc** to cancel.
   Press **D** then **Enter** for the [default MIDI ranges](#controls).

While this menu is open, MIDI events cannot trigger samples or start
recording. Existing loops continue. The first matching note or controller
from any active MIDI input sets the selected field.

Run `sampi --list --usb-midi` to compare all MIDI ports with detected USB
inputs. Use `sampi --usb-midi KeyLab` to filter by a name fragment. To add
a Bluetooth keyboard, run `sampi --usb-midi --ble nanoKEY`. If USB scanning
fails, check `aconnect -i` and `amidi -l`. Ordinary `sampi` also works with
ports that Linux does not identify as USB.

For standalone playback, save your samples with **K**, quit, then run
`sampi --headless --usb-midi --play-only`. This opens the saved project
without using a microphone. For startup, put
`OPTIONS="--usb-midi --play-only"` in `sampi.env` before running
`bash enable-startup.sh`. For live recording use
`OPTIONS="--usb-midi --sync --autosave"` instead.

### Editing and settings

Press **H** for settings and shortcuts, including in calculator mode. Use **Right** or **Tab** for the next page, **Shift+Tab** for the previous page, **Up/Down** to scroll and **Left**, **H** or **Esc** to return. Use **U** to undo the last take or sample edit.

| Keys | Action |
|---|---|
| **[** and **]** | Adjust the selected slot level |
| **,** and **.** | Adjust recording gain |
| **F** / **N** | Normalize this take / toggle automatic normalization of new takes |
| **X** / **D** twice | Reverse / delete the selected sample |
| **C** | Toggle Key Mode for the last selected sample. |
| **B** | Tap at least twice with loops stopped to set a one-beat sync grid |
| **A** / **M** | Choose audio devices for next launch / change MIDI mappings |

Try `sampi --autosave --normalize --gain 120`. Project autosave groups
repeated edits into one write after about a second of inactivity. If you
keep adjusting a control, Sampi attempts a checkpoint after ten seconds.
Completed recordings get priority on the next check. Manual saves, project
switches and normal exit still save without waiting for idle.
To save individual WAV files as well, add [`--sample-autosave`](#auto-save-recordings).

To delete a saved project, press **G**, select the file with the arrows, press
**D**, then **Y** to confirm. Any other key cancels. Open another project first
if the one you want to delete is active. Sampi moves the ZIP into a unique
folder under `.trash` beside your projects. To recover it, move the ZIP back
with an unused name and reopen **G**. Trashed projects still use disk space.

The default project is `~/Sampi/bank.zip`. Use `--project` for another file.

#### Step sequencer

Press **;** (**Ctrl+E** on Piano) or choose **Tab → Sequencer**.
Load a drum sample on pad 1, move to its row and toggle steps 1, 5, 9 and
13 with Enter. Press Space.
Each column is a sixteenth note. Esc returns to the pads while playback continues.

Each of the four patterns in a new project starts at **32 steps** (two bars).
Press **.** for 48, then again for **64 steps**. Press **,** to shorten by
one bar. Saved projects keep their pattern lengths.
The grid shows one bar at a time. Use **Page Down** to reach steps 17–32
and **Page Up** to return. You can also move across the boundary with the
arrows. The editor stays on the page you chose while the playback displays
follow the beat. Shortening a pattern keeps the hidden notes, even after
saving and reloading. Extend the pattern again to hear them.

On a standalone display, open **Sequencer** and scroll below the 16 hits.
Adjust **Length** with Up/Down, then choose **Page** to edit another bar.
Each page shows absolute step numbers. The **N** shortcut in the terminal
still sets the duration of a microphone or input take independently.

| Key | Action |
|---|---|
| Arrows / Enter | Move across pads and steps / toggle a hit |
| , / . | Shorten or extend this pattern in 16-step increments |
| Page Up / Page Down or **<** / **>** | Previous or next page |
| Space / CC96 | Start or stop the sequencer. Stopping also ends overdub. |
| R / CC97 | Start recording pad hits. Press again to leave playback running. |
| U / CC24 | Undo a sequencer edit or overdub. **Ctrl+Y** redoes it. |
| Tab | Edit the selected step with the arrows and Enter. |
| `*` | Cycle one to four hits per step. |
| / | Open the song arranger. |
| F1–F37 | Play available slots from the step editor, where supported by your terminal. |
| + / - | Tempo, default 120 BPM. Stop synced loops before changing it |
| T | Tap twice or more to set internal tempo and enable loop sync. Stop loops first. After a pause longer than two seconds, the first tap keeps the current BPM. |
| s / S | Decrease / increase swing (0–50%) |
| v / V and c / C | Lower / raise hit velocity and chance |
| p / P and b / B | Lower / raise pitch in semitones and pan for this hit |
| [ / ] | Choose pattern 1–4. Without a chain it switches when the current pattern ends |
| A / Backspace | Append the displayed pattern to the chain (max 16) / remove last entry |
| G / CC116 | Toggle the metronome for this session. It clicks on each beat and accents the first step of every 16-step bar. It follows internal or MIDI clock and bypasses FX and input capture. |
| M | Stop and switch between internal and incoming MIDI clock |
| K | Save patterns, chain, tempo and swing in the project |

### Probability, ratchets and songs

In the sequencer, add a hit with **Enter**. Press **c** to lower its
chance in 5% steps or **C** to raise it. Press `*` to cycle from a
single hit through two, three or four evenly spaced hits. A question
mark indicates a chance below 100%. A number shows the ratchet count.
Chance is rolled once per visit for the entire burst, including chords.
Swing stretches or shortens the burst with its step. With external MIDI
clock, repeats land on available pulses, with at most one hit per pulse.

Use **Tab** for Step settings or **/** for Song arranger. On a standalone
screen, scroll below the hits in **Sequencer** to either item. In Step
settings choose the step number, enable Hit, then adjust Chance, Ratchets,
Velocity, Pitch or Pan. Up and Down move, Enter selects, and Up and Down
change the value. Confirm or go back to finish.

1. Choose a pattern in the step editor. Open **Song arranger → Add pattern**.
2. Choose the pattern, 1–16 repeats and a mix. **Keep** leaves the mix
   alone, **G1–G4** recall stored mute groups and **Clear** clears all mutes
   and solos. Empty groups leave the mix unchanged.
3. Return to the list to add up to 64 sections. Open a section to change
   it, move it earlier or later, duplicate it or delete it.
4. Choose **Loop** or **Once** and press **Start**. The first addition
   enables Loop. **Off** uses the original pattern or chain. Song edits
   take effect on the next start. Each section plays the whole pattern
   including later pages. Stopping restores the mix from before the first
   song recall.
5. Press **K** back in the step editor to save the project. Older versions
   play the original hits and chain and lose song and ratchet settings
   if they save the project again.

### Sequencer recording

Overdub rounds incoming pad hits to the nearest swung step. Press Esc to
play from the grid while recording, then reopen the sequencer and press
R to finish. A recorded Key Mode step can hold up to 16 different pitches
on the same pad. Each key remembers its own velocity, pitch at note-on
and gate length. Release different keys at different times to keep that
phrasing. Sustain counts as holding the key. Gate lengths follow tempo
changes and external clock pulses. One-shots play through as usual.

On a pad with sounds A and B, each new Key Mode note keeps the two
independent pitches heard at note-on. Changing the Key Mode transpose of
either sound affects future playing. Existing steps and step previews
keep the recorded tuning. Earlier projects with one stored pitch still
derive B from the live tuning difference. Update both devices before
moving projects between builds to retain the separate pitch data.

The step editor shows the stored chord size or a single gate length.
Pitch and velocity edits move the whole chord. Chance and pan are shared
by the step. Press **Enter** to remove a step and **U** to restore its notes.
Overdubbing the same pitch replaces that pitch while keeping the others.
Live keys have priority under the Key Mode voice limit. Only the wheel
position at note-on is captured, so later pitch bends are not automated.
Use **K** to save. Update Sampi on each device before sharing a longer
pattern. Older 16-step builds only read the first page. Saving from an
older build discards the later pages and may also discard chord details.

**Record + Sequencer play/stop** starts recording pad hits from the grid.
Hold **Record**, press **Sequencer play/stop**, then release both. Look for
**SQ REC** and play your pads. A steady **●** in the top right of the Pirate
LCD, terminal and desktop stays visible while the sequencer records, even
in menus. It clears when you end the overdub or stop. Recording a sample
alone leaves it off. Your pads keep their audio. If a pattern is
already playing, press Record first to join it without restarting.

- **MIDI** uses **CC64 + CC96** by default. Use momentary buttons with the
  pedal assigned to Record. Custom assignments work too. Press **CC97** to
  finish the overdub and keep playing, or **CC96** alone to stop.
- **Numpad** uses **Enter** for Record by default. Assign another key to
  **Sequencer play/stop** under **MIDI & Controllers → USB HID → Shared keymap → Performance keys**. Hold either key and tap the other. The same gesture works with
  mapped Pirate Audio buttons and a footswitch.
- **Terminal** users can assign Sequencer play/stop to a grid letter and
  press it and **R** within 180 ms. Inside the sequencer, **R** alone
  already records notes and **R + Space** also works.

**Record** alone still arms audio sampling. **Space** on the main grid
plays the selected sample. Stop all sounds also stops SQ.

**Sequencer undo** remembers 32 changes in the open project. One overdub
counts as one change, even if you played through several patterns. Undo
restores the original hits and their velocity, chance, pitch and pan.
Undo during recording keeps the transport running and starts a fresh
pass on the next hit. To keep separate takes, turn recording off and on
again between them. Editing a step, pattern length, swing or the chain
also ends the current undo group. Loading a project clears this history. Grid **U** keeps
its separate sample history.

On a physical controller, hold **Tap tempo** (numpad **+** by default)
and press another mapped key on the same device.

| While holding Tap tempo | Result |
|---|---|
| Navigate Up / Down | Move one step forward / back. The default moves only the edit cursor. |
| Navigate Left / Right | Lower / raise tempo by 0.1 BPM. |
| Undo or Undo latest | Undo one sequencer edit. Press again to go back another edit. |
| Sequencer undo | Clear the selected pattern. Use Tap tempo + Undo to restore it. |

To use the physical **+** and **−** keys for steps, map **Tap tempo** to
another key and assign **+** to **Navigate Up** and **−** to **Navigate Down**.
Your existing navigation keys work too. Each press moves one step and wraps at the pattern ends.

Choose **Interface → Sequencer keys → Tempo +/-** in **Settings** or
`sampi-config`. Changes from inside Sampi take effect immediately. The choice
applies across projects.

| Mode | What happens when you browse |
|---|---|
| **Cursor only** (default) | Move the cursor in the pattern you are editing. Playback stays on time and the next Play starts normally. |
| **Preview hits** | Move the same cursor and briefly hear all programmed hits on that step. Works while stopped or playing. Empty steps silence the preview. |
| **Jump playback** | Seek in the playing pattern. While stopped, cue the next Play. Stop clears the cue. |

Previews play each hit once, including low-probability hits and ratchets.
Each lasts up to one sixteenth note or 250 ms, whichever is shorter, plus
a short release. Previews leave active pads, loops and sequencer overdubs
alone. During a sample recording or count-in, only the cursor moves.

In **Jump playback**, the first press starts from the playhead. Keep Tempo
held to step from the last highlighted position. Release and hold it again
to start from the moving playhead. With external MIDI clock, the destination
plays on the next clock pulse.

Releasing Tap tempo after a shortcut leaves BPM alone. A **Sequencer undo**
key pressed by itself still undoes one edit. **Sequencer clear** is also a
separate action in **USB HID → Shared keymap → Learn by action**. Clear removes the hits
and chords on every page of the pattern selected for editing, including
steps hidden by shortening it. It keeps the other patterns, samples, length,
song, tempo and transport. One sequencer undo restores the entire pattern.

Press **H** in the editor for the current keys and global CCs. Remap them
in **sampi-config** or **V**.

- **Interface → Sequencer keys** changes the editor shortcuts. Clear starts
  off and requires an unused key. The other four shortcuts can swap keys.
- **Interface → Letter shortcuts** or **Grid shortcuts** puts a sequencer
  action on the main pad grid. **?** also finds these actions by name.
- **MIDI & Controllers → USB HID → Shared keymap → Performance keys**, **Hardware → Buttons and GPIO → Pirate mappings**
  and **Hardware → Buttons and GPIO → Footswitch** offer the same actions.
- **MIDI & Controllers → MIDI assignments** or **M** on the grid supports
  MIDI Learn. If a custom mapping already uses CC24, Sampi assigns undo
  a free CC and leaves the existing binding in place. Undo fires once
  for 2–127 and rearms at 0–1 in both CC button modes.

In MIDI mode send Start and clock from one controller, or press Space to
wait for clock. The first source controls playback (six ticks per straight
step). Stop, disconnect or a one-second clock dropout stops the sequencer.
Clock mode and transport reset when loading a project.

#### Two sounds on every pad

This is optional. For the default workflow, [pair two numbered pads in Key Mode](#shared-key-mode-and-sample-controls).
To give each pad its own two sounds, open **sampi-config → Sampler → Playback →
Per-pad A/B**, turn it on, save and restart Sampi.

With the switch off, an existing A+B pad plays its A recording at its
saved level. A B-only pad appears empty. The B recordings, settings,
blend and controller assignments are preserved through saves. Turn the
switch back on and restart to use them again. If a pair of numbered pads
also has a B recording, the per-pad sounds take priority while enabled.

**A and B choose which sound you edit or record.** Hitting the pad plays
both sounds together, including in Key Mode. A pad with just A or just B
plays the one sound at its normal level. Changing the edit side is silent
and leaves held notes playing.

1. Play a pad with a sound on A. Press **`)`** on the terminal grid to
   edit **B**, or choose **Menu → Edit pad → Pad tools → Pad sound → Layer B** on the display.
2. Press **R** and record into that pad as usual, or load a WAV from
   **Sample library**. Finish the recording before switching layers.
3. Hit the pad again. Adjust **Layer balance** on the strip to hear
   A alone at **100:0**, both at **50:50**, or B alone at **0:100**.
4. Press **`(`** for A or **`)`** for B. Adjust level, pan, pitch,
   attack, release, trim or loop points. The waveform follows the side
   you choose. Press another pad and you're still editing the same side.
   The desktop grid also accepts these two shortcuts.
5. Press **K** on the terminal grid to save the project. Reopening a
   project starts on A. Each pad keeps both sounds and its own balance.

On **Layer balance**, tap **Up** to move one percentage point toward B
or **Down** to move toward A. Hold to accelerate up to five points per
repeat. In the terminal, **`<`** and **`>`** move by 0.1 point. The strip
knob (**CC22** by default) uses all 128 positions. Values 0, 64 and 127
give **100:0**, **50:50** and **0:100** respectively.

**Copy pad**, **Paste pad**, delete, lock and **Save current** apply to the
selected sound. Mute, solo, the MIDI pad note and the sequencer lane are shared.

To [copy a whole instrument](UI_GUIDE.md#copy-a-whole-instrument), choose
**Edit pad → Pad tools → Copy / paste → Copy both**. Play the destination pad and choose
**Paste both** in that same menu. Both sounds, their settings, the blend
and pad-specific chords move together. A lock on either destination side
blocks the paste. One Undo restores both sounds. For a permanent copy,
[save a pair](#save-and-load-both-layers).

Two polyphonic sounds use two voices per note. A one-voice limit allows
one complete A+B note.

**Link the controls.** Press **Layer A** and **Layer B** together, then
release both. **A+B** stays on as you play other pads. Tap either layer to
edit it alone again. You can also choose **Menu → Edit pad → Pad tools → Pad sound → Edit A+B** over
SSH or on the display. For MIDI, overlap the two button presses (CC50 and
CC51 by default). For the desktop, hold **`(`** and **`)`** together.

**Try two independent envelopes.** On a pad with two sounds, select A and
set **Attack** to 5 ms. Tap B and set it to 140 ms. Set **Release** separately
on each side too. The graphic displays draw both curves. A and B have their
own fades during pad playback and Key Mode, even after you save the project.

- Press **A+B** and look at **Attack**. The strip shows **5/140 ms**, A first.
  Tap **Up** once for **6/141 ms**. The difference stays intact. A shared
  adjustment stops when either side reaches its limit.
- To match the fades, enter a time in the Pad editor or use **CC80** for
  Attack and **CC81** for Release. **Up + Down** resets the displayed fade
  on both sounds. One **Undo** restores both previous values.
- Linking also covers level, pan, pitch, playback mode, velocity, looping
  and Key Mode settings. **Transpose both** keeps the pitch interval.
  Strip **Start** and **End** move by a percentage of each recording.
  Fine steps move a frame at a time. Use the wave editor for one sound.
- A linked pad with just one sound edits that sound. Recording, loading,
  copying, pasting, deleting and naming always target the last side selected
  individually. Linking never copies audio. If either sound is locked,
  unlock it before changing the pair.

The link is a live editing choice. Reopening the project starts on A and
keeps the individual settings and the blend.

**Pad Mode • Listen to B alone.** Hold the mapped **Layer B** button and press a pad.
You hear B at its own level, even at a **100:0** blend. An empty B shows
**B empty**. Release the button for normal A+B hits. B stays selected for
editing. This also applies to the split MIDI keyboard while the grid stays
in Pad Mode.

An audition leaves the saved balance, pad mute and solo settings and
sequencer steps alone. A gate follows its pad release. Running loops
keep their timing and return to their mix when you release B. A loop
started just for the audition stops when you release B.

**Key Mode • Tune one layer by ear.** Hold **Layer A** or **Layer B** and
play the note you want. With a C4 root, **B + G4** sets B to **+7 st**.
The display shows **A C4  >B G4**. Release B to play the pair. **B + C4**
returns B to zero. Repeating a note keeps the same interval.

The range is two octaves either way from the controller's root. The piano
layout follows its start note and octave. The key sets the interval before
Chord Mode expands it. You hear the current mix on your held notes or a short
preview at the root. Tuning adds no sequencer step. Undo reverses each change.
Save the project to keep it. Pad pitch, fine tuning and the other layer stay
as they were.

Use buttons with press and release events, or hold **`(`** or **`)`** on
the desktop. Over SSH these characters only select the edit side. Adjust
**Transpose A** or **Transpose B** on the Key Mode strip there.

To set up two buttons, run `sampi-config` and choose the matching controls.

| Controller | Setup |
|---|---|
| USB or Bluetooth keyboard / numpad | **MIDI & Controllers → USB HID → Shared keymap → Learn by action**. Learn **Layer A** and **Layer B** separately. |
| MIDI buttons | **CC50** selects A, **CC51** selects B. Send 2–127 to press and 0–1 to release. Check **MIDI assignments** if the old map already used either CC. |
| Two GPIO switches | **Hardware → Buttons and GPIO → GPIO pins**. Choose two unused BCM pins. Each defaults to 0 for disabled. |
| Pirate buttons or a footswitch | Assign **Layer A** or **Layer B** in **Hardware → Buttons and GPIO**. |
| Optional indicator LEDs | Choose **Layer A** and **Layer B** in **Hardware → External hardware → External LEDs**. |

Existing projects open with their sounds on A. Simply pressing B leaves
the old file layout intact. A project with B audio or B settings needs
an A/B-capable build. Keep a copy before opening it on an older device.

#### Shared Key Mode and sample controls

1. Play a slot with a number key, function key or numpad, or select via **CC77**.
2. Tap **C**, calculator **/** or **CC20** to lock that sample across all
   controllers. Trim, volume, mute and pitch edits stay on the locked slot.
3. Play the instrument. **F1–F12** play the first twelve semitones. The
   grid digits **1–9** play ascending semitones. **0** switches octaves.
   CrowPi2 and desktop pads start at the root and rise by semitones.
   In the desktop window, **K** toggles Key Mode because **C** is a pad.
   Grid **P**, **Space** and GPIO Play trigger the root.
4. On a calculator, **1–9** play nine ascending semitones. **0** (Switch page)
   alternates the base octave and one octave higher across numpads. Custom
   pad assignments use their assigned pad numbers. With terminal input, tap
   a gate key again to release it. Isolated numpads release on key-up.
5. Toggle Key Mode off to stop pitched notes and restore normal pad controls.
   Arrows and **CC77** cannot change the instrument while locked.

**Layer two pads (default).** Hold the mapped **Key Mode** button, press
two loaded pads and release the button. Try pads **01** and **04**. When
you see **01+04**, play a note to hear both sounds. The first pad is
layer A and the second is B. Each keeps its own numbered slot.

- Already playing one sound in Key Mode? Hold **Key Mode**, press just
  the second pad and release. You keep your keyboard octave.
- On the LCD or terminal, play the first pad, open **Edit pad → Key Mode →
  Layer two pads** and choose the second. **Left** cancels the picker.
- Over SSH, play the first pad and press **Ctrl+K**. Plain **K** saves
  the project. On the desktop, hold **K** to pick pads. MIDI controllers
  can use a momentary button that sends press and release in toggle mode.
- Hold **Key Mode** and pick one pad to return to a single sound. Tap
  **Key Mode** to exit. Save the project with both pads active to recall
  the pair and its balance.

With **Per-pad A/B** enabled, pick two pads without a B recording or
play the two sounds of an A+B pad directly.
For a pair of separate pads, each note plays both pads with their own tuning, level, envelope and voice
mode. Ordinary controls edit the first pad. Use the [Key Mode strip](#key-mode-strip)
to blend and transpose both layers. Two polyphonic sounds use two voices
per note. The sequencer records both parts on their own lanes,
so they play back even after you leave Key Mode.

**Choose a voice.** Open **E → Key Mode** or **Edit pad → Key Mode → Voice & tuning → Key voice** on the
standalone display. **Poly** plays chords. **Mono** restarts the sample on
each note. **Legato** keeps the playhead and envelope when notes overlap.
On gated sounds, releasing the newest key returns to the previous held key.
**Glide** sets the slide between overlapping Mono or Legato notes from 0 to
2000 ms. Save the project with **K** to keep these choices for this sample.

**Balance chords.** Key Mode automatically reduces loud combinations of
notes before the effects. This protection is always active, including
with the FX limiter off. Sustained chords keep a steadier level as the
notes move in and out of phase. Quiet chords keep their dynamics. A stereo
safety check also catches overloads when the keys combine with a loop
or effects. Both changes apply during playback without changing the saved
pad level or FX. If the input meter clips during recording, lower Input
gain before trying another take.

**Read the note.** Key Mode shows the newest active note, such as **C4**
or **F#4**. In Gate mode, release the newest key to see the previous one. A short
one-shot stays readable for 250 ms from the hit. MIDI note 60 is **C4**.
Pads and keys start at your configured root. The name includes Key Mode
transpose at note-on. A layered transpose retriggers both sounds and
updates the labels. Pitch bend and fine tuning leave the labels alone.

**Transpose one pad or a layered pair.** On the grid, hold **Key Mode**
and tap a Navigate button. With a pair, both pads move together and
keep the same interval. A tap on Key Mode alone toggles the mode on release.
Using an arrow keeps the current mode and loops intact. A single pad
uses the new transpose on the next note. A pair previews the change immediately.

| Navigate | Change per press | Strip CC | Menu CC on the grid |
|---|---|---|---|
| ↑ Up | +1 octave (+12 semitones) | 93 | 100 |
| ↓ Down | −1 octave (−12 semitones) | 92 | 101 |
| ← Left | −1 semitone | 90 | 98 |
| → Right | +1 semitone | 91 | 99 |

- Hold **/** on a local keypad, **L2** on a gamepad or **K** on the
  desktop. Use the mapped Navigate buttons or desktop arrow keys.
- In the default MIDI toggle mode, hold **CC20** and tap an arrow CC
  from the table. Remapped assignments work too. Release the arrow
  before stepping again.
- To tune just one layer, browse to **Transpose A** or **Transpose B**.
  The strip knob (**CC22**) follows A, B or **Transpose both**. The
  dedicated **CC105** always adjusts the primary pad. The range is −24 to
  +24 semitones per pad. Save the project to keep the tuning. Pad pitch and
  fine tuning stay independent.
- Plain terminal input over SSH has no key release events. **C** toggles
  Key Mode there (**Shift+C** on Piano). Use a local HID key, a momentary MIDI button
  or CC105 for transposition. MIDI value mode retains its explicit on/off
  behavior.

All enabled MIDI note inputs play the full note range, including loop notes.
The record pedal cannot turn notes into recording commands in Key Mode.
Dedicated record controls still record into the selected slot. Disconnecting
one controller releases its pitched voices while other controllers keep playing.

**MIDI CC buttons** default to **toggle**. A press (2–127) flips the switch
once. Release (0–1) prepares the next press. For example, sending 127 then
0 twice turns mute on and back off. This applies to sync, normalize,
velocity, mute, solo, sequencer play and overdub, loop latch and metronome,
including remapped CCs. Tap the record pedal to arm or double-tap to latch. Knobs keep their continuous ranges.

For a controller that already alternates on and off values, choose
**MIDI & Controllers → MIDI input → CC buttons → value** in
`sampi-config`, save and relaunch. Or run `sampi --cc-mode value` once.
In this mode 2–127 means on and 0–1 means off.

#### Key Mode strip

Tap **Key Mode** to play a pad at different pitches.
On a controller that reports releases, hold **Key Mode**, press two loaded pads and
release the modifier to layer them. The first is A and the second is B.
**Left/Right** browses the Key strip. **Up/Down** changes the value.
The strip knob and display buttons use the same controls. Custom pad strips
keep their order and get any missing Key controls during Key Mode.

You can keep playing while browsing a menu. Tap the mapped **Key Mode**
button, then use your note keys on the same controller. The four Navigate
buttons still move the menu. In the terminal, use **C** (Shift+C on Piano)
and **F1–F12** in Settings. Desktop uses **K**. Key learning, text fields
and confirmation prompts keep their own controls. In the sample library,
playing a note closes the browser and sounds that note in the current mode.

- **Layer balance** appears for a pair. **50:50** keeps the original
  levels. **100:0** plays A alone, **0:100** plays B alone. Browse the
  strip silently. Changing the mix plays both pads at the new balance.
  Hold notes or a chord to retrigger them together. Your keys still
  control the release. Otherwise you hear a short replay of the last
  note or chord, even with Key loop on. Before playing anything you hear
  the root. A preview adds no sequencer steps.
  An A+B pad keeps its balance when you leave Key Mode. The sequencer
  uses that pad's current blend. A pair of separate pads captures the
  blend at note-on and resets its temporary balance when you leave Key Mode.
- **Transpose A** and **Transpose B** tune each pad in semitones.
  **Transpose both** moves the pair together, stopping at either pad's
  ±24 st limit to preserve the interval. The strip shows A then B.
  Each change previews both layers together, just like Layer balance.
  Hold **Key Mode** and use Left/Right
  for semitones or Up/Down for octaves. With two layers this moves both.
  For an octave stack, leave A at 0 and set B to +12. Move **Transpose
  both** down two steps. The strip reads **−2 / +10**. The graphic
  display shows B's waveform when editing B and two markers when editing
  both. **B-A** is the difference between the two transpose settings.
- **Chord settings** opens a separate strip. Press **Up** to enter,
  then **Up** on **Chord mode** to enable the generator for this session.
  Use **Left/Right** to browse and **Up/Down** to edit. Playing notes
  still works. Choose **Back** and press **Up** to return to the same
  position on the Key strip. The terminal also accepts Enter to open
  and Escape to return. Save startup preferences in **Sampler → Chords**.
- **Key loop** repeats held notes using the selected sound's loop points.
  Choose A and B separately on an A+B pad. With a pair of separate pads,
  the strip changes both together and shows A only or B only if they differ.
  Turning Key loop on can restart a short sound if you're still holding
  the key on a mapped keypad. With limited polyphony Sampi restarts
  the newest complete note pairs first. Save the project to keep
  transposition and loop settings.

Entering Key Mode stops the locked slot's ordinary loop. With **Key loop** off
(the default), Loop pads play once and Gate pads follow note releases.
Press **Up** on **Key loop** or turn on **Loop while held** in
**E → Key Mode** to repeat the pinned region or the trimmed sample for
each held key. Release fades the note out, including
with the sustain pedal. Other pads keep looping. Leaving Key Mode restores
normal playback without restarting the stopped loop.

Use `sampi --key-mode 1` to start with slot 1 pitched around MIDI note 60.
Playback speed changes with pitch. Use `sampi --midi-config` to change the root.

#### Play one-finger chords with BGWxChords

If you also use the **Arduino** version of BGWxChords, its default preset
selector and Sampi's **Strip knob** both use CC22. When routing the knob
through Arduino, change the controller and Sampi's **Strip knob CC** to
**58** if free in your setup. Both default maps leave CC58 free. A knob
connected directly to Sampi can keep CC22.

Chords start **off**. To try them on a project with a sound in slot 1, run
`sampi --key-mode 1 --chords`. Use a sustained pitched sound and **Poly**
for the clearest result. The launch flags `--chords` and `--no-chords`
apply to that session.

1. In a running session open **Project → Mixer & FX → Chords** from the menu (**Tab** in the
   terminal). Switch **Enable chords** on. In `sampi-config` the same page is
   under **Sampler → Chords**. Press **S** to save in `sampi-config`.
2. Play the pad you want to use, then enter **Key Mode** with **C**
   (**Shift+C** on the Piano grid), the mapped Key Mode button or CC20.
   If using a keyboard/pad split, play the keyboard channel. Ordinary pads
   and slices keep their usual behaviour.
3. **Korg** is the default when you have no saved preset. Try a black
   key for a chord and a white key for melody. To play a chord on every
   key, choose **Scale Keys**. Try changing **Tonic** and **Scale** while
   holding a key. The tuning of the pad still applies.

| Play mode | How to play |
|---|---|
| Scale Keys | Each key plays a chord on the nearest scale note. A tie goes down. |
| Keys | Pick a fixed **Chord type**. Each key supplies its root. |
| Korg | White keys play a melody and black keys play chords. The two rows move through the scale independently. In C major, C4 plays C4 and C♯4 plays Cmaj7. |
| CC Gate | Play a root silently, then hold a chord type or extension button on a local controller or MIDI device. Release the last button to stop. |
| CC Hold | Play a root and tap a chord button to latch it. Use **Stop chords** to end it. |

On the Piano layout, **Pad 1 note** sets the Korg input rows. With A3,
pads **2, 5, 7, 10, 12, 14, 17 and 19** play chords. Layer transpose
changes the sound while the row assignments stay put. **White keys (st)**
and **Black keys (st)** both start at **0**. Set White keys to +12 for a
melody one octave higher. Black keys moves the whole chord, including bass
and extensions. Both range from −24 to +24 semitones. Projects and presets
with explicit offsets recall them. Older banks inherit your startup values.

On a USB or Bluetooth keyboard, a Korg tap that starts and ends before
the next audio block gets a 10 ms gate plus the pad release. Attacks still
start on the next block. If a new chord used all available voices, letting
go of it brings back missing pitches of the gated chord you still hold.

**CC Gate** and **CC Hold** remember the last root after release. For a
continuously sounding chord, use a gated pad with **Key loop** on. A
one-shot still ends at the end of the sample. In a terminal, tap a gated
key again to release it.

Both scale presets offer 17 scales. Under **Chord voices**, choose
**Poly-chords** to overlap chords or **Mono-chords** for the most recent
chord only. Korg melody keys stay independent. A pad set to **Mono** or **Legato** plays
only the mapped root. Each generated pitch uses a voice per polyphonic
layer. If you run out, try switching off **Two octaves**. The sequencer
records the generated pitches, so playback works with the generator off.

**How chord buttons respond**

Try **Keys** with a Major chord and **Chord retrigger → New notes**.
Hold C, then press the mapped **Chord minor** button. C and G keep
ringing while E changes to E♭. Choose
**Chord release → Restore root** to hear just the held C when you lift
the Minor button. These options work on the **Chord settings** strip
and in **Sampler → Chords** with chords enabled.

| Setting | What changes |
|---|---|
| Chord buttons | In Keys and Scale Keys, **Held keys** changes the current chord. **Next keys** sets up future notes. **Plain keys** starts with single notes you can turn into chords. |
| Chord retrigger | **Whole chord** restarts each tone at its scheduled time. **New notes** preserves shared voices, including pending rolled notes. |
| Chord release | **Auto** follows the play mode. **Keep chord**, **Stop chord** or **Restore root** controls what happens when you release the triggering button. Restore uses the original held key, before scale snapping. |
| Repeat stops chord | Press the same chord button again to stop a chord it started. |
| Extension retrigger | **Whole chord** or **New notes** controls how Add buttons attack. **Type held** and **Type up** restart the whole chord only when a chord type button is down or up, respectively. |
| Extension release | **Keep** leaves the added notes sounding. **Remove** removes the button's contribution. **Auto** removes it with Stop chord or Restore root and keeps it otherwise. |
| Repeat removes ext | Press the same Add button again to remove its extension. |

Korg uses its black keys to choose chords, so the type-button release and
stop options are hidden. **Chord retrigger** still applies to overlapping
chords. White-key melody notes keep their own attacks. Use a mapped
keyboard or momentary MIDI buttons for gestures that depend on release.

With **Whole chord** and **Pre-roll** or **Humanize**, a shared pitch keeps
playing until its turn to restart. Lift the second key early to cancel its
remaining attacks while the first chord continues. The sequencer records
the new attacks and how long each shared pitch was held.

**Save and reuse a chord setup**

Open **Key Mode → Chord settings → Chord presets** with Up or Enter,
or choose **Settings → All settings → Sampler → Chord presets**. The browser also
works when chords are off.

- **Save current** captures the live values, including changes made
  with MIDI. Take the suggested name or enter your own. Select a saved
  preset later to load, replace or delete it.
- **Factory presets** includes eight starting points. Try **Korg Double**
  to play each chord in two octaves. You can also enable **Two octaves**
  on any play mode. Korg melody keys remain single notes.
- **Load now** changes the running sampler. In the separate `sampi-config`
  editor, **Load** fills the draft and **S** saves your edits.
- **Set as default** chooses a starting point for new projects and older
  files without a saved chord setup. A star marks it. A saved project
  recalls its own chords, and an attached slot preset takes priority on its pad.
  **Clear default** returns to the saved Chords settings on the next launch.
  Clear the default before deleting its file. The explicit `--no-chords`
  and `--no-defaults` options still take priority.

User presets live in `~/.config/sampi/chord-presets/`. CC27 and CC44
continue to select the five play modes.

**Rolling a chord**

Open **Chord settings** on the Key strip. With **Chord mode** enabled,
select **Timing**. **Off** plays all tones together. The bass starts with
the first tone and both layers follow the same timing.

- **Pre-roll** plays the first tone immediately, then adds a tone every
  12 ms by default. Choose **Sync to tempo** to use a note division for
  the gap. A 1/16 at 120 BPM is 125 ms. T means triplet. Sampi uses the
  current project tempo, or 120 BPM before you set one. Turn sync off to
  return to your millisecond setting.
- **Humanize** starts with a 3 ms gap and up to 2 ms of variation.
  **Humanize timing** sets the average spacing separately from Pre-roll.
  You can prepare it while Pre-roll is active. Selecting Humanize hides
  the Pre-roll controls and keeps their values for next time.
- Choose **Timing → Off** to keep both sets of values for later. The
  first note always starts on your key press. Sync spaces the remaining
  notes without waiting for a sequencer downbeat.
- Release a key to cancel any remaining attacks. Gated notes release
  together unless you enable **Time releases**. **Release time** then
  sets their spacing as a percentage of the attack timing, initially 50%.
  The pad envelope still controls the fade of each tone.

Timing edits affect future gestures. Recording pre-roll is independent.
The sequencer keeps the actual spacing in milliseconds. Older builds can
play the recorded pitches together, but saving with them loses the spacing.

**Controls.** Open **H → Chords** (**Shift+H** on Piano) for the current
MIDI map, or use
**MIDI & Controllers → USB HID → Shared keymap → Learn by action** to assign buttons such
as **Chord minor**, **Chord add 7**, **Next chord preset** and **Stop chords**.
Save the project to keep chord changes made with buttons and CCs. Use
**Chord presets → Save current** to reuse a setup in other projects.

| Default CC | Function |
|---|---|
| 25 / 26 | Voicing (64 is neutral) / enable chords |
| 27 | 0–25 Keys, 26–51 CC Gate, 52–76 CC Hold, 77–102 Scale Keys, 103–127 Korg |
| 28 / 29 / 30 | Tonic / scale / inversion |
| 32 / 33 | Bass root / double octave |
| 36–39 | Major, minor, diminished, suspended |
| 40–43 | Add 6, 7, Maj7, 9 |
| 44 / 45 / 47 | Next preset / stop chords / one chord at a time |

Send **2–127** on button press and **0–1** on release. The existing
**CC buttons** setting controls toggle versus value switches. Custom
assignments take priority when upgrading. Use MIDI Learn to change any
conflicting numbers.

#### Copy slots and build a WAV library

1. Select the source slot and press **E → C** to copy it. Press **Esc**.
2. Select a destination and press **E → V**. Confirm replacement if prompted.
   The clipboard holds a snapshot of the audio, level, tuning and pad settings.
   Paste repeatedly until you copy another slot or quit.
3. For just the trimmed audio, use **E → L → Paste audio only**. This keeps
   the destination settings and resets its trim and loop points.
4. **U** on the grid undoes the last paste or import. **K** saves the project.

#### Save a pad as a reusable instrument

1. Play the source pad. Open **Menu → Edit pad → Load sound → Pad presets → Save current**.
   Choose the suggested name or enter your own.
2. Select a destination pad in any project, including an empty pad. Open
   **Slot presets**, choose the name and select **Load to pad**.
3. Use **Undo** to recover the previous sound. Unlock a protected pad first.
   Enable **Confirm paste & duplicate** if you want to review replacements.

Each `.sampislot` file in `~/.config/sampi/slot-presets/` contains the full
untrimmed WAV, level, playback and Key Mode settings, trim and loop points,
envelope, lock and current Chord Mode. Edits to those chords follow the pad.
Choose **Use project chords** to return it to the shared settings. Master
volume, effects, tempo and the other pads stay with the destination project.

#### Save and load both layers

1. Pair two pads in Key Mode. Set the tuning and balance by ear.
2. Open **Menu → Edit pad → Load sound → Pad presets → Save both layers**. Choose the suggested
   name or enter your own. **Save current** saves just the selected side.
3. Select a destination pad. In **Slot presets**, choose the preset,
   **Load layers A** and a different pad for the second sound. This opens
   the pair in Key Mode. Sampi asks before replacing sounds, respects
   locks and can **Undo** both destinations in one step.

With **Per-pad A/B** on, you can also save both sounds of one pad
and choose **Load A+B here** to restore them on a single pad.

The file holds both full WAVs, each pad’s settings and level, the balance
and keyboard octave. Pad A controls the pair’s chords. Pad B keeps its
own chord setup when played separately. To use the receiving project's chords,
choose **Use project chords** on A. The project keeps its master volume,
tempo, effects and sequencer. Save the project to keep the pair in place.

#### Browse WAV files

Set **Storage → Sample library → Sample library folder** in **V** or
**sampi-config**. Use an absolute path or a path starting with `~/`.
Blank uses `~/Sampi/Samples`. Changing folders leaves existing files in place.

On the Pi display, open **Edit pad → Load sound → Sample library** or use a mapped **Sample library**
button. Pause on a WAV to hear it. The terminal browser previews the highlighted
file too. Each preview stops sounding pads, loops, Key Mode notes and sequencer
playback. They stay stopped when you leave. Recording takes priority over previews.
To browse silently, turn **System → Sample library → Auto-preview WAVs** off.
You can still choose **Preview** on the display or press **P** in the terminal.

Previews play up to two seconds. Loading or copying uses the full file and
respects **Seconds per pad**. Sampi remembers the source WAV for each pad
when you save the project. Its **[pad number]** stays visible next to the
file as you scroll. A pad with no matching file starts at the last WAV
loaded or pasted, when available. Scrolling and copying alone leave that
bookmark unchanged.

**Switch sounds from the grid.** Hold the mapped **Sample library** button
and tap **Navigate Up (+)** or **Navigate Down (−)**. Each press loads a
full WAV into the selected pad, using the same defaults as a library load.
You'll hear the preview even with automatic browsing previews off. Keep the
direction down for about 0.36 seconds to start repeating. Each WAV gets
time to play. Release either key to keep the last previewed sound. After
15 seconds, press the direction again to continue. The list wraps within
the current folder, Favorites or All samples. A locked pad or a recording
blocks replacement.
Each successful replacement supports **Undo** and normal project autosave.

This works with mapped physical keys on the Pi, including in the terminal
UI. The stock numpad **+** and **−** keys also work during this hold.
Your custom mappings still take priority. On a Pirate Audio HAT, assign
**Sample library** to a tap button and use **Increase** or **Decrease**
while holding it. Set the direction button's hold action to **Repeat** to
keep browsing. The library button's hold is reserved for switching samples.
Over SSH alone, use the WAV browser because ordinary keys have no release events.

- **E → L → Save sample to library** accepts a plain name or a single
  category, such as `Drums/Kick`. Sampi creates missing folders and never
  overwrites an existing WAV.
- **E → L → Load sample from library** previews the selected sound as you
  browse with the arrows. Press **F** to star or unstar the file and **Tab**
  to cycle between all sounds, favorites and category folders. **P** replays,
  **S** stops, **Enter** loads and **Esc** closes. Stars are per user
  and follow file paths.
- Choose a destination before opening the library. Press **0** for the next
  pad page. On Piano, use **Shift+V** to paste and **Shift+C** to copy.
  Playing a pad or MIDI note interrupts the preview and returns you to
  the grid. Key Mode stays active. Tap **Sample library** again to close
  the browser silently.
- **V**, **Paste pad**, **Enter** and **Load to pad** load the highlighted
  WAV and return to the grid with the destination pad selected.
  The WAV replaces the unlocked sound immediately, even when the ordinary
  pad clipboard asks for confirmation. Use **U** on the grid to undo.
  In **Key Mode**, loading a WAV or stepping with **Sample library** and
  **+ / −** keeps your pad and octave selected. Play the next note
  to hear the new sound. Replacing a sliced clip ends Slice mode.
  **E → Tools → Import WAV by path** still previews and asks first.

Library WAVs contain the trimmed mono audio before tuning, level or FX.
Use a project to preserve those settings.

#### Auto-save recordings

**Off by default.** Choose **Storage → Sample library → Auto-save recordings**
after finishing any current recording. Turn it **On** under **V** on the
grid or **Settings** on the standalone display. Only the separate
`sampi-config` command needs **S** to save.

1. Record a pad as usual. The pad is playable as soon as the take ends.
2. Look for **WAV saved** and the pad number. Each take gets its own
   timestamped file in `Recordings/` under your chosen library. The default
   folder is `~/Sampi/Samples/Recordings/`.
3. Press **E → L → Load sample from library**. Use **Tab** to find
   **Recordings**. Overwriting the pad later leaves the earlier WAV intact.

For one session use `sampi --sample-autosave` or `sampi --no-sample-autosave`.
This works for mic, app, Bluetooth, mixed input and resampling. Files contain
the finished mono 16-bit audio at the engine rate, including any automatic
trim, fades and normalization. Sequencer overdubs, imports and later edits
create no extra files. [Interrupted takes](#recover-an-interrupted-recording)
have their own recovery flow.

A background worker writes the files. If the drive is full or too slow,
**WAV not saved** means the take is still on its pad. Before replacing it,
use **E → L → Save sample to library** or save the project with **K**. Let
Sampi finish exiting before removing a drive. At 48 kHz, a minute of mono
audio uses about 5.8 MB. Old recordings stay until you remove them.

#### Sample tools

Select a recorded pad and open **Tab → Edit pad → Pad tools → Tools & slices → Sample tools**. The standalone
menu uses the same path. Up and Down move, Enter opens
an item or starts adjusting it, and Back leaves a preview without writing.
Analysis uses the trimmed sound. Listening and changing the suggested
note leave the pad untouched until you apply an edit.

- **Auto chop** detects attacks. Set Hits to Strong, Normal or Soft.
  Choose the slice count and use Listen to audition each slice. Check
  the numbered destinations, then choose **Write pads**. Sampi uses empty
  unlocked pads in numerical order, skips the original and keeps it intact.
  At least two free pads and two detectable attacks are required.
- **Find loop** ranks up to three similar waveform joins. Choose a match
  and **Hear join** before **Pin loop**. Pinning saves the start and end
  within the trim. Turn Loop on separately when ready to play it.
- **Detect pitch** estimates a steady note relative to A4 at 440 Hz.
  New recordings and WAV imports play at their original speed by default.
  In Key Mode, the controller root plays the original pitch and the other
  keys play relative to it. Try **Listen original**, then choose either path.
  - **Hear fine** previews the correction to the nearest note. **Tune cents only**
    sets Fine tune to that correction (up to ±50 cents) and clears the
    pad's saved root. A sample at 223 Hz stays in its
    octave, close to 220 Hz. This works for pad hits and Key Mode. Manual
    semitones and Key Mode offsets stay as you set them. **Undo** restores
    the previous tuning. The WAV stays untouched.
  - For an absolute keyboard mapping, adjust the suggested Root if needed.
    **Hear as C4** previews middle C. **Set root** maps the detected note
    and cents in Key Mode, which can change octaves. Ordinary pad hits keep
    their speed. **Clear root** returns to the shared mapping.
- **Overdub loop** uses the current recording input. Exit Key Mode, then
  choose **Record one loop**. Sampi starts a stopped loop or waits for its
  next wrap. Play one pass. The preview alternates between the original
  and the mix with **Hear original** and **Hear mix**. Adjust Layer and
  Advance, then choose **Preview changes**. Positive Advance moves late
  input earlier. Lower Layer if clipping is reported. **Keep overdub**
  replaces only the loop region and leaves playback running. **Discard**
  drops the new take and stops a loop started just for the preview.
  Stopping or retriggering that loop cancels the preview and leaves the
  original audio intact. Synced rests are excluded. The pitched pass must fit in recording memory.

Use **Edit pad → Pad tools → Edit history** to undo or redo a write, including a whole
chop in one action. Save the project to keep accepted changes. Analysis
can decline a noisy, very short or changing sound.

#### Edit a sample with E

Press a slot number and then **E**. Use **↑/↓** to select a row,
**Enter** to change it, **Ctrl+U** to clear a text field and **Esc** to go
back. **P** previews the sound and **S** stops the pad. Exit the menu and
press **K** to save. MIDI triggers pause while editing a sample or switching
projects. Existing loops can keep playing.

- **Name** accepts up to 32 characters. Copy and move take the sound,
  name, level and playback settings to an empty slot.
- **Trim** keeps audio from the start frame up to the end frame, excluding
  the end. Enter a frame number or a time with an s suffix such as `0.25s`.
  **U** on the grid undoes the last audio edit, including a move.
- **Import WAV** reads integer PCM (8/16/24/32-bit mono or stereo), mixes
  stereo to mono and resamples to the project rate. The file must fit the
  recording limit. Confirm replacement with `yes` for occupied slots.
- **Export WAV** writes the edited mono sample as 16-bit PCM before level,
  pan, envelopes and effects. Enter a new path such as `~/kick.wav`.
- **Mode** cycles through one-shot, gate and loop. One-shot plays to the end.
  Gate stops on release of a MIDI note, directly connected USB or Bluetooth
  numpad key, GPIO Play button or desktop key/mouse. Set **Release** to 0
  for an immediate stop. Use an isolated Pi numpad to avoid duplicate terminal
  presses. Ordinary terminal input (including SSH) has no key-up events.
  Tap **P** again to release. MIDI notes and terminal number keys toggle Loop pads. Function keys replay them.
- **MIDI velocity** scales the sound with key strength. **Attack** and
  **Release** set fades in milliseconds. **Pan** ranges from −100 (left)
  to +100 (right) on stereo output.

#### Switch projects with G

Projects are the new name for banks. Open your existing ZIP files directly.
Press **K** on the grid or choose **Project → Save / Save as → Save project** on
the display to save the whole piece. Autosave also includes changes to the mix.

- A project keeps its samples, pad settings, master volume, chords, tempo,
  effects, sequencer patterns, metronome, loop sync, mute and solo choices,
  and active Key Mode layers. Playback stays stopped when you open it.
- Audio devices, drivers, controller mappings and system preferences stay on
  the Pi. Use `sampi-config` outside the sampler to change the defaults for
  new projects. Older files start with those defaults.
- To take one sound to another project, choose **Edit pad → Load sound → Pad presets**.
  The preset carries the recording, pad settings and chords. The destination
  keeps its own mix.

Press **G** to open a project or choose **+ New empty project**. You can also use
**Settings → All settings → Storage → New project**. Type a name and press Enter to open
a new project next to your current ZIP. On the standalone display, choose
**Project → New project** and confirm the suggested name, such as `Project 01`.
Sampi skips names already in use.

With Sampi closed, **sampi-config → Storage → New project** creates the file
when you press Enter. Press **S** to make it the startup project. Reverting the
setting leaves the new file available in Projects.

Finish recording first. If you have unsaved edits, choose **Save and open**,
**Discard and open**, or **Cancel**. **A** saves under a new name and switches
to the new project. **C** copies the current project including unsaved edits and
keeps the original open. **T** saves a reusable template or creates a new
project from one. Press **Enter** to open the newly created file. These actions
never overwrite another project. Templates live in a separate `Templates`
folder beside your project files and stay out of MIDI Program Change lists.

Opening a project returns you to the grid with its Key Mode instrument
active if one was saved. Otherwise the grid starts on pad 1.
Cancelling or hitting a load error keeps the current project active. Autosave
follows the project you opened. On the next launch Sampi recalls the project open at quit.
An explicit project or configured startup project takes priority.
If there is no remembered project or its file is missing, Sampi falls back to
`~/Sampi/bank.zip`.

#### Import a USB project with G then U

1. Copy **01.wav** through **16.wav** to the root of a USB drive or into a
   **SAMPI** folder on it. If that folder exists, Sampi uses it first.
   Each number selects one pad. Single digits like **1.wav** also work.
   For a larger kit keep numbering without gaps through **19.wav**,
   **25.wav**, **32.wav** or **37.wav**.
   Sampi checks the entire set before replacing the active project.
2. Connect the drive and make sure Raspberry Pi OS has mounted it. On a
   desktop, opening the drive in Files usually mounts it.
3. Save your current project with **K**, then press **G** and **U**. Select
   the drive if prompted. Enter a new project name or accept **USB**.
4. Wait for the new project to open, then eject the drive through the OS.
   The project is now stored locally alongside your other projects.

Use mono or stereo integer PCM WAVs within your configured recording length.
Sampi converts them to mono at the current sample rate. All 16 numbers
must be present exactly once. Unrelated files are ignored. Existing projects
are never overwritten by the import.

#### Shape the master sound with Y

Press **Y** to adjust the stereo mix while playing MIDI. The signal passes
through high-pass and low-pass filters, feedback delay, reverb, compression
and a peak limiter. Set filter frequencies in Hz, delay time in milliseconds
and amounts in percent. A limiter ceiling of 90 caps the signal at 90% of
full scale. Zero disables each filter, send or dynamics control. Changing
the limiter keeps pending echoes and reverb. Adjusting an active wet level
ramps over 3 ms. Changing delay time starts a fresh delay line. **Bypass
all effects** returns to dry sound. Idle effects sleep after tails decay.

New projects start with effects and velocity scaling off, centered pan and
one-shot playback. Existing 16-WAV projects still load. **K** saves the
current pad settings and effects with the audio. Older versions can read
the WAVs but lose the new settings if they resave the project.

### 5. Play samples with MIDI

Connect your MIDI controller. Try the built-in sounds first. This command leaves the microphone closed.

```bash
.venv/bin/python sampler.py --demo --headless --midi auto
```

Play MIDI notes **48–63**. Press **Ctrl+C** to exit. Now start the live sampler.

```bash
.venv/bin/python sampler.py --bank --headless
```

1. Tap the sustain pedal, then hold MIDI note 48.
2. Make a sound and release the note.
3. Tap note 48 to play it. Repeat with note 49 to add a second sound.
4. Tap note 64 (67 in Piano) to loop the first sound. Tap it again to stop.
5. Press **Ctrl+C** before enabling startup.

> Headless mode can keep [project edits](#save-a-project) with `--autosave` and
> [individual WAVs](#auto-save-recordings) with `--sample-autosave`. You can
> use either setting or both.

### External controls and power

Open **Hardware → Buttons and GPIO** for GPIO pins, rotary encoders and the
footswitch. Use **Hardware → External hardware** for external LEDs and
battery monitoring. Enter BCM numbers for the controls you have wired. A value
of **0** disables a pin. Press **S** to install GPIO Zero if needed and
restart Sampi. Check your board pinout
and other attached peripherals before wiring. Sampi checks for conflicts with
the configured displays, SPI, RGB matrix, DAC and existing GPIO controls.

- **Rotary encoders** supports two independent knobs. Set both A and B pins,
  and optionally the press switch. Start with Navigate and Adjust. On the
  grid a click switches between those roles. A long press (0.6 seconds)
  opens the menu. In menus turn to browse or change values, click to accept
  and hold for Back. Fixed roles include volume, tempo and selected pad.
  See [GPIO Zero encoder wiring](https://gpiozero.readthedocs.io/en/stable/api_input.html#rotaryencoder).
- **Footswitch** takes a momentary switch to ground. Record follows the same
  arm and double-tap gesture as the Record key. **Hold to record pad**
  immediately replaces the current unlocked pad while held. Other choices
  include Play, Loop, Stop, Sequencer, Monitor and Menu.
- **External LEDs** supports three active-high outputs, each with its own
  role. Choose recording, arm, playing, loop, beat, clipping, monitoring,
  low battery or ready. Use a current-limiting resistor with each LED.
  See [GPIO Zero LED wiring](https://gpiozero.readthedocs.io/en/stable/api_output.html#led).
- **Battery and power** can read Linux system batteries and UPS devices via
  [power_supply](https://docs.kernel.org/power/power_supply_class.html)
  and supported INA sensors via [hwmon](https://docs.kernel.org/hwmon/sysfs-interface.html).
  Install the appropriate sensor driver separately. Open **Power readings**,
  the warning report or **Settings → All settings → Hardware → Power readings** on the standalone display.
  Readings refresh every five seconds in the sampler. They describe the
  measured circuit. A bare Pi cannot report total consumption here.
  Low battery is a warning only. Sampi never shuts down based on a reading.

### Optional hardware checks

Run `sampi --devices` to choose or clear saved input and output devices even
if the grid cannot start. `sampi-audio usb` looks for USB audio devices.
`sampi-audio i2s` selects an already enabled DAC. Enable the DAC driver per
its board instructions first. These commands leave boot configuration alone.
Choose `sampi-audio auto` to restore automatic routing. A named audio output takes precedence
even with the Pirate or Adafruit speaker driver enabled.
USB MIDI works with any **External hardware** setting.

* `sampi --optimize` tests five buffer sizes with silent output and saves the
  stable result with the lowest reported latency. Override with `--block 256`.
* `sampi --latency` plays a short noise pulse. Start with low speaker volume
  and place the microphone nearby. This estimates acoustic round-trip latency.
* For the CrowPi2 display, open `sampi-config`, turn on
  **Hardware → External hardware → LCD display → CrowPi2 LCD** and press **S**. Accept I²C setup if requested. Launch `sampi`
  normally. The setting also applies to `sampi --demo` and the startup service
  on their next launch. Save any recordings before restarting a running service
  with `systemctl --user restart sampi.service`. Remove any explicit `--no-lcd`
  from `sampi.env` if you want the service to follow the saved setting.
  Use `sampi --no-lcd` to skip the display for one session. The driver expects
  a 16×2 display with an MCP23008 at 0x21 on bus 1.
  To check both rows, close Sampi and run `sampi-lcd-test` or select
  **Advanced settings → Hardware tests → Test CrowPi2 LCD**. It writes **SAMPI LCD TEST**,
  then shows **Line 2: LOW** and **Line 2: HIGH** for five seconds each.
  These labels refer to the backlight pin. Check for readable characters,
  since a successful I²C write alone cannot confirm them.

### CrowPi2 4×4 sample buttons

From the Sampi folder on the Pi, close the sampler and run these commands.

```bash
bash setup-pi.sh --button-matrix
sampi-buttons-test
```

Setup installs the SPI driver and enables SPI0. Reboot if the device
`/dev/spidev0.1` is missing. Keep GPIO 7–11 free of record/play buttons.
The RGB matrix and LCD have separate settings. You can also turn on **CrowPi2 4x4 buttons** in
**sampi-config → Hardware → Buttons and GPIO → CrowPi2 controls**. Press **S**.
If the SPI driver or interface is missing, choose **Install and save**.
This may ask for your sudo password. Reboot if the SPI device is still missing.
Use `sampi --no-button-matrix` to bypass the hardware for one session.

For troubleshooting, **Advanced settings → Audio engine → Save audio report**
writes statistics after 30 minutes or on earlier exit. Override for one run
with `--audio-report` or `--no-audio-report`.

#### CrowPi2 joystick

Enable **Hardware → Buttons and GPIO → CrowPi2 controls → CrowPi2 joystick** in `sampi-config`.
Save and restart Sampi. The installer also supports `bash setup-pi.sh --joystick`.
The joystick shares SPI0 CE1 with the button matrix, using channels 1 and 0
for X and Y per [Elecrow's pinout](https://github.com/Elecrow-RD/CrowPi2).
Center it during startup and return to center between gestures.
In **Hardware → Buttons and GPIO → CrowPi2 controls → Stick threshold %**, set how far you
must move either axis (default 82%, range 50–95%). Save and restart.
Hold a direction for at least 18 ms. Brief spikes and diagonals are ignored.
Stop Sampi and run `sampi-joystick-calibrate --test` to check the saved threshold.
Once enabled, the reader runs in terminal, headless, desktop and line modes.
In the terminal, press **?**, type **strip**, then press **Right**. Choose a setting
and press **Right** to adjust it on the grid. The Control strip shows one setting
at a time. Record arms a take and switches to the Record strip. Both show
**Sample #** with the current number once a pad is known. Before a take
has a destination, the strip shows **ARMED** or **LATCH**. Move left or right to browse and up or down to adjust.
The keyboard arrows and joystick share the same position. On the final
**Menu** item, press **Up** or keyboard **Enter** to open the main menu.
The Pi display controls open the standalone menu. The absolute strip knob
does nothing on this item.
Desktop shows the strip in its title bar. Without an LCD, headless and line
modes print changes to the console.

In `sampi-config`, open **Advanced settings** to test or calibrate the joystick and
4×4 buttons, or reset joystick calibration. Stop Sampi before using these tools.
With the matrix and LCD enabled, **Hardware → Buttons and GPIO → CrowPi2 controls → Button 16 hold (ms)** sets
the delay for the separate matrix menu. The joystick pauses in that menu.

- **Terminal** — Run `sampi --lcd --joystick` or `sampi --no-lcd --joystick`.
- **Standalone** — Run `sampi --headless --lcd --joystick --button-matrix`.
- **Calibrate** — Stop Sampi and run `sampi-joystick-calibrate`. Press Enter
  with the stick centered, then hold Left, Right, Up and Down as prompted.
  Hold still until each reading appears. The command learns swapped or inverted
  axes and saves valid readings to `~/.config/sampi/joystick.json`.
  Brief spikes are ignored. If readings stay noisy, only the current direction
  repeats. Keep holding until the coordinates appear. Ctrl+C cancels without
  replacing the previous calibration.
  Run `sampi-joystick-calibrate --reset` to restore defaults.
- **Check the axes** — Run `sampi-joystick-calibrate --test`.
  Flick and release to see each direction.
  Press Ctrl+C to exit. Use `--no-joystick` to skip the joystick for one launch.

#### Additional LCD actions with the button matrix

Enable **Hardware → External hardware → LCD display** and **Hardware → Buttons and GPIO →
CrowPi2 controls → CrowPi2 4x4 buttons** in `sampi-config`. Save and restart Sampi. For a one-session
test with both drivers installed, run `sampi --lcd --button-matrix`.
To test standalone operation in the foreground, run `sampi --headless`.
This uses your usual project and saved controls without changing startup.
For a one-time LCD and button test use `sampi --headless --lcd --button-matrix`.
Save your recordings before pressing **Ctrl+C** to exit. Normal `sampi` opens
the grid again. For standalone startup choose **System → Startup mode → Headless**.

Hold the top-right button (16) for 1.2 seconds, then release. Its normal
performance action happens immediately, so leave slot 16 empty for silent
menu entry. While the menu is open the matrix controls the LCD. MIDI can
still play samples. Count buttons left to right starting on the bottom row.

| Buttons | Menu action |
|---|---|
| 1 | Back one level. At the top, return to performance |
| 2 / 3 | Previous / next, or decrease / increase while editing |
| 4 | Open a category, edit a setting, or finish editing |
| 5 | Start or finish recording the selected slot |
| 6 / 7 | Preview the selected slot / stop all sounds |
| 8 | Open project files. Use 4 on Save project, 3 to select Confirm and 4 to save |

**Settings → Shortcuts** includes master volume, tempo, input source,
monitoring, Bluetooth devices and Lock pad. Save the project to keep its volume.
Source and monitoring apply to the session. Use headphones with a mic.

**Edit pad** shows the last pad played and the active layer. **Record → Take options → Record defaults** opens the
same saved defaults as **Settings → All settings → Sampler → Recording**. **Record → Take options → Save rec prefs** stores the current gain, gate threshold, normalization, trigger,
pre-roll and trim. **Project → Save / Save as → Save project** asks before writing
pad edits, patterns and FX to the current project.

Start with all buttons released. Check each pad in the tester. Press Ctrl+C
to exit. If the order differs, run `sampi-buttons-test --calibrate`. Hold
each requested button while pressing Enter on your keyboard. Work from
left to right, bottom row first. The last reading uses no buttons. The
calibration is saved in `~/.config/sampi/button-matrix.json`.

```text
13 14 15 16
 9 10 11 12
 5  6  7  8
 1  2  3  4
```

Run `sampi --demo` to try the pads or `sampi` to open your project. A press
selects and triggers a slot. Empty pads are selected for recording with R.
Gate playback follows the button and loop playback toggles per press.
The buttons work headless and alongside MIDI. Press one button at a time.
Simultaneous presses can look like a different pad on this analog input.

The [Elecrow pinout](https://github.com/Elecrow-RD/CrowPi2) identifies SPI0
CE1 channel 4. The initial thresholds and order follow this
[CrowPi2 example](https://github.com/muratkuzlu/2023_CrowPi2_Examples/blob/HEAD/Examples/button_matrix.py).

### CrowPi2 RGB matrix

Close the sampler and any standalone LED test first. The onboard 8×8 matrix
uses BCM GPIO 12, PWM channel 0 and DMA 10. Use the same HDMI or USB audio
setup as the standalone RGB test. Reserve GPIO 12 for the matrix.

1. In `sampi-config` turn on **Hardware → External hardware → RGB matrix**, press **S** and
   accept installation if prompted. You can also use **CrowPi2 and GPIO**
   in `bash setup-pi.sh`.
   Alternatively run `bash install-rgb.sh` in the project directory as your
   regular Pi user. This one-time step installs the GPIO driver in a separate
   root-owned environment under `/opt/sampi-rgb` and enables a systemd socket.
   Only the installing user can send frames to this socket. The privileged
   writer starts on demand and clears the display on disconnect. Run Sampi
   itself as your normal user.
2. Run `sampi-rgb-test`. A green square should move from the bottom left across
   each row of four pads, moving up after each row. If rows alternate directions, enable **RGB zigzag
   wiring**. Adjust **RGB rotation** in 90° steps. Save and repeat the test.
3. In **Hardware → External hardware → RGB matrix** enable **CrowPi2 RGB matrix**, select **pads**, and
   press **S**. The LCD has its own switch and can stay off. Start `sampi`
   or restart the headless service after saving recordings.

In **Interface → Pad state colors**, choose colors for empty, loaded,
playing, looped, queued, selected, muted, solo, armed and recording states.
Under **Interface → Loaded pad colors**, assign any of the 37 slots its own
idle color. **Default** follows the loaded color. These settings apply across
projects. Press **V** in the TUI to change colors live. Each choice saves automatically.

Each 2×2 square represents one sample. By default, empty slots are dark, loaded slots blue,
playing slots green, loops purple and queued loops cyan. The selected pad stays steady at full configured brightness.
Other pads use 85% of that brightness. **Selected → Default** keeps the
pad's state color and shows a dim gray for an otherwise dark pad. Choose
a custom selection color for the LCD border and one corner LED, or **Off**
to disable LED highlighting. Mute and solo retain their own corner indicators.
The selected pad keeps its live state color. The LCD uses a white border by
default and the terminal underlines the selection.
The TUI follows number keys, function keys and calculator page changes. Headless
mode uses the project selection.

Arming or recording any pad temporarily shows the live input meter. The top
left LED is yellow while armed and red while recording. In progress mode the
right column also shows how much recording time you have used. Finishing or
cancelling the take restores the selected display, including changes made
during recording.

Press **:** to adjust the mode and brightness live with arrows or MIDI Learn.
CC 84 selects pads (0–21), input meter (22–63), recording progress (64–105),
or beat (106–127). Progress returns to pads between takes. Beat follows the
sync cycle or uses the set tempo when there is no cycle. CC 85 adjusts
brightness from 0 to 20, capped at the standalone test brightness (20/255).
These are the default CCs. Existing custom assignments take priority.

Try `sampi --rgb --rgb-mode meter --rgb-brightness 10` or skip the matrix
for one session with `sampi --no-rgb`. If the quick controls show **offline**, audio keeps
running and Sampi retries. Check `systemctl status sampi-rgb.socket` and
`sudo journalctl -u 'sampi-rgb@*' -n 25 --no-pager`. To stop automatic
activation, turn off the setting, close Sampi and run
`sudo systemctl disable --now sampi-rgb.socket`.

### Optional Bluetooth MIDI on Raspberry Pi OS (experimental)

Sampi receives notes from a BLE controller through a native BlueZ ALSA
MIDI port. Use the same steps for onboard Bluetooth or a USB adapter selected
as the system default. No controller addresses are built into the installer.

```bash
cd ~/bgw-sampi
bash setup-pi.sh --ble native
sampi-ble status
sampi-ble scan
```

This enables the Bluetooth service. Setup remembers this choice. Using `--ble off` leaves
Bluetooth settings alone. Do not combine this with a SamplerBox bridge that
disables BlueZ MIDI. Check `systemctl cat bluetooth.service` for `--noplugin=midi`.
If the adapter is powered off, use `bluetoothctl power on` before scanning.

#### Choose a controller without typing its address

Turn on the controller, put it in pairing mode if needed, then run
`sampi-ble` or `sampi-ble scan` in an interactive terminal. After a model-dependent scan of 8–12 seconds
the picker opens. It checks the BLE MIDI service UUID and shows MIDI matches
first. Known devices may still be listed from the BlueZ cache.

| Key | Action |
|---|---|
| Up / Down or type a number | Select a controller |
| Enter | Connect to the selection |
| P | Pair a new controller after confirmation. BlueZ may also trust and connect it. Already paired devices reconnect without pairing again. |
| D | Disconnect the selection |
| A | Switch between MIDI matches and all devices. A question mark means MIDI is unconfirmed. |
| R | Rescan |
| Q or Esc | Cancel |

Check the displayed address before pairing. The picker closes once BlueZ confirms
a new pairing, even when the MIDI connection is still pending. If disconnected,
use Enter in the picker to connect. Run `sampi` to play. Run `sampi --list` to verify that an actual MIDI port
appears. If the device needs an interactive pairing agent, use `bluetoothctl`
with `agent on`, `default-agent`, `scan on` and `pair ADDRESS` for first setup.

Direct commands still work for scripts. Piping `sampi-ble scan` prints a list
without selecting or connecting a device.

```bash
sampi-ble connect AA:BB:CC:DD:EE:FF
sampi --list
```

Choose a **unique** part of the controller's MIDI port name from the list.
The following examples use a nanoKEY. Run one command at a time.

```bash
sampi --ble nanoKEY
sampi --ble nanoKEY --midi auto
```

The second command also listens to the first other MIDI input. Use an exact
port name instead of `auto` to choose it. Both inputs share the grid, with
separate pedal states. If a port disappears, Sampi finishes its recording
and checks every two seconds for its return. For automatic radio reconnection after pairing, use
`sampi --ble nanoKEY --reconnect AA:BB:CC:DD:EE:FF` with your own address. Use `sampi-ble connect ADDRESS` if needed or
`sampi-ble disconnect ADDRESS` to disconnect. If a connected device has no
MIDI port, check `aconnect -i` and verify native BlueZ MIDI support.
For the **nanoKEY Studio only**, if native Bluetooth fails, install with
`bash setup-pi.sh --ble bridge`, select that device in `sampi-ble` and press
**G**. Confirming disconnects its native link and starts a user service with
model-specific notification handles. Stop retries with `sampi-ble stop-bridge`.
Check `journalctl --user -u sampi-nanokey -n 20` if no port appears.

For experimental BLE receiver mode, install with
`bash setup-pi.sh --ble peripheral`, run `sampi-ble advertise`, and start
`sampi` in another terminal. Connect to Sampi from a BLE MIDI central.
For MIDI and phone audio together, leave the advertiser running and start
`sampi --bluetooth-audio` in the second terminal. In the sending MIDI app,
connect to **Sampi** in its Bluetooth MIDI device picker. Select the Pi's audio
receiver separately in the phone's sound output picker. On the Pi,
`aconnect -i` should list **Sampi BLE**. Stop advertising with Ctrl+C.

For standalone use, save your BLE device in MIDI settings. Use
`OPTIONS="--bank --ble nanoKEY"` in `sampi.env` only to override that route.

### 6. Start automatically at boot (optional)

Open `sampi-config` → **System → Startup mode**. Save recordings
and quit any running terminal sampler first. Confirm the choice with `yes`.
The same choices are available from `~/bgw-sampi`.

| Choice | Command | What happens |
|---|---|---|
| Terminal UI | `bash enable-startup.sh tui` | Stops and disables headless Sampi. Opens the interactive sampler on the next local tty1 login. Q returns to the shell. |
| Headless MIDI host | `bash enable-startup.sh headless` | Starts the user service now and at boot. Keeps custom service options. No login required. |
| Normal console | `bash enable-startup.sh console` | Stops and disables the service and turns off TUI startup. Launch manually with `sampi`. |

Check the configured mode with `bash enable-startup.sh status`. Running the
script without arguments retains the original headless behavior.

TUI mode adds a guarded launch block to your Bash login profile. SSH and other
terminals open normally. For unattended TUI startup the Pi must already boot
to the console with automatic login. Otherwise Sampi opens after you sign in
on tty1. The script leaves OS login and desktop settings unchanged. Switching
modes leaves the login block inactive unless TUI mode is selected.

If you enabled lingering only for Sampi, you can also run `loginctl disable-linger "$USER"`.

## Controls

### Connect the Pi to Wi-Fi

1. Open **Connectivity → Wi-Fi** in `sampi-config` or **Settings → All settings → Connectivity → Wi-Fi**
   in Sampi. The wizard shows the active adapter. Use **Change adapter** if
   you have more than one, or **Turn Wi-Fi on** if the radio is disabled.
2. Choose **Saved networks** to activate an existing NetworkManager profile.
   For a new network, use **Scan for Wi-Fi** and select its name. For a
   hidden network, select **Hidden network**, security and the exact name.
3. Check the name and select **Join**. Switching Wi-Fi can drop SSH, so use
   the local controls if losing your connection would leave you locked out.
   Cancel is selected first. For a new protected network, enter its password.
   In the terminal, press Enter to apply or Esc to cancel. On the display,
   select a character group, enter characters, go Back to the groups, then
   select **Connect**. The display shows the length as you type.
4. Check **Status** or **Refresh status**. An asterisk marks the active
   saved profile. If a switch fails, Sampi tries to reconnect the previous
   profile when the adapter is still available. Network access may take a
   few moments to come back.

Use a Pi running NetworkManager with `python3-dbus` and permission to manage
Wi-Fi. The wizard uses the [NetworkManager API](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/gdbus-org.freedesktop.NetworkManager.html).
Sampi sends new passwords directly to NetworkManager. Only a successfully
activated profile is requested for permanent storage. Wi-Fi passwords stay
out of Sampi settings, sample projects and command lines. Use **Saved networks**
for enterprise profiles or credentials set up outside the wizard. For a
new password requiring characters outside the built-in keyboard, create
the profile in NetworkManager first. No driver or network service is replaced.

| Action | MIDI in project mode | Desktop |
|---|---|---|
| Play a sound | 48 up to 47 + slot count | Tap a pad or its key |
| Replace a recording | Tap CC64, hold a note | Tap Shift, hold a pad |
| Finish recording | Release the note | Release the pad |
| Toggle a loop | Next range after the play notes | Right-click a pad or press L (Ctrl+L on Piano) |
| Change sync while loops are stopped | CC69, press to toggle | T |
| Replay selected pad | Tap its note | Space |
| Stop all sounds | Toggle active loops off individually | Esc |

The extended layout keeps your saved controller maps. Sampi moves the loop
range only when needed to prevent overlap or stay within MIDI 0–127.
Play takes priority and starts no higher than 91 for 37 slots. **MIDI
activity** shows the two active starting notes. A standard 16-slot project
outside Piano uses the original ranges.

### Start a loop on the beat

Play a pad and open **Tab → Edit pad → Trim & loop → Loop launch** with Right,
or use **E → Playback → Loop launch** in the terminal. The choice belongs
to that pad in this project and covers both sounds.

| Choice | When a loop starts |
|---|---|
| Now | Immediately, the default |
| Next beat | At the next group of four sequencer steps |
| Next bar | At the next group of sixteen steps, including within a longer pattern |

Set the pad's playback mode to **Loop** or use **L** to latch it. While
the transport runs, the waiting pad pulses. **Q01·14** means pad 01 has
14 sixteenth-note steps left to wait. Press the pad again to cancel.
Transport Stop and switching projects clear all pending starts.
With the transport stopped, the pad starts immediately. External MIDI
clock uses the same beat and bar boundaries. Key Mode's **Key loop**
still follows held keys.

### Synchronized loops

**Loop sync is off by default.** Choose **Sampler → Playback → Sync loops**
in `sampi-config` to change the startup setting. With loops stopped, **T**
on the grid toggles sync for this session. Tapping a tempo or setting a
nonzero tempo also enables it. The sequencer has its own clock setting.

**Loop launch** sets when playback begins. **Sync loops** controls the
spacing of repeats. Either can be used independently.
With sync on, the first synchronized loop sets the cycle unless a tempo
already supplies the beat. Each pad takes as many whole cycles as needed.
The grid and clip editor show the rest between the end of the sound and its
next repeat. The LCD abbreviates it as **+941ms**, for example.

Lowering an already looping one-second clip by a semitone makes it last
about 1.059 seconds. On a one-second grid the next start falls at two
seconds, leaving about **941 ms of rest**. **Z → J** previews the seam
without that wait. Use **L** to hear how the actual loop repeats.

For immediate repeats on one pad, enable **E → Playback → Free loop
(ignore Sync)**. Other pads stay on the grid. Press **K** on the grid to
save this choice in the project. Add **Free loop** under **Interface → Control
strip** for quick access. Existing projects follow Sync until you opt in.

Tap a pad to play immediately over the loops. Stopping the last synchronized
loop resets the grid clock. Free loops keep playing. Omit `--sync` for
independent loops when Sync is off in your saved settings.

### Record button and recording strip

Tap **Record** once to arm, then **hold the destination pad**. Recording
starts on pad press and ends when you release that same pad. Releasing
Record or another pad does not finish the take. For example, tap keypad
**Enter**, hold **3** while making a sound, then release **3** to finish.

For hands-free recording, **double-tap Record within 400 ms**, then tap
the pad. Press the same Record button once more to finish. Arming alone
leaves existing audio intact. Press Record again after the double-tap
window before choosing a pad to disarm and return to the pad view.

To record pad hits instead, hold **Record** and press **Sequencer play/stop**
before choosing a pad. See [Step sequencer](#step-sequencer).

An SSH terminal cannot report key releases. Use **R → number → R** there.
A dedicated Pi keypad or MIDI keyboard still reports releases during SSH.
The 400 ms window runs from the first press to the second. Holding Record
keeps the recorder armed and never changes the single-press behavior.

The recording strip shows input source, gain, monitoring, recording threshold
and Menu. Left/right browses and up/down adjusts.
It stays visible after recording until you trigger a loaded pad for playback.

### Recording tips

### MIDI strip knob

The strip defaults are CC90 left, CC91 right, CC92 down and CC93 up.
Press **CC92 + CC93** together to reset the displayed value. On the grid,
the navigation pair **CC100 + CC101** works too. Use one controller and
one channel. Each button sends 120–127 on press and 0–110 on release.
The shortcut follows your remaps. Key Mode held with an arrow still transposes.
When a CC is taken, **Replace and swap** moves its current control to the
CC you just freed. **Cancel** keeps both assignments. Save to persist changes.

Assign an absolute 0–127 knob to **CC22**. Tap CC90 or CC91 to select a
setting, then turn the knob to set its value. It follows the active pad and
the recording strip. Pitch and pan centre at 64. Switches use 0–1 for off
and 2–127 for on, even in toggle mode. Input source uses 0–31 for Mic,
32–63 for Apps, 64–95 for Bluetooth, 96–111 for Mic + Apps and 112–127
for Mic + Apps + BT. Only the former Mix range has changed.

In the standalone menu, turn CC22 to highlight a category, setting or file.
Tap CC99 to open it, then turn CC22 to edit the value. Tap CC98 to go back.
The knob never presses Confirm. In Edit steps, CC22 selects steps 1–16
(eight MIDI values per step). Tap CC99 to toggle the highlighted hit.
Use the arrows to reach the pad, pattern and transport rows. In Wave editor,
CC22 moves the active marker across its valid range or changes Zoom, Fine
or Snap. Use the up/down buttons for fine marker nudges or editor actions.

To reassign, use **MIDI & Controllers → MIDI assignments → Strip knob CC**
or MIDI Learn. If CC22 was already assigned, check that screen for the
automatically allocated number.

For one-finger chords, see [BGWxChords presets and CCs](#play-one-finger-chords-with-bgwxchords).

### MIDI control strip arrows

For strip and menu arrows, use momentary buttons sending 127 on press
and 0 on release. Values 120–127 press, 0–110 release, and 111–119
keep the current state to filter jitter. Returning to 64 stops repeats.
The Menu button (CC68) still uses 2–127 for press and 0–1 for release.
The same controls work in the TUI and headless panel in both CC button modes.

**Dedicated strip buttons** act on press and repeat while held. CC90 selects
the previous control, CC91 the next, CC92 decreases and CC93 increases.
These follow the active control or record strip, even with a menu open.
Key Mode, solo, mute and velocity move to CC20, CC95, CC94 and CC23 when the old defaults
are intact and those numbers are free. Check custom assignments in MIDI settings.

| CC | Tap on strip | Tap in menu | Hold for 600 ms |
| --- | --- | --- | --- |
| 98 Left | Previous setting | Back | Return to performance |
| 99 Right | Next setting | Open or confirm | Open main menu |
| 101 Down | Decrease | Move down or decrease | Repeat faster |
| 100 Up | Increase | Move up or increase | Repeat faster |
| 68 Menu | Open menu | Return to performance | No repeat |

Left and right taps act on release so a hold never confirms a selection.
Up and down act immediately. Confirmation prompts and one-time editor actions
do not auto-repeat.
Saved MIDI mappings take precedence over the new defaults.

### Mix individual slots live

Press **:**, then **Tab** to switch between session adjustments and the
slot mixer. Use ↑/↓ to pick a row and ←/→ to adjust it. **P** previews the
slot and **Z** clears all mutes and solos. **Esc** returns to the grid.

| Slot control | Default MIDI CC | Values |
|---|---:|---|
| Select slot | 77 | 0–127 spans all active slots in order |
| Edit Layer A / B | 50 / 51 | Requires Per-pad A/B. 2–127 selects the side, 0–1 releases. Press both to link edits. Hold B + pad to hear B. In Key Mode hold A or B + note to tune that side |
| Level | 78 | 0–150% |
| Pan | 79 | Left to right, 64 centered |
| Attack / release | 80 / 81 | 0–10 in 1 ms steps, then progressively up to 5000 ms |
| Velocity response | 23 | Press to toggle |
| Mute / solo | 94 / 95 | Press to toggle |

Sample CCs follow the shared active pad. Existing MIDI CC77 mappings
can still target a slot until the next pad hit. An explicit **T** lock in the trim editor still pins
CC82 and CC83. Use **M** and **L** on the main screen to remap CCs.

Muted slots keep their timing. Solo several slots to hear them together.
Mute takes priority. The grid marks muted slots **M**, soloed slots **S** and
other silenced slots **-**. The RGB grid uses an orange or white corner for
mute or solo. **K** on the main screen saves the mutes, solos, levels,
pan, envelopes and velocity in a writable project.

In the slot mixer press **G** followed by **1–4** to store or replace one of
four mute groups. Each group remembers both mutes and solos. Press **1–4**
alone in the mixer to recall. **Live** identifies a group matching your
current mix. **Z** clears the live switches without erasing any groups.
**K** on the grid saves the groups with the project. You can also search for
**Recall mute group** with **?** or map it to a grid shortcut.

Use **Ctrl+F** on the grid for the live performance view. Press it again
to return. You can play pads while watching input and output levels,
sounding voices, note names and system CPU use. Wider terminals also show
held keys and output audio load. One key can play several voices through
layers or chords. The note list counts each pitch once. A trailing +N
means more pitches are sounding than fit. CPU shows -- while Sampi waits
for a second reading or when the host does not provide CPU information.

For a standalone screen choose **Hardware → External hardware → Screen pages → Default page →
Dashboard** or cycle to **Dashboard**. A pad press leaves this page visible.
The recording view, active edits, warnings and menus still take priority.
On the character LCD, V counts voices, C shows CPU use and I shows input
level. The second line shows notes or transport status.

Hold **Key Mode**, **Tap tempo**, **Sample library**, **Copy pad**, **Paste pad** or a physical
**Record** button to see available combinations. The hints use the active
MIDI or keypad mapping. On Pirate Audio, hold the configured **Shift**
button (A by default) for its button pairs. Let go to clear the hint.
Open menus and active takes keep their own controls.

### Session adjustments

Press **:** on the main screen. Select a row with ↑/↓ and adjust it with ←/→.
These adjustments leave your defaults alone. To change a default, press
**Enter** and edit it on the indicated Settings page. Tempo saves with the project.
**R**, **P** and **S** still record, play and stop. **V** or **Esc** returns.
MIDI controllers stay active and the values update on screen. Inside the
warning monitor V still exports a report.

| Parameter | Default CC | MIDI values |
|---|---:|---|
| Input gain | 70 | 0–127 maps to 0–400% |
| Silence trim | 71 | 0 off, 1–127 maps to −90 through −1 dBFS |
| Pre-roll | 72 | 0–127 maps to 0–250 ms |
| Sound trigger | 73 | 0 off, 1–127 maps to −90 through −1 dBFS |
| Normalize new takes | 21 | Press to toggle |
| RGB display mode | 74 | Pads, meter, progress, beat |
| RGB brightness | 75 | 0–127 maps to 0–20 |
| Tempo | 76 | 0 free, 1–127 maps to 30–300 BPM |

Stop loops before changing tempo. Setting a BPM enables sync. Free tempo lets
the first loop set the cycle length. Input gain affects incoming audio immediately.
Sampi remembers the silence threshold and pre-roll at the start of a take.
It trims once when recording finishes. Each trigger starts at the beginning
of the finished clip unless you set a manual clip start. Raw mode bypasses
silence trim and pre-roll.
Adjusting the trigger while armed changes the waiting threshold. Switching it
off starts the take immediately. Normalization is checked when recording ends.

Live values last for this session. Use `sampi-config` for recording defaults.
To save a CC assignment, return to the main screen, press **M**, select a CC,
press **L**, move your knob and press **Enter**. Existing custom pedal and sync
numbers are preserved. Check the quick controls for the actual CCs after upgrading.

### Capture the start of a sound

Open **Sampler → Recording** in `sampi-config` or with **V** on the grid.
In the shell editor, save with **S**. Inside the sampler, threshold and
silence duration changes save automatically and apply to the next take.
These settings work with microphone, application, Bluetooth and mixed input
in project mode.

- **Trigger dBFS** waits for sound after you press **R**. Try `sampi --trigger-db -30` or `sampi --virtual-input --trigger-db -30`. **ARM** means waiting. Press **R** again while waiting to cancel and keep the previous sample. When input reaches the threshold after gain, **REC** appears. Press **R** to finish. For a gated take, hold the destination pad until finished. The default 0 starts immediately. Triggering works in raw mode too.
- **Pre-roll ms** keeps up to 250 ms from before you press record. The default is 50 ms. Set it to 0 to start at the trigger or button press.
- **Trim dBFS** removes quiet edges around sounds above the threshold. Start at the default of -42. Try -60 for quiet attacks or -30 for a noisy room. Set 0 to keep all the pre-roll and trailing silence. If nothing reaches the threshold, Sampi keeps the full take.
- **Stop after silence ms** ends a take when input stays below **Trim dBFS**
  after the first sound. The default **0** leaves it off. Try **750** for
  short samples. A new sound resets the wait. Pre-roll alone never starts
  the timer. The sampler checks at the end of each input block, then trims
  the quiet tail as usual. Raw recording, zero trim, timed bar recording
  and internal resampling bypass it.

To start at −30 dBFS and finish after 750 ms below −42 dBFS for one
session, run `sampi --trigger-db -30 --trim-db -42 --silence-ms 750`.
Arm with **R** and choose a pad. **Auto 750ms** appears during capture
when there is room. You can still stop earlier by hand.

For a single session with 150 ms of pre-roll and no trimming, run `sampi --preroll-ms 150 --trim-db 0`. Short fades still apply.

Use `--raw` to skip these recording edits when timing a phrase by hand. Wear headphones to keep playing pads out of new recordings.

For two separate physical buttons, `--gpio REC PLAY` takes two verified free BCM pin numbers in record/play order. Use normally open buttons connected to ground. These controls operate pad 1 only. Check the board wiring first.

## Commit from a Mac

In the root of your **development** checkout, run `./sampi-commit --install`.
This links the command into `~/.local/bin`. With that directory on your PATH,
run these commands from any folder.

- `sampi-commit` asks for a commit message when there are changes, then
  commits and pushes development to origin without confirmation. With a
  clean checkout it pushes existing commits.
- `sampi-commit "Adjust trim controls"` supplies the message up front.
- `sampi-commit --no-push` keeps the commit local.
  The older `--push` flag still works.

If files are staged, only those staged changes are committed. Otherwise,
the command includes all changes and new unignored files in the development
checkout. Review `git status` in that checkout beforehand. Other worktrees
are unaffected.

## Try it on a Mac

Open Terminal in the downloaded project folder. Install Python 3.14 first if needed.

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install pygame-ce numpy sounddevice mido python-rtmidi
bash Sampi-Demo.command --sync
```

Right-click **Z** to loop a chord, then right-click **A** to queue the bass. Tap **1** and **2** to play drums. Close the demo when finished.

| Keys | Demo sounds |
|---|---|
| 1 2 3 4 | Kick, snare, closed hat, open hat |
| Q W E R | Low tom, clap, rim, bell |
| A S D F | Bass C, Eb, F, G |
| Z X C V | Chords Cm7, Ebmaj7, Fm7, Gm7 |

To run [Instrument mode](docs/INSTRUMENT_MODE.md) with your own keyboard samples, put the sounds in `~/Sampi/Instruments` and run `bash Sampi.command --instrument`.

Start the recording interface and allow microphone access when prompted.

```bash
bash Sampi.command
```

Tap **Shift**, hold **1** while recording, release, then tap **1**. **Cmd+U** restores the latest untrimmed take. **Cmd+Z** undoes the last project or sample edit. Repeat it to step back through earlier edits.

## Save a project

On the Mac, press **Cmd+S** and wait for **Saved**. The app restores `~/Sampi/bank.zip` at startup. This ZIP contains 16, 19, 25, 32 or 37 A WAVs plus a B WAV for each pad with B audio or settings. Use `bash Sampi.command --project ~/Sampi/set2.zip` for another project.

To copy a saved project from the Mac, substitute your Pi username.

```bash
scp ~/Sampi/bank.zip yourname@sampi.local:~/bank.zip
```

On the Pi, add `--project /home/yourname/bank.zip` to the service options below. Use the actual absolute path and match the original recording rate. Headless playback leaves the ZIP unchanged.

## Moving an existing installation to bgw-sampi

If your original checkout has a different name, stop the old user service
before enabling the new one. Finish recording and save first. Keep your
original directory as a backup. Follow steps 2 and 3 to clone into
`~/bgw-sampi` and install a fresh Python environment.

- Copy your previous service options file to `~/bgw-sampi/sampi.env` and
  check any absolute project paths. Use `bash enable-startup.sh` to install
  the new user service.
- Copy your saved project to `~/Sampi/bank.zip` or open it directly with
  `sampi --project /path/to/bank.zip`. Copy your saved `audio` and `volume`
  files into `~/.config/sampi/` before playing audio.
- If you already use the new folder name, point the existing checkout at
  the renamed repository with
  `git remote set-url origin https://github.com/brorgustav/bgw-sampi.git`.

## Update Sampi

Finish any recording first. Restarting the sampler discards unsaved takes.

### Update from System settings

Open **Settings → All settings → System → Update Sampi** on the sampler, or **System →
Update Sampi** in `sampi-config`.

| Choice | What happens |
|---|---|
| Check current | Fetch and compare the latest version on the installed branch |
| Check dev | Compare against development and keep the current checkout |
| Update current | Install on the current branch |
| Update dev | Switch to development if needed and install |

Checks leave the installed files and project alone. In the sampler,
finish recording and choose **Save & update**. Sampi saves the project,
runs setup on a worker and asks separately about **Restart Sampi**.
Choose Cancel to keep playing. The update stays installed. Return to this
menu for **Restart Sampi** when ready. Save any further edits first.

The in-app updater protects local edits and never requests a forced
install or Pi reboot. If setup needs a password, save and close the
sampler. In the separate `sampi-config` command, choose **Run updater**
to use the normal terminal prompts. Over SSH you can also run
`sampi-update dev --foreground` for interactive development setup.

### Existing Git installation

Run these commands from any terminal on the Pi. Save your recordings
with **K** and quit the grid before installing an update.

For main only, the updater asks **Install Sampi … now? [y/N]**.
Enter **y** or **yes** to continue. Enter alone cancels before stashing
edits, switching branches, installing or rebooting. This also applies to
`--force` and `--reboot`. Preview and already-current runs skip the prompt.

| Command | Action |
|---|---|
| `sampi-update --check` | Preview updates on the current branch |
| `sampi-update` | Update the current branch and offer to reboot (Enter skips) |
| `sampi-update --reboot` | Run `sudo reboot` after successful installation without a reboot prompt. SSH disconnects. Preview, failed and already-current runs skip reboot. |
| `sampi-update dev --check` | Preview switching to development |
| `sampi-update dev` | Install development. Over SSH, run on the Pi and follow the output |
| `sampi-update dev --background` | Start on the Pi and return to the prompt |
| `sampi-update --status` | Show the last local run, its result and recent output |
| `sampi-update --follow` | Follow that run after reconnecting |
| `sampi-update dev --foreground` | Run in this terminal for interactive setup |
| `sampi-update dev --force` | Back up uncommitted changes and update development |
| `sampi-update stable` | Return to the latest main branch |

**Updating over SSH** — Once the Pi has this version, run `sampi-update dev`
and wait for **Update started on the Pi**. You can close SSH after that
message. Ctrl+C stops the viewer. Reconnect and use `sampi-update --status`
or `sampi-update --follow` to see whether setup and service checks finished.
Wait for completion before rebooting. Losing network access on the Pi itself
can still stop a download. A power cut interrupts the job.

The updater starts a [transient systemd service](https://manpages.debian.org/trixie/systemd/systemd-run.1.en.html).
It uses the user manager when [lingering](https://manpages.debian.org/trixie/systemd/loginctl.1.en.html)
is enabled. Otherwise sudo may ask to start the one-time service under your
own account. Sampi leaves the login policy unchanged. The last job's output
is stored in `~/.local/state/sampi/update/last.log`. Detached setup has no
password prompt. If installation needs a password, use the foreground
option from the Pi console. Background tasks never ask to reboot. Only
an explicit `--reboot` requests one.

Development updates skip `apt-get update` and only run APT to install missing
dependencies using cached package lists. If the cache is stale, run
`sudo apt-get update` and retry `sampi-update dev`. Stable updates and
manual installs still refresh package lists.

`sampi-update` streams command output directly, so Git and systemd output
does not pause in a pager at `(END)`. This only affects the update process.

If an older updater pauses at **(END)**, press **q** to close the viewer and
let the update continue. To fetch the fix on a device running an older
development updater, use this once after the fix is published.

```bash
GIT_PAGER=cat SYSTEMD_PAGER=cat PAGER=cat sampi-update dev
```

Use `stable` instead of `dev` to stay on main. Each device needs a version
containing the fix before plain `sampi-update` handles paging automatically.

Use `--check` with either branch to fetch and preview changes without
switching branches, running setup or restarting the service. The full
branch names `development` and `main` also work. Stable follows the latest
`main`. It does not restore a historical backup.

By default, uncommitted changes stop the update. Add `--force` to stash tracked
edits and untracked files locally, then install clean code. Ignored files stay
in place. Preview with `sampi-update dev --force --check`. The update prints
a recovery command. Use `git stash list` to find backups later. Apply one on
the original branch with `git stash apply --index 'stash@{0}'` after checking
that the newest entry is the right backup. Applying may cause conflicts.

If your installed updater lacks `--force`, run this once from the Pi terminal.

```bash
cd "$(dirname "$(readlink -f "$(command -v sampi-update)")")" &&
git -c user.name=Sampi -c user.email=sampi@localhost stash push -u -m "Before Sampi upgrade" &&
sampi-update dev
```

Even with `--force`, the updater stops if the destination branch has
local commits missing from its remote. Before changing the checkout it saves
the previous commit on a local backup branch. This covers source code only.
Recordings, settings and the Python environment are separate.

A branch switch runs setup even when both branches point to the same commit.
Development installs skip the install prompt, including plain `sampi-update`
on development. Main still requires confirmation. Save recordings first.
A running service restarts after successful setup. If setup or the service
startup check fails, the updater tries to restore the previous build when it
has a clean checkout and a saved revision. Read the result before retrying.
Use `sampi-update --rollback --check` to preview an available rollback.

If `sampi-update --help` only lists `--check`, the installed updater still
supports main only. Once the branch-aware updater is published on main,
run `sampi-update` once there before using `sampi-update dev`.

For an older clean Git checkout without the command, install it once with:

```bash
cd ~/bgw-sampi && git pull --ff-only origin main && bash setup-pi.sh
```

### Switch from SFTP or a ZIP download

Use this once if you copied files manually or have local changes you want to keep.
First install Git as shown in step 2. Stop any running sampler before switching.
These commands download a clean copy before moving the old folder to a timestamped backup.

```bash
cd "$HOME" &&
backup="$HOME/bgw-sampi-backup-$(date +%Y%m%d-%H%M%S)" &&
git clone https://github.com/brorgustav/bgw-sampi.git bgw-sampi-new &&
mv -T bgw-sampi "$backup" &&
mv -T bgw-sampi-new bgw-sampi &&
cd bgw-sampi &&
bash setup-pi.sh
```

After setup succeeds, restore your service settings if present.

```bash
if [ -f "$backup/sampi.env" ]; then
    cp "$backup/sampi.env" "$HOME/bgw-sampi/"
fi
```

Copy any custom projects stored inside the old folder from the backup.
Leave the old Python environment in the backup. Future updates can use Git.

If you use headless startup, run `bash enable-startup.sh headless` from the updated
project folder to refresh the service and restart it. Otherwise, launch
Sampi again as usual.

## Performance checks

Run `sampi-benchmark` for offline audio timing with 15 pads, eight Key Mode
voices and recording. Try `sampi-benchmark --voices 4` for a lighter workload.
The P99 column measures the time within which 99% of blocks finished.
Run `sampi-doctor` for a read-only hardware report. Neither command changes
your settings or opens a recording session.

In **sampi-config → Performance → Profile and limits**, Custom keeps your buffer settings and
allows separate voice and display limits. Auto selects Economy on Pi Zero
models, Performance on Pi 5 and Balanced elsewhere. Economy uses 512 frames and four voices,
Balanced 256 and eight, Performance 128 and sixteen. These are starting
points. Test your own hardware before performing. To try a single session,
run `sampi --performance economy`. Explicit `--block` and `--voices` win.

## Troubleshooting

### Starting a fresh session

On the Pi, launching `sampi` stops the current user's headless Sampi service
and closes sampler and demo processes from this installation before opening
audio. This leaves boot settings, MIDI helpers and configuration tools alone.
Device listing, setup, help and version commands leave playback running.
Restart a stopped headless service with `systemctl --user start sampi.service`.

Save important takes before switching sessions. Updated sessions try to save
interrupted, unsaved project edits to `~/Sampi/Recovered-*.zip` after normal
autosave cleanup. Older sessions and processes still frozen after the
10-second interrupt timeout can lose unsaved work.

### Emergency stop if Sampi freezes

Open another terminal or SSH session as the same Pi user and run
`sampi-quit` (also installed as `sampti-quit`). Run it without sudo.
It requests shutdown of the sampler and nanoKEY user services and interrupts
this installation's sampler, demos, display tests, configuration and BLE tools.
After three seconds it force-stops remaining matched processes.
**Unsaved recordings and edits can be lost.** Use the regular quit and save
controls whenever possible.

The command leaves startup settings, Bluetooth pairings, the RGB socket
and system audio services intact. If a forced stop leaves the original
terminal garbled, type `reset` there and press Enter. Restart with `sampi`
or, for installed headless startup, `systemctl --user start sampi.service`.


**Broken pipe opening RawOutputStream (ALSA -32).** This is a playback
startup failure. Sampi retries transient errors three times, using a larger
latency buffer for the last two attempts. Your saved settings stay unchanged.
If it still fails, run `sampi --list`, check the output in `sampi --devices`
and try `sampi --demo --block 512` to test playback without the microphone.

If PortAudio reports that a running stream stopped, Sampi retries that
stream in the background. The grid and **W** show the reconnecting side.
You can still save the project with **K** after finishing a recording.
Audio during a dropout cannot be recovered. If a device returns under a new
audio ID, save the project and restart Sampi to refresh PortAudio's device list.

### No sound or wrong microphone

Run the device report on the Pi.

```bash
cd ~/bgw-sampi
bash diagnose.sh
```

Use the **Python audio device list** at the end. Its numbers can differ from ALSA card numbers. Replace 2 and 4 below with your input and output numbers. Stop the service before testing manually.

```bash
.venv/bin/python sampler.py --input 2 --output 4 --rate 48000 --block 256
```

### Automatic sample rate and channels

New setups use **Auto** for the rate and both channel counts. To try it
for one session without changing saved settings, run

```bash
sampi --rate auto --in-channels auto --out-channels auto
```

To save these choices in **sampi-config**, set the following and press **S**.

| Menu | Setting | Automatic choice |
| --- | --- | --- |
| Advanced settings → Audio engine | Auto sample rate | On |
| Audio → Input | Input channels | Auto, tries mono first |
| Audio → Output | Output channels | Auto, tries stereo first |

Open **Audio → Audio status** inside Sampi to see the actual input,
output, channel counts, engine rate and buffer. **(Auto)** marks choices
Sampi made. A system default or HDMI alias also shows its physical ALSA
device when Sampi can identify it. The page follows USB reconnects.
From a separate SSH session, `sampi-config` shows the last opened
route above the settings for the next launch.
The input channel selector appears when a physical mic is in use. A stereo
mic still records the left channel to a mono pad. The Pirate Speaker uses
a stereo I²S bus and mixes both sides for its single speaker.

At startup Sampi tries 48 and 44.1 kHz first. At each rate it checks the
selected output and active microphone independently, trying both channel
counts where needed. It also checks a saved rate, the remaining rates below
and any device default in the 8–192 kHz range. The first shared 16-bit
format wins. The full list of built-in rates in Hz is

```text
8000   11025   12000   16000   22050   24000   32000   44100
48000  64000   88200   96000  128000  176400  192000
```

Existing explicit settings stay fixed. For example, `sampi --rate 44100
--out-channels 1 --in-channels auto` pins the rate and mono output while
allowing either mic format. App or Bluetooth capture follows the engine
rate. Mixed capture also checks the physical mic. A device missing at boot
can negotiate channels on its first connection at the running rate. Restart
Sampi with both devices connected if they need a different common rate.

Projects convert in memory on load, including trim and loop positions. Saving or
autosaving edits writes the project at the active engine rate. To see the current
ALSA hardware rates during playback or recording, run
`grep -H '^rate:' /proc/asound/card*/pcm*/sub*/hw_params`.

### Change startup settings

If you needed custom device options, test them with the live MIDI command first. Create or edit the settings file **before** running the startup script. The script preserves existing settings.

```bash
cd ~/bgw-sampi
nano sampi.env
```

Example file with explicit device numbers, using the same sample numbers as above.

```ini
OPTIONS="--bank --input 2 --output 4"
```

Save with **Ctrl+O**, **Enter**, then **Ctrl+X**. For an already installed service, restart it and check the log.

```bash
systemctl --user restart sampi.service
journalctl --user -u sampi.service -n 40 --no-pager
```

### MIDI or startup problems

- Connect the controller before starting. Restart the service after reconnecting it.
- Run `.venv/bin/python sampler.py --list` to see MIDI ports. Try `--midi "Exact port name"` in the terminal if automatic selection chooses the wrong one.
- If the service fails, check the log above. It retries every five seconds. Verify the project is in `~/bgw-sampi` and the user can access audio and MIDI devices without a desktop session.

### Crackles or delayed playback

Try `--block 512` for dropouts. For lower latency try `--block 128` and watch the audio warnings. At 48 kHz, 256 frames span 5.33 ms. Actual playback latency also depends on the device and driver.

### Run the tests

```bash
cd ~/bgw-sampi
.venv/bin/python -m unittest -v
.venv/bin/python sampler.py --help
```

## License

Copyright © 2026 bgw (@brorgustav). Sampi is available under the [MIT License](./LICENSE).

### Performance navigation

Press **Tab** or **Ctrl+G** on the grid, tap a mapped **Open menu** key
or hold **B** on the Pirate HAT. The [shared menu](UI_GUIDE.md#one-menu-across-screens)
fits five choices on the LCD.

| Choose | For |
|---|---|
| **Edit pad** | Load, trim, loop, shape, layer, copy or lock the last pad played |
| **Record** | Arm a pad, monitor the input, set take options or capture the mix |
| **Sequencer** | Play, overdub, edit steps and patterns, set tempo and click |
| **Project** | Open, save, copy, create, mix, apply effects, import and export |
| **Settings** | Shortcuts, Audio, Controllers, Connections and All settings |

**Up / Down** or **+ / −** move or adjust. **Right** opens, applies or
confirms. **Left** goes back one level. **Enter** also selects in the
terminal. On confirmation lists, highlight the intended action first.
For a name without a typing keyboard, choose **Pick characters**.

Hold the mapped **Open menu** key from the grid for about half a second
to reach **Settings → Shortcuts** directly. **G**, **;**, **Y** and **V**
open the terminal project browser, sequencer, effects and settings.
On Piano use **Shift+G**, **Ctrl+E**, **Y** and **Shift+V**.

The automatic view keeps the selected sound’s details above the strip.
Choose **Hardware → External hardware → Display options → Grid view → detailed** for more per-pad
information. The compact grid fits 25×8. Below 60×16, Trim, session adjustments
and audio warnings pause so an unseen command cannot modify a sound or reset
the counters. Enlarge the window or press **Esc**. Playback continues.

### Clip editing shortcuts

Clip start and end move by 1% of the original sample per normal step, rounded
to the nearest frame with a one-frame minimum. A 100 ms hit moves by 1 ms
and a 10 second loop by 100 ms. Waveform zoom reduces the step for clip and
loop markers. Use **,** and **.** in the clip editor for exact one-frame moves.
Absolute MIDI controls still span the sample and fine encoders nudge by frames.

In **Z**, press **H** for help. **+/-** zoom, **A** follows playback,
**F** changes arrow speed, and **N** snaps coarse moves to nearby zero
crossings. **U** undoes up to 32 marker edits per clip in memory. **T**
locks the editor and MIDI trim CCs to a pad. **E** opens its settings.
Use **[** and **]** to hear the first or last quarter-second, **I** for
the whole recorded clip before manual trims and **P** for edited playback.
These manual **[**, **]** and **I** auditions stop that pad's loop. **B** pins the current
markers as independent pad loop points. Adjust the regular markers for
one-shot playback or press **B** again to unpin. Save with K on the grid.

### Controller profiles and keypad navigation

In **sampi-config → MIDI & Controllers → MIDI devices and profiles**
to name a port, restrict its channel, select a role, test incoming messages
or assign notes and CCs. Port names survive ALSA client renumbering.
Identically named ports with the same port number share a profile. Choose
**USB HID → Input options → Devices and pairing → Test or map a keypad key** to press a physical key before assigning it.
Close Sampi before testing. Battery and RSSI appear if BlueZ reports them.

On a keypad using the shared map, enable **USB HID → Input options → Menu access → Hold for
menu** to use an isolated Pi keypad’s **Shift key** (default **0**). An optional
double tap opens the main menu and adds 280 ms to single taps of that key.
Holding **Switch page** opens the main menu even with these shortcuts off.

- Use the four **Navigate** assignments from **USB HID → Shared keymap → Performance keys**
  to move through menus. Other controllers can still play. The idle timeout
  returns to the pads. Zero disables the timeout.
- In the TUI, hold Shift and press **Enter** for stop all,
  **1** trim, **2** live, **3** edit, **4** loop, **5** play, **6** stop,
  **7** undo, **8** save, **9** Key Mode or **+/-** volume.

### Automatic playback mode

New recordings and library WAVs shorter than one second play through on a tap. At one second
or longer, hold the pad or MIDI note to play and release to stop. Sampi uses
the duration after automatic trimming, before pitch changes. Change **Sampler →
Recording → Gate from ms** in **V** or **sampi-config**, or launch with
`sampi --gate-ms 1500`. Set **0** to keep the slot mode on re-recording
and the configured new-sound default on WAV import. This rule also applies
when copying a WAV from the library to a pad. Pad copies, presets and saved
projects keep their own playback settings. Override individual takes
with **E → Playback → Mode**.

### Pad editor tabs

Open **E** on the grid, or **Tab** from the waveform. Use Tab or Left/Right
to move between Playback, Envelope, Pitch, Key Mode, Tools and Library. **Z** returns to the
waveform. On the **Pitch** tab, choose **Slot pitch** (±24 semitones) or **Slot cents**
(±100 cents). Press **Enter**, clear with **Ctrl+U**, type a value and press **Enter** again.
Changing either setting replays the sample from **Start** to **End** at the
new pitch. This works from the strip, the pad editor and MIDI CC86/87.
Turn the knob again to restart the audition or press **S** to stop.
**+12** plays an octave higher at twice the speed. The pad keeps its level,
pan, attack and release. A running loop keeps its clock, and tuning a pad
during a sequencer overdub adds no hits. Both settings default to zero
and leave the recorded WAV untouched.
Key Mode offsets and individual sequencer hit pitches add to the slot tuning.
Save with **K** from the grid.

### Find a MIDI assignment

Press **M** on the grid and move a knob, tap a button or play a note.
The editor shows the last note or CC, its value, source, channel and matching
control. **F** finds the corresponding row without changing it. Press **L**
to learn a new assignment, **Enter** to save or **Esc** to cancel. Pad
triggering pauses while this screen is open. A **Device map** label means
the sender has its own assignments. **M** edits the global map.

### MIDI Learn in sampi-config

1. Connect the MIDI controller and open **MIDI & Controllers → MIDI assignments**.
2. Highlight an action and press **L**. Sampi listens on all available MIDI inputs and channels. The first matching message wins.
3. Play a note for the first play note, first loop note or Key Mode root.
   For a CC, turn a knob or press a pedal. Confirm with **Enter** or cancel
   with **Esc**. A CC conflict offers a swap. Keep the play and loop ranges separate.
4. Press **S** to save and relaunch Sampi. Use **M** on the grid for live learning.

To opt into per-device channel filters, roles and assignments, enable
**MIDI & Controllers → MIDI input → Use device mappings**.
Disabled ports remain disabled in either mode. Key Mode is always shared.
For a separate mapping, open **MIDI & Controllers → MIDI devices and profiles**, select a connected device and choose **MIDI Learn**.
Learning follows the profile's channel selection. A custom device map
starts as a copy of the global map and takes precedence for that device.

### Sustained playback check

Run `sampi-benchmark --voices 4 --block 512 --seconds 120` for a paced
synthetic test of 15 loops, four keys and recording. It reports processing
time, stops at 84°C when the Pi temperature sensor is available and leaves
your devices and projects alone. Test live USB and Bluetooth separately.
Retriggering an active voice smooths large jumps over 0.5 ms without
shifting the trim marker. A pinned free loop retriggers at its loop start.


### Count in, slice and audition

- In the sequencer, select an empty pad lane. **N** cycles through 1, 2,
  4, 8 bars and manual length. **Y** arms a one-bar audible count-in on the
  internal clock. Recording starts at the following downbeat. Press **Y**
  again to cancel or finish early. Longer takes require sufficient recording
  capacity at the selected tempo.
- Open **E → Tools → Play as slices**, then enter **4**, **8** or **16**.
  Each consecutive pad or MIDI note from the configured Key Mode root plays
  one equal portion of the trimmed recording. Hits restart the shared slice
  voice. **C** exits. Adjust trim and reopen slices to change the boundaries.
- Open **E → Library → Load sample from library**. Browse with arrows to
  audition through Sampi's output, **P** to replay, **Enter** to choose the
  WAV for the pad, or **Esc** to cancel.

### Watch incoming MIDI

Run `sampi-midimon` from any directory and play a note.
Each line shows the time, input port, event and MIDI channel (1–16 where applicable).
Use `--list` to see port names, or `--port iphone` to monitor matching inputs.
The monitor checks for connected controllers every two seconds and prints status every five seconds, including dropped events. Press Ctrl+C to exit.

### Additional live MIDI controls

Pad controls follow the active pad. Pitch and fine tuning are centered at MIDI value 64.

| Default CC | Control | Range |
|---:|---|---|
| 24 | Sequencer undo | Once per press |
| 86 | Pad pitch (semitones) | -24 to 24 |
| 87 | Pad fine tune (cents) | -100 to 100 |
| 88 | Master volume | 0 to 100 |
| 89 | Monitor level | 0 to 100 |
| 96 | Sequencer play/stop | Toggle or value |
| 97 | Sequencer record | Toggle or value |
| 102 | Playback mode | One Shot / Gate / Loop |
| 103 | Choke group | 0 to 16 |
| 104 | Loop crossfade (ms) | 0 to 100 |
| 105 | Key Mode transpose | -24 to 24 |
| 106 | Key Mode fine tune | -100 to 100 |
| 107 | Reverb | 0 to 100 |
| 108 | Delay | 0 to 100 |
| 109 | Delay time | 10 to 2000 |
| 110 | Delay feedback | 0 to 90 |
| 111 | Low-pass | 0 to 20000 |
| 112 | High-pass | 0 to 20000 |
| 113 | Compressor | 0 to 100 |
| 114 | Limiter | 0 to 100 |
| 115 | Loop latch | 0 to 1 |
| 116 | Metronome | 0 to 1 |
| 117 | Swing | 0 to 50 |
| 118 | Gate duration threshold | 0 to 60000 |
| 119 | Monitor mode | Off / Record only / Live |

### Live performance tools

- Play the pad you want to keep. Choose **Tab → Settings → Shortcuts → Lock pad**
  and press **Enter** or **Navigate Right**. Check the sample number and
  **On**. You can still play the sound. Trying to record over it cancels
  the take and disarms recording. The lock also blocks replacement and
  deletion. Use the same switch to unlock. Press **K** to save the project.
- **Edit pad → Pad tools → Lock pad** controls the same lock, even if you customized
  the main list. **Interface → Shortcuts** sets the menu order.
  A nonzero rank puts Sample lock in the list.
- **U** undoes a project or sample edit. **Tab → Edit pad → Pad tools → Edit history → Redo latest** reapplies it.
  **Tab → Edit pad → Pad tools → Edit history** also includes sequencer changes and shows
  which edit will be undone next. Loading a project clears the history.
- **Record → Capture mix → Record mix to WAV** starts a stereo recording of Sampi's
  complete output. Open the menu with **Tab** in the terminal or **Menu**
  on the display. Play as usual while **WAV REC** is visible. Choose
  **Stop mix WAV** to finish. Wait for the saved message before removing
  storage. No pad is used.
- Files go to `~/Sampi/Performances/mix-YYYYMMDD-HHMMSS-ffffff.wav`.
  Set **Settings → All settings → Storage → Mix recordings → Mix WAV folder** to another
  absolute path, or clear it for the default. Changes affect the next file.
- Map **Record mix to WAV** under **MIDI & Controllers → USB HID → Shared keymap → Learn by action** for one-button start and stop. It's also available for Pirate
  buttons, gamepads and terminal shortcuts. The mix includes samples,
  sequencer, FX, metronome, output volume and any monitored inputs.
  Enable live monitoring to include a mic or Bluetooth stream between
  takes. Mono playback is duplicated to stereo. The recorder stops and
  reports an error if storage falls behind or the WAV size limit is reached.
- **Y** opens master FX including bitcrusher and saturation. Zero bypasses each.
- **E → Pitch** sets per-trigger random pitch in cents and velocity reduction
  in percent. Both default to zero.
- **E → Tools → Time stretch** replaces the trimmed sound with 50–200% of
  its duration and resets its loop and trim points. Processing happens offline.
  U undoes the edit.

### Plug and play

Open **Shortcuts** for Sample lock, volume, tempo, input, monitoring
and Bluetooth devices. Use **Interface → Shortcuts** to add shortcuts.
Existing custom orders are preserved. **Settings → All settings → System** includes connections,
recovery and shutdown. **Audio → Audio status** shows the stream readings.
**Shut down Pi** in the menu still requires confirmation and a saved project.

**Save and power off with one keyboard** — On the grid, hold **Navigate
Left + Right + Up + Down** together for three seconds. The display counts
down. Release any key to cancel. The keyboard or numpad must report all
four mapped keys together. USB and Bluetooth HID both work. Terminal
keystrokes over SSH, separate devices, MIDI and gamepads cannot start it.

**Save and reboot with one keyboard** — Assign **Copy pad**, **Paste pad**
and **Undo** (or **Undo latest**) to three keys under **MIDI & Controllers →
USB HID → Shared keymap → Learn by action**. Hold all three on the grid for three seconds
on one USB or Bluetooth keyboard. Release any one during the countdown to
cancel. Sampi saves the project and resume position before rebooting the Pi.
SSH disconnects. On that keyboard a solo Undo takes effect on release so
you can start the shortcut with any key. Sequencer undo stays separate.

**System → Reboot Pi** starts with Cancel selected. **Save & reboot** in the
running sampler saves the current project and resume position before requesting
a full reboot. Close other apps first. SSH will disconnect. From a separate
`sampi-config`, close Sampi first or use its live System menu instead.
**Restart Sampi** only restarts the app.

Finish recording, overdubbing or exporting a WAV first. A failed save or
another project edit during saving cancels the power request. Both actions use
the current user's systemd permissions without prompting for a password.
If Raspberry Pi OS denies the request, save your work and use an authorized
login. Wait for the operating system to finish shutting down before removing
power.

**Open the hardware menu** with Tab or Ctrl+G on the grid, Tab on the desktop,
or a hold on B on the default Pirate HAT layout. Choose **Settings** to edit
your launch settings using four buttons. **B** accepts and saves the value.
**System → Startup mode** inside that editor can change the next boot
without interrupting this session. See the [standalone editing guide](UI_GUIDE.md#change-settings-without-ssh).

Startup reports display, audio and controller progress. The RGB matrix
fills in quarters. Check **Settings → All settings → System → Startup & recovery → Device checks** for driver
errors. Optional hardware failures leave other working devices available.
These checks open drivers and streams. They cannot verify that a speaker
is audible or that an attached SPI display is showing pixels.

With the default all-input MIDI route, Sampi retries paired, trusted
Bluetooth MIDI devices every 45 seconds. Automatic HID input also retries
trusted Bluetooth numpads and recognized gamepads. Disable these attempts in
**Connectivity → MIDI options → Reconnect trusted controllers**. Explicit
Bluetooth addresses and selected keypads retain their own retry logic.

[Local input discovery](#where-to-plug-in-the-keypad) works independently
of MIDI. If you disable **Auto-connect local HIDs** and enable **Numpad
mode** with no saved devices, the TUI offers **Ctrl+B** when it finds a
dedicated numpad. This manual choice lasts for the session.

From the repository, preview a hardware preset before applying it.

```bash
bash setup-pi.sh --preset pirate-audio --plan
bash setup-pi.sh --preset pirate-audio --wizard
```

Use `--preset auto` to recognize a Pirate Audio Speaker or CrowPi2 from
device-tree product information. Unidentified boards keep the existing setup.
Some HATs lack identification data and need a manual preset.

Choose **pirate-audio** for the Speaker HAT DAC and display,
**adafruit-bonnet** for the stereo Speaker Bonnet, **crowpi2** for the LCD,
RGB matrix, buttons and joystick, or **generic** for automatic audio without
those peripherals. Presets reset the display, matrix and joystick switches.
Extra flags override them. Use `--adafruit-bonnet` alone to keep your current
displays. Explicit speaker setup can switch a complete Sampi-managed DAC
block. The Pirate display disables SPI0 readback, so check the boot overlays
before switching back to a CrowPi2 joystick. Reboot after changing overlays.

The wizard shows the reported HAT product when available and checks SPI
and I2C availability. Verify the actual wiring yourself. With evdev installed,
the wizard flags likely dedicated numeric keypads. Leave automatic discovery
enabled or choose a primary device for manual control. The first login installer on
new Sampi images opens this wizard.

With automatic audio, Sampi remembers working device names on exit and
tolerates ALSA card renumbering. Explicit selections take priority. Project mode
can start without a microphone or speakers. The watchdog retries missing
devices. On Linux, changes to ALSA devices trigger a PortAudio rescan when
a stream is missing. This briefly reopens streams and waits for recording
and working playback to stop. If a driver remains stuck, save and restart Sampi. Use `sampi-config --setup` to select a device when several
match. Driver format errors and explicit CLI device errors still need attention.

On clean exit Sampi remembers the last project, selected pad, control strip item
and main display page. Save edits separately. The Pads and Mixer screens show
M for open MIDI ports and BT for routed Bluetooth input. In the standalone
menu, **Edit pad → Load sound → USB files** scans mounted USB drives and their SAMPI
folders. Opening the USB browser also asks UDisks to mount unmounted FAT,
exFAT and NTFS USB media read-only without prompting for permissions.
If access is denied, mount the drive manually. Select a WAV to preview or confirm loading it into the current pad.

In **Hardware → Buttons and GPIO → Pirate mappings**, assign **Shutdown** to a two-button combination. Press
the combination, then confirm with B or cancel with A. Finish recording and
save the project first. Shutdown requires local system permission.

For existing headless installations, save and quit first. Run
`bash enable-startup.sh headless` to install the updated service and restart it.
After two consecutive failed starts less than two minutes apart, the next
service attempt uses automatic audio, all MIDI inputs and an empty temporary
project. Check `journalctl --user -u sampi.service -b`, correct settings, then run
`systemctl --user restart sampi.service` after safe mode reports ready.

### Browser preferences

On the Pi run `sampi-config --web`. For remote access open a second terminal
on your computer and forward the local port, replacing the account and host.

```bash
ssh -N -L 8765:127.0.0.1:8765 yourname@sampi.local
```

Open http://127.0.0.1:8765/ on that computer. The page edits audio, monitoring,
performance and display defaults for the next launch. Only run this on a
trusted single-user Pi. Local users can access the page. Stop the server and
tunnel with Ctrl+C when finished.

### Reconnection and recovery

If Sampi-Input is unavailable at startup, the project still opens. You can
play the pads while Sampi retries the selected app or Bluetooth input in
the background. **IN RETRY** on the Pirate LCD means recording from that
source is unavailable. Sampi keeps your input choice. In the terminal,
press **O**, select **Source** and press **Enter** to retry manually.

- Run **`sampi --startup`** once or choose **Hardware → External hardware → Display options → Opening screen → startup** for every session. Use **Continue to pads**, **Device checks**, **Retry audio**, **All settings** or **Restart Sampi**. Reopen this screen from the panel under **Settings → All settings → System → Startup & recovery**. Retrying targets missing streams. Save any project edits before restarting.
- In headless mode, when **Audio offline** appears, press **Navigate Right**
  on the numpad to open the menu at **Settings**. Press Right again and go
  to **Audio → Output → Audio output** to choose a different device.
  Automatic retries continue while you edit. A reconnected card leaves the
  menu where you were. On the active strip, Right still browses controls.
- On the terminal or desktop a missing audio device or failed driver opens recovery automatically. Headless MIDI sessions keep playing without waiting for input. A configured display and controller can use **`sampi --headless --startup`**.
- If startup fails before the grid, open **`sampi --recovery`** from a terminal. You can choose another ZIP from `~/Sampi`, repair preferences with sampi-config, retry, or start a temporary safe session. Opening the recovery menu leaves a running sampler alone until you choose to launch.
- **`sampi --safemode`** runs the [screen-free audio diagnostic](#diagnose-audio-without-displays) with your normal project and MIDI/HID controls.
- **`sampi --safe-mode`** starts an empty temporary project with automatic audio, default MIDI assignments and no optional hardware. It skips the normal project, monitoring and controller settings. Quit and run `sampi` normally to return to the saved setup.

**Settings → All settings → System → Connections** on the standalone display shows audio, MIDI,
Bluetooth audio and keypad status. Use the adjustment keys to cycle.
Sampi probes keypad descriptors and reconnects stale MIDI ports. MIDI devices
that send Active Sensing can be reopened after three seconds of silence.
Controllers without heartbeat messages can sit idle indefinitely.

Console autostart also uses safe mode after two consecutive failed starts
within two minutes. It clears the failure count on the first successful draw.
Safe mode ignores the normal project and hardware defaults for that launch.

When a new revision fails setup, the updater attempts to restore the prior
checkout and rerun its setup. An already running headless service must stay
active with the same process ID through an eight-second startup check.
A failed check also triggers rollback. Local changes block automatic rollback.
Review the error before retrying. System package and firmware changes are
outside the source rollback.


In **sampi-config → Connectivity → Bluetooth devices**, select a trusted audio source and
choose **Auto-connect audio**. Sampi tries the saved device while Bluetooth
input is enabled and no audio source is available. O shows routing status.
Disconnect or forget the saved peer here to stop automatic reconnection.

**W → V** exports recent output underruns with trigger, pad and reverb
information. Enable **Advanced settings → Audio engine → Save audio report**
to capture reports automatically, at most once per minute for underruns.

Run `sampi-update --rollback --check` to preview the previous revision and
`sampi-update --rollback` to restore it and rerun setup from a clean checkout.
The updater checks Git objects and syncs data before setup. Rerun the same
update after interrupted setup. Rollback restores source code only and needs
an intact Git repository. Older releases ignore new project fields and may drop
them when saving.

### Development build and recovery

Use `sampi --version` and `sampi --simulate` for a hardware-free check.
For custom input on a Mac with NumPy, run `python3 simulation.py r 1 r 1 right up`.
The simulator prints LCD lines and audio peaks. It uses synthetic input.

To open the terminal strip list, press **?**, type **strip** and press **Right**.
Use **F** to pin a setting for the session and **\*** to visit pinned items.

**Tab → Edit pad → Pad tools → Edit history** lists the recent edits in order. **Undo latest**
and **Redo latest** work across audio takes, pad edits, trimming, mix
parameters, saved mute groups, effects, tempo and the sequencer. They can
also be assigned to controller buttons or found with **?**. A copy to the
clipboard leaves the project alone. Undo the paste or the copy to another pad.
A move or a multi-pad chop is one edit. Repeated changes to the same knob
within half a second count as one adjustment.

Grid **U** and Edit pad → Pad tools → Edit history → Redo latest keep working on the project and samples. In the
sequencer, **U** and **Ctrl+Y** affect its own history. There are up to
32 changes in each history. Older audio snapshots share a 16 MiB budget.
Loading another project clears history. Device configuration, sample locks,
temporary performance switches and files exported to disk stay untouched.
Finish recording and unlock affected pads before undoing.

The W screen counts digital silence with active voices. Muting and silent
samples can also cause this. Interrupted performance WAVs are repaired when
the next performance recording begins. The last unflushed frames can be lost.

### Back up and move your library

Close Sampi before backing up or restoring. Preview what will travel.

```bash
sampi-backup --dry-run
sampi-backup --dry-run --include-project-folder
```

The summary lists projects, templates, WAVs, matched favorites and omitted
external projects. The standard backup includes `~/Sampi`, preferences, external
library WAVs and the configured external project or, if unset, the last project.
Choose a new ZIP filename outside those folders.

```bash
sampi-backup --include-project-folder ~/sampi.zip
```

The flag includes neighboring Sampi projects and their **Templates** folder.
Without it, an interactive backup asks before including those files.
Noninteractive backups omit them by default. To restore an archive you made,
run `sampi-backup --restore ~/sampi.zip` and confirm. Existing data moves to
dated sibling directories. External content restores under
`~/Sampi/restored-…`, and included project paths and favorites follow the move.
The operating system manages Bluetooth pairing separately.

### Git recovery

An update can restore empty loose Git objects that are still available
on origin. The repair preserves the empty files for inspection. Local-only
objects and damaged references can still require manual recovery.

### Raspberry Pi image

From a clean checkout with a local development branch, run
`bash pi-image/build.sh base.img sampi.img` with a verified Raspberry Pi OS
Lite 64-bit Trixie image, Git, Python 3 and debugfs from e2fsprogs.
Flash the resulting image with Raspberry Pi Imager using a custom image.
Set your account and network during provisioning. Log in as the first user
and accept the Sampi install prompt. The source ships on the image. Internet
and sudo are needed for packages. Run sampi-config before starting sampi.

### Adafruit Speaker Bonnet

Use this option for the [Adafruit I²S 3W Stereo Speaker Bonnet, product 3346](https://www.adafruit.com/product/3346).
Follow [Adafruit’s wiring guide](https://learn.adafruit.com/adafruit-speaker-bonnet-for-raspberry-pi?view=all)
with the Pi powered off. Connect one speaker per channel. Sampi keeps the
left and right channels separate. Use one I²S audio driver at a time.

1. Close Sampi. In `sampi-config` choose **Hardware → External hardware →
   Speaker / DAC → Adafruit Speaker Bonnet**, press **S** and accept installation. Reboot if
   requested. Alternatively, preview and install from the checkout.
   If you removed a Pirate Audio HAT, add `--no-pirate-audio` to disable its LCD
   and buttons. Leave that flag out to keep the current display settings.

   ```bash
   cd ~/bgw-sampi
   bash setup-pi.sh --adafruit-bonnet --plan
   bash setup-pi.sh --adafruit-bonnet
   sampi-volume 15
   sudo reboot
   ```

2. After reboot, close any running sampler before testing the audio device.
   The check plays a short quiet tone on the left, then the right. It works
   without a microphone.

   ```bash
   aplay -l
   sampi-demo --stereo-test
   sampi
   ```

3. Look for **MAX98357A** and two output channels in **Audio → Audio status**.
   Use `sampi-volume` or Sampi’s master volume if there is no ALSA volume mixer.
   Use `sampi --play-only` for a session without input. A USB microphone,
   Sampi-Input and Bluetooth audio can still be selected independently.

The installer backs up `/boot/firmware/config.txt` before a change and prints
the backup path. It installs `dtoverlay=max98357a,no-sdmode` using the
[Pi driver option](https://github.com/raspberrypi/linux/blob/rpi-6.18.y/arch/arm/boot/dts/overlays/max98357a-overlay.dts)
that leaves GPIO 4 free. Keep GPIO 18–21 available for Pi I²S. Setup respects an
existing MAX98357A or [Adafruit i2samp](https://github.com/adafruit/Raspberry-Pi-Installer-Scripts/blob/main/i2samp.py)
VoiceHAT driver. Sampi also checks the active driver for a reserved shutdown
pin when validating buttons, LEDs and encoders. Setup leaves the system ALSA
configuration, HDMI, Bluetooth routing and SPI display overlay alone.

You can also run `sampi-audio adafruit-bonnet`. Accept any required setup
and reboot when requested. With the driver already loaded, relaunch Sampi.
To use the Bonnet, set **Audio → Output → Audio output** to **Default**.
Sampi looks for one matching stereo hardware output. A named USB output
keeps playing through USB.

**Changing boards?** Explicit setup switches only an intact DAC block that
Sampi added. For a custom or conflicting driver, inspect the active
`dtoverlay` entries before retrying. To switch back to Pirate Audio,
run `sampi-audio pirate-dac`, accept setup and reboot when requested.
To remove Sampi’s Bonnet overlay, remove only the marked Bonnet entry
and reboot. Use the printed backup to check the original lines.

### Keep the Pirate display and mute its speaker

When the Adafruit Bonnet and Pirate Audio Speaker share I²S, both amplifiers
can hear the same signal. Sampi holds the [Pirate amplifier enable](https://shop.pimoroni.com/products/pirate-audio-mini-speaker)
on BCM 25 low while the Bonnet plays. The LCD, backlight, buttons and
Bonnet stereo channels keep working. No wire or setting on GPIO 4 changes.

1. Keep **Hardware → External hardware → LCD display → Pirate Audio Speaker LCD**
   enabled. Select **Adafruit Speaker Bonnet** in **Speaker / DAC** and
   **Default** in **Audio → Output → Audio output**. A named USB or HDMI
   output still takes priority and keeps the Pirate speaker muted.
2. With the Bonnet already selected, run **Hardware → External hardware →
   Speaker setup** or `sampi-audio adafruit-bonnet` once. Review the
   preview. Accepting backs up the firmware file before adding a tagged
   `gpio=25=op,dl` block. An ordinary Sampi update leaves the file alone.
   Save your project and reboot the Pi when prompted.
3. Check **Audio status** for **Pirate amp Muted** on the LCD or
   **Pirate speaker (GPIO 25)** in the terminal. `sampi-audio` shows the
   saved setup. On the Pi, `pinctrl get 25` should show `lo` during Bonnet
   playback. If Sampi reports a conflict, check custom boot entries and
   GPIO assignments. Sampi leaves a busy line with its owner and waits
   before opening a potentially shared output.

The normal sampler and speaker tests request GPIO 25 low before opening
audio. Only a recognized Pirate HiFiBerry DAC output turns it on. Losing
the output mutes it again. Playing or releasing a note never toggles the
pin. To switch the driver back, run `sampi-audio pirate-dac`, review the
change and reboot if requested. A stock Bonnet can still play along with
the Pirate speaker because both receive the same I²S signal.

The [Pi firmware GPIO rule](https://www.raspberrypi.com/documentation/computers/config_txt.html#gpio)
applies partway through boot. It cannot silence the very first power-on
transient. For pops during use, check output underflows in **W**. If the
count increases, save your project and compare the normal block size with
`sampi --block 512` on a separate launch. This leaves your saved size alone.

### Pirate Audio Speaker DAC

The [Pimoroni Speaker HAT](https://shop.pimoroni.com/products/pirate-audio-mini-speaker)
has a mono MAX98357A amplifier. Enable the speaker independently of the display,
buttons and OLED. Choose **Hardware → External hardware → Speaker / DAC → Pirate Speaker HAT**
in `sampi-config` and save. Alternatively close Sampi and run the following
commands from the checkout on the Pi.

```bash
bash setup-pi.sh --pirate-dac
sudo reboot
```

The installer sets **Speaker / DAC** to `pirate-dac` and backs up the firmware config
before adding missing `dtoverlay=hifiberry-dac` and `gpio=25=op,dh` lines.
Reserve GPIO 18–21 and 25. Check for other I²S boards before installing.
After reboot, check `aplay -l` for HiFiBerry DAC, start at low volume with
`sampi-volume 15`, then run `sampi-demo`. For playback without a mic use
`sampi --play-only`.

To use the Pirate speaker, set **Audio → Output → Audio output** to
**Default**. With **Pirate Speaker HAT** enabled, Sampi mixes both channels
to mono on its two-channel I²S bus. Choosing USB by name bypasses that mix.
Input selection, Bluetooth capture and saved recordings are unchanged.

Use `sampi-audio auto` to resume automatic device selection for unassigned
outputs. Choosing Auto leaves the hardware enabled. To free the pins, remove only the DAC lines added under
the Sampi Pirate Audio Speaker DAC comment in `/boot/firmware/config.txt`
and reboot. Keep the separate SPI display overlay if using the LCD.

### Pirate Audio Speaker LCD and SSD1306 OLED

**Hardware → External hardware → LCD display → LCD view** defaults to **matrix**. Choose **text**
for a two-line home screen. The Pirate Audio LCD and OLED show the active
control or recording strip alongside the grid, including in headless mode.

**Only seeing S A M P I and a value?** Press **A+B** (Next page) on the
Pirate Audio HAT to return to Pads. For a single launch, run
`sampi --lcd-view matrix`. To keep the grid after a restart, save **matrix**
in **sampi-config → Hardware → External hardware → LCD display → LCD view**. In **Hardware →
External hardware → Screen pages**, keep **Pads** enabled and choose it as
the default page.

Play a pad to dismiss the control strip preview immediately. Otherwise it
closes after 1.5 seconds. With **Follow activity** on and **Page lock** off,
a pad hit shows the grid temporarily even from the text home screen.

The pad layout, page, first corner and pad states follow the RGB matrix.
Set **Hardware → External hardware → RGB matrix → RGB mode** even without the physical LED board.
Recording temporarily shows the level meter. Trim, beat and sequencer views
use the same 8×8 pattern as the LEDs. LED brightness and wiring rotation
only apply to the physical matrix.

The colour LCD uses the saved pad colours. On the OLED, loaded pads are filled
and the selected pad is underlined. On the CrowPi2 16×2 display, pad states
read left to right, top row first. The symbols are `-` empty, `+` loaded,
`>` playing, `L` looping, `Q` queued, `M` muted and `S` solo.

The [Pirate Audio Speaker](https://pinout.xyz/pinout/pirate_audio_speaker)
uses a 240×240 ST7789 on SPI0 CE1. A separate 128×64 SSD1306 uses I²C bus 1.
Pirate Audio also enables its four buttons. Speaker DAC routing is unchanged.
Explicit Pirate Audio setup backs up the Pi boot config before adding
`dtoverlay=spi0-2cs,no_miso` to release GPIO 9. This disables SPI0 readback.
When removing the display, disable it and enable the CrowPi2 joystick or
button matrix in `sampi-config`. Saving offers to restore SPI readback if the
overlay block belongs to Sampi. Reboot to apply it.

1. In `sampi-config` turn on your screen under **Hardware → External hardware → LCD display** and
   press **S**. Alternatively use the installer below. Omit either flag
   if you only have one display. Disable CrowPi2 joystick and button matrix
   before enabling Pirate Audio because they share SPI pins.

   ```bash
   bash setup-pi.sh --pirate-audio --oled
   ```

2. Reboot when asked. In **sampi-config → Hardware → External hardware → LCD display**
   select the OLED address (default 0x3c, alternative 0x3d). Leave CrowPi2 LCD
   off unless that separate display is installed.
3. With Sampi stopped, test the installed screens for five seconds. Use only
   the flags for connected screens. Append `--oled-address 0x3d` if needed.

   ```bash
   .venv/bin/python graphic_display.py --pirate-audio --oled
   ```

4. Run `sampi` or `sampi --headless`. To bypass both displays for one session,
   use `sampi --no-pirate-audio --no-oled`.

Sampi draws the Pirate Audio screen in a separate process so a pad redraw
can run while the audio engine is playing. This starts automatically with
the screen. No new packages, audio buffer changes or SPI changes are needed.
If the display fails, Sampi reports the error and keeps audio running.

### Standalone screens and Pirate Audio buttons

Enable your display in **sampi-config → Hardware → External hardware → LCD display** and run
`sampi --headless` or `sampi`. Release all buttons once after startup.

On the Pirate LCD, the two small marks on a pad show which sides have
audio. Left is **A**, right is **B**. The filled letter badges below the
grid show which sides you are editing. Open **Layer balance** to compare
the two waveforms. In a menu, **EDIT** means Up and Down change a value.
The bottom row shows which button finishes the edit.
See the [nine-screen walkthrough](UI_GUIDE.md#performing-with-the-pirate-lcd).
The physical HAT button names below refer to the default button mappings.

| Gesture | Action |
| --- | --- |
| A / B | Previous / next control |
| X / Y | Increase / decrease. Hold to repeat |
| Hold B | Open the menu |
| Double A / B | Previous / next screen |
| Double X / Y | Toggle loop / monitoring |
| A+B | Next screen |
| A+X / A+Y | Play / record |
| X+Y | Stop |
| B+X / B+Y | Copy / paste pad |

In **sampi-config → Hardware → Buttons and GPIO → Pirate mappings**, turn **Enable double tap**
off to process each single tap on release without waiting for another tap.
Your double-tap assignments are retained. **Hardware → External hardware → LCD display
→ Pirate rotation** rotates directional actions and menu navigation with the LCD.
The table uses the default 90° orientation. Hold B and chords stay on the
labeled buttons. Save and restart Sampi to apply changes.

Press chord buttons together. In the menu use **X/Y** to move, **B** to
open or confirm and **A** to go back. In the TUI use **Ctrl+G** and the
arrow keys. MIDI uses Screen menu CC 68 by default and the mapped arrows.

For a take with just the HAT, choose **Edit pad → Pad tools → Pad sound → Selected pad**,
then choose
**Record → Take options → Take on pad** and confirm. Press **A+Y** to finish.
With an external controller, hold **A+Y** and trigger the target pad.
In **Edit pad → Trim & loop → Wave editor**, B cycles fields, X/Y adjust and A exits.
Use Fine for single frames and Snap for zero crossings during coarse edits.

Under **Hardware → External hardware → Screen pages**, order Pads, Waveform, Mixer, Sequence,
Recording and Dashboard by rank. Zero hides a page. Keep the default page enabled.
Default page, Page lock, Follow activity and brightness take effect as you
save them. To turn the page temporarily, add **Screen page** to **Shortcuts**.

Under **Hardware → External hardware → Display options → Font size**, choose
**Large** (default) or **Compact** (original size) for the Pirate LCD,
OLED and desktop. Changes made inside Sampi apply immediately and stay
saved across projects. [Compare the two sizes](UI_GUIDE.md#change-the-font-size).

Choose **Hardware → External hardware → Display options → Screen accent** for Mint, Amber, White
or Pink. Saving inside Sampi updates the Pirate display, desktop and
Studio terminal theme together. Studio uses the closest available
256-color accents. Custom pad colors, warnings and monochrome displays
keep their own appearance.

Lock the page to prevent automatic switching. Set dimming and sleep in
**Hardware → External hardware → Display power**. To rotate the LCD,
open **LCD display** in the same menu.

For older boards choose
**Hardware → Buttons and GPIO → Pirate mappings → Pirate buttons → legacy** (Y on GPIO 20 instead
of 24) or pass `--pirate-buttons legacy`. Use `--pirate-buttons off` for display only.
With Sampi stopped, run `.venv/bin/python pirate_buttons.py` to check presses
(add `--legacy` for older boards). Ctrl+C exits.

### Standalone tools

Hold **B** on the Pirate Audio HAT or press **Ctrl+G** in the TUI.
Use **X/Y** to move, **B** to open or apply and **A** to go back.
When adjusting a field, **X/Y** change the value and **B** resumes navigation.

- **Edit pad → Load sound → Sample library** opens the configured WAV library for the current
  pad. Save exports the trimmed region with a timestamp. Choose a file to
  preview, load or star it. **Filter files** shows favorites or a category.
  Load replaces the selected unlocked sound immediately. Back stops the preview.
- **Edit pad → Trim & loop → Wave editor → Hear join** previews the loop boundary with **X**.
  **Y** stops the preview. **Edit pad → Playback → Mute & solo → Mute groups** recalls or stores a mix.
- **Project → Open project** lists ZIP projects beside the current project. Preview
  plays up to two seconds from the first nonempty pad at the current sample
  rate. Under **Save / Save as**, **Save a copy** and **Templates** make independent
  copies. **Import / export → Import USB WAVs** reads 16, 19, 25, 32 or 37 numbered WAVs from a mounted
  drive into a new project. Save the current project before importing.
  Opening another project prompts you about unsaved changes.
  After a successful load the menu closes and the graphic display returns
  to **Pads**. Page lock, hidden pages and text view still apply.
- **Edit pad → Pad tools → Tools & slices → Slice to pads** divides the trimmed region into 2–15 equal
  parts. Set the first destination and use Listen to audition each part.
  Write requires consecutive empty, unlocked pads. The original stays in
  place. One **U** in the main TUI undoes the entire split.
- **Sequencer → Steps & patterns** opens one bar of the current pad. **B** toggles a hit.
  Continue below the 16 hits for tempo, click, sync, overdub, **Length**,
  **Page**, undo, pad and pattern. Press **X** twice from the first row
  to reach Start or Stop.
- **Settings → Shortcuts → Bluetooth devices** shows paired devices with the last two address
  bytes. Reconnect audio requests A2DP. Disconnect and Forget affect the
  whole device, including MIDI, and require confirmation. Leaving a running
  Bluetooth operation does not cancel it.
- **Settings → All settings → Interface → Pad layout** sets the layout and first pad corner.
  **Loaded pad colors** sets each pad’s colour. These changes save automatically.
  Loaded-pad colours are shared by the RGB matrix, colour LCD
  and TUI. Terminal colours depend on the terminal palette. The monochrome
  OLED shares the grid layout.

### Fixed terminal resolution over SSH

In `sampi-config` choose **Interface → Terminal size → Terminal resolution**.
Select **80x24**, **60x20**, **100x32**, **120x40**, or **custom** and save with
**S**. Custom dimensions use character columns and rows. You can also change
the size from the running sampler's settings. **auto** follows the terminal
size and is the default.

A fixed layout stays centred on larger screens. If the SSH window is smaller,
Sampi clips the layout and displays a size warning. Press **Ctrl+L** on the
main screen to fit temporarily. Press it again to restore the saved dimensions.
This setting doesn't change the SSH client's font size or keep sessions alive.

### Starter projects

Run `sampi-kit` and choose a project from **Projects**. This optional command adds
three projects at your configured rate and 48 individual WAVs to your library.
It skips existing files and leaves your startup project alone.

* **Pocket Orchestra** — 16 one-shots. Play pad 3 to cut the open hat on pad 4.
* **Tape Cuts** — 96 BPM. All 16 pads use Gate. Hold a pad to play and
  release it to stop. Try pads 1, 5, 9 and 13 together. Switch breaks
  with 1–4 or bass lines with 9–12. Pads 5–8 and 13–16 layer freely.
* **Slow Glass** — 64 BPM. These pads are one-shots. Start with 1 and 6,
  then bring in 13 for a reverse swell.

Loop starts off on every kit. Enable Loop to repeat a four-beat sample at its original pitch.
Enable Sync for beat-aligned starts. Loading a WAV individually gives you the
audio only. Open the project for tempo and choke groups.
New Tape Cuts and Slow Glass projects use a 2 ms attack and 3 ms release to
soften sample edges. These settings live in the project. Running `sampi-kit`
again preserves existing projects and WAVs.

Already have Tape Cuts? Run `sampi-kit --copy "Tape Cuts"` and open the
printed project name in **Projects**. With an existing `Tape Cuts.zip` it creates
`Tape Cuts 2.zip` or the next available number. Your edited project stays intact.
See [sound sources and CC0 credits](starter/README.md).

### Guided numpad navigation

Under **sampi-config → MIDI & Controllers → USB HID → Shared keymap**, press **G** in
**Performance keys** to learn four keys for both the strip and the menus.
Cancel at any step to keep the current bindings. Review your four keys,
choose **Apply** and press **S** to save.

| Assign in this order | On the strip | Inside a menu |
|---|---|---|
| Navigate Left | Previous setting | Back |
| Navigate Right | Next setting | Open or confirm |
| Navigate Up | Increase | Move up or increase |
| Navigate Down | Decrease | Move down or decrease |

A keypad without arrow keys needs these four assignments. For example,
assign `/`, `*`, `+` and `-` in that order to keep all nine pad
digits. Hold **0** for the menu if it still has the Switch page action.

### Finding your way around

The main grid shows the current project and whether it has unsaved edits. Use the
control strip to change the selected pad. The strip shows adjacent settings when
there is room. Open the menu for general settings, projects and configuration.

In **sampi-config**, select **System → Overview** to review the configured project,
input, output, MIDI, numpad and displays. In Sampi, use **Settings → All settings → System →
Connections** for current devices and version. **Settings → All settings → MIDI & Controllers
→ MIDI activity** shows the most recent note, channel, source and first pad note.
Use **Settings → Audio → Audio status** to browse the rate, input, monitoring,
latency and input/output loss counts.

A project contains its pad assignments and settings. The sample library contains
individual WAV files. Choose their locations under **Storage**. Save project edits
before quitting. Press **E** on an empty pad to record, load from the library,
import a WAV or paste from the clipboard when available.

In **Audio setup**, choose **Getting started** for a short checklist of audio,
controller, display and sampler controls. The checklist can be reopened and
makes no changes. In the project picker, **S** saves the current project before you
open or create another one.

In the project picker, **A** saves the current project under a new name and makes it
the active project. Existing files are never overwritten by Save As.

For a guided setup, open **sampi-config → Audio → Audio setup → Guided first
setup**. Review audio, numpad, MIDI and display choices. Choose **Apply choices**
and press **S** in configuration to save. Cancelling discards staged settings.
Bluetooth pairing and starter sounds you install take effect immediately
and remain after cancellation. Install display drivers and configure the
hardware wiring with the installer before enabling a physical display.

When opening or creating a project with unsaved edits, Sampi offers **Save and
open**, **Discard and open**, or **Cancel**. Finish recording first. If the
current project changes after the confirmation, Sampi asks you to review it again.

In the warning monitor, use **Up/Down**, **Page Up/Page Down**, or **Home/End**
to reach the full report on a shorter terminal. Playing and recording continue.
When opening another project on the standalone display, unsaved edits offer Cancel,
Save and open, and Discard and open, just as in the terminal.

On the standalone recording page, **Hold pad** starts a held take and **Tap
pad** starts a latched take. The page shows the input and monitoring state as
space permits, then indicates how to stop an active take.

For a concise walkthrough of the grid, recording, projects, numpad and diagnostics,
see [the interface guide](UI_GUIDE.md).
