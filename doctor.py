"""Read-only hardware and audio status. No recording or device changes."""
import shutil
import subprocess
import hardware
from performance import vitals


def throttle():
    if not shutil.which('vcgencmd'):
        return 'Throttle status unavailable'
    try:
        text = subprocess.check_output(['vcgencmd','get_throttled'], timeout=2, text=True)
        value = int(text.split('=')[-1], 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 'Throttle status unavailable'
    reasons = ['undervoltage', 'frequency capped', 'throttled', 'temperature limit']
    flags = [label+reason for shift,label in [(0,'now '),(16,'since boot ')]
             for bit,reason in enumerate(reasons) if value & (1 << (shift+bit))]
    return 'Power and thermal flags: ' + (', '.join(flags) or 'clear')


def main():
    import audio_settings
    print(hardware.model(), vitals())
    print(throttle())
    import speaker_boot
    profile = audio_settings.read('audio', 'auto')
    print(audio_settings.PRIORITY_LABEL, profile)
    output = audio_settings.read('output', '')
    print(audio_settings.OUTPUT_LABEL, audio_settings.output_label(dict(audio=profile, output=output)))
    if not output and (issue := speaker_boot.diagnose(profile)):
        print(issue.message)
    from pirate_speaker import describe
    if amp := describe(profile):
        print(amp)
    audio_settings.prepare_audio()
    try:
        import sounddevice as sd
        print(sd.query_devices())
    except Exception as exc:
        print('Audio unavailable:', exc)
    try:
        import mido
        print('MIDI:', ', '.join(mido.get_input_names()) or 'none')
    except Exception as exc:
        print('MIDI unavailable:', exc)
    import calculator
    print('Keypads:', ', '.join(calculator.devices()) or 'none visible')


if __name__ == '__main__':
    main()
