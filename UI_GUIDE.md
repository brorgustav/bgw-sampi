# Sampi interface guide

## Start playing

Run `sampi`. The grid shows the current bank, its save state and its pads.
Number keys play pads, and 0 changes page when the current layout has pages.
The color display also shows loaded sample names on its pad grid. The control strip shows the selected setting and value. On a typical 80×24
terminal, loaded pads also show their playback mode, level and pitch. The large
logo appears on taller screens. Both the main and compact views flag missing
audio devices; active recording prompts take priority in the compact view. Use Left and Right to browse the strip, and Up
and Down to adjust. The last played pad is the active pad.
Press H for the complete controls and Tab for the main menu.

## Record

Press R to enter recording mode. Follow the prompt to hold a pad or double-tap
the record control for a latched take. The recording strip shows input and
monitoring settings. The standalone recording page shows the current action,
input and monitoring state. Finish the take before changing banks.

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
choices, plus an optional starter-sound preview. Bluetooth pairing and optional
starter-sound installation take effect immediately and persist if setup is cancelled. Review and stage the choices, then press S to save. Physical display
drivers and wiring are handled by the installer. In MIDI & Controllers → Numpad
→ Strip keys, press G to learn navigation keys in sequence. Isolation applies
only to the chosen dedicated device.

Bluetooth has entries for a phone, MIDI controller, numpad and paired devices.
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
