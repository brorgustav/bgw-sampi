# Sampi interface guide

## Start playing

Run `sampi`. On the default grid, **1–9** play pads and **0** changes pages.
Page two uses **1–7** for pads 10–16. **F1–F12** play pads 1–12 directly.
Press **Tab** for the menu or **H** for all controls.

## Read the grid

**Interface → Display → Color theme** starts with Studio. On 256-color
terminals the blue tile follows your active pad, the high-contrast control
in the strip is the one you can change, and amber marks Record settings.
Play, loop, clip and offline indicators also use text. Simpler terminals
fall back to basic colors or monochrome. Choose classic, bright or mono
to set the look explicitly.

**Interface → Letter shortcuts** remaps the grid alphabet. Choosing a
command already assigned to a letter swaps the two. The help pages and
action search follow your bindings. Editor and menu controls stay fixed.
**Interface → Quick Settings** orders the same quick menu on the terminal
and physical screens. Set entries to zero to hide them.

The header shows the bank and save state. The last pad you play becomes the
active pad. At 80×24, loaded pads also show mode, level and pitch. The large
logo appears in the standard view at 36 rows or more when it fits.
The color display shows loaded sample names on its grid.

Use **Left/Right** to browse the control strip and **Up/Down** to adjust.
The strip switches from pad settings to recording controls when you arm a take.

| Message | What to do |
|---|---|
| INPUT OFF | Press **O** to check the source or retry the input. |
| OUTPUT OFF | Check the speaker or DAC connection. Press **W** for details. |
| Reconnecting | Check the cable while Sampi retries. |
| BANK UNSAVED | Press **K** on the grid to save the current bank. |

The compact grid fits 25×8. With extra rows it shows the selected sample's
name, length, level and pitch. During a take that space shows elapsed time
and a progress bar. When there is room for a status line, recording
prompts and temporary notices take priority over device messages. Enlarge the
terminal to at least 60×16 for the full warning report.

## Record

| Controller | Start and finish a take |
|---|---|
| Terminal or SSH | Press **R**, press the pad key on the current page, then press **R** to finish. |
| Dedicated keypad or MIDI | Tap Record, hold the destination pad, then release that pad to finish. |
| Hands-free | Tap Record twice within 400 ms, tap a pad, then press the same Record control to finish. |

For example, to record pad 10 from page one of the default grid, press
**0** to change pages, press **R**, then **1**. Press **R** to finish.

Arming alone leaves the pad intact. To cancel before choosing a pad, wait
more than 400 ms and press Record again. Press **P** to preview a finished
take and **K** to save the bank. Finish a take before changing banks.

## Banks and samples

Open Banks with G. S saves the current bank and A saves it under a new name.
Save As does not replace existing files. When opening a bank with unsaved edits,
choose Save and open, Discard and open, or Cancel. The standalone bank browser
provides the same choices.

A bank stores pad assignments and settings. The sample library stores individual
WAV files. Configure their locations under Storage. Editing an empty pad offers
recording, library loading, WAV import and available paste actions. On a
standalone empty-pad error, use X for the library or Y for Record, Paste and USB import. Choose
Storage → Install starter sounds in standalone configuration or run `sampi-kit`
to install optional starter banks and WAVs without replacing existing files.

## Settings and controllers

Run `sampi-config`, or open configuration from Sampi. The categories group audio,
sampler, MIDI and numpad, hardware, interface, storage, Bluetooth, performance,
system and advanced options. An asterisk marks unsaved changes. Actions carry
a dot, and settings that require a running sampler to restart say so when edited.
Back returns to the previous menu and its selection.

Use Audio → Audio setup → Guided first setup for audio, MIDI, numpad and display
choices, plus an optional starter-sound preview. Review the choices,
select **Apply choices** and press **S** to save. Bluetooth pairing and optional
starter-sound installation take effect immediately and persist if setup is
cancelled. Physical display
drivers and wiring are handled by the installer. In MIDI & Controllers → Numpad
→ Strip keys, press G to learn navigation keys in sequence. Isolation applies
only to the chosen dedicated device.

**Bluetooth → Bluetooth power** controls Bluetooth for the whole Pi.
Use SSH or a wired keyboard before saving **Off**. See the
[power and recovery instructions](README.md#bluetooth-power).
Bluetooth also has entries for a phone, MIDI controller, numpad and paired devices.
Use System → Overview to inspect the configured setup and open related settings.
The standalone Quick Settings menu includes input, monitoring, volume, banks,
connections and shutdown.

## Audio status

Choose Audio → Audio status in configuration for the current route, devices,
engine rate, buffer, monitoring, latency and warning counts. Press W in Sampi
for the full warning report. Use Up/Down, Page Up/Page Down or Home/End to
scroll, Z to reset counters and V to save a report. Output underflows indicate
playback gaps. Input overflows indicate missing recorded audio. On the standalone
display, System → Audio status cycles through rate, buffer, input, monitoring,
loss counts, device names and reported latency. Menu position indicators show
where you are in longer lists. Actual latency and hardware behavior depend on the Pi,
audio devices and their drivers.

The warning report also lists direct pad events that were rejected, suppressed
by mute or solo, sent to a zero-level pad, or used to stop a loop. Key Mode
voice steals are counted separately. These event totals are session-wide and
exclude sequencer-generated events. Z resets the warning measurements; it does
not reset the session event totals. None of these counters confirms that sound
reached the physical speakers.

In callback diagnostics, the deadline uses the frames actually delivered by the
audio driver. **late/wait** counts callbacks that exceeded that deadline while
the callback thread used less than 40% of the elapsed time as CPU. It indicates
waiting or descheduling, but it does not identify the cause.

## One menu across screens

Use **Ctrl+G** on the terminal grid, **Tab** or **Menu** on the desktop, or hold **B** on the Pirate Audio HAT with the default mapping. The sampler shares the selected row with the LCD and OLED. You can start on one screen and finish on another.

| Task | Keyboard | Numpad action | HAT at default rotation |
| --- | --- | --- | --- |
| Move or adjust | Up / Down | Up / Down | X / Y |
| Open or apply | Enter | OK | B |
| Go back one level | Esc or Left | Back | A |

The desktop also has four clickable controls. In the terminal, **Right** opens a category and **Enter** confirms a prompt. In the full terminal settings editor, Left/Right still change field values. Held numpad arrows scroll through the panel. Release before selecting a row.

### Change settings without SSH

1. Open the panel menu. Choose **Sampi Config → All settings**. The first entry in Sampi Config is still the appearance shortcut.
2. Choose a category and page. Use Up/Down to browse and OK to edit. For numbers, Up adds and Down subtracts. Large ranges include step sizes, presets where useful and exact digit entry. Back cancels the value. On the 16×2 display the field name is above its value.
3. For text, open a letter, digit or symbol group. OK adds the selected character. Back returns to the keyboard. Choose **Apply text** to stage your entry. For device fields you can also select a detected name.
4. Back out to **All settings → Review & save**. A star marks changes. Inspect the old and new values, then select **Save changes**. The sampler asks before applying a change or saving the current bank and restarting. Leave with unsaved edits to keep editing, review or discard them.

MIDI profiles and extra numpads are under **MIDI & Controllers**. A CC collision offers a swap. The Bluetooth power switch affects the whole Pi and can disconnect your controller. Use a wired control for this change. A permission error leaves the setting unchanged.

**System → Startup mode** applies separately after confirmation. It leaves this session running. Choose local tty1 login, a headless user service with lingering, or the normal console. Local automatic login is an OS setting. Driver installation, calibration that needs exclusive access to a device, and privileged repairs remain in the installer or local terminal. No SSH login is required.
