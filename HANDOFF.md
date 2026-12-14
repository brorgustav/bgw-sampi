# SamplePi handoff

The goal is standalone hold-to-record and immediate retriggering at original pitch on a CrowPi2. MIDI is optional. Pitch shifting and preset loading are out of scope. After reviewing HansEhv/SamplerBox at 115152c, we built an independent Python/PortAudio prototype to avoid rebuilding presets. See README.md for controls and deployment.

Local synthetic PCM tests passed. No Pi access yet. Next run setup-pi.sh on the Pi, verify the mic and speaker routes, test latency and check the matrix wiring before adding a matrix driver. The existing GPIO option only handles two discrete buttons. No hardware controls or boot service have been tested.
The new 16-pad mode uses --gui on Mac or --bank with MIDI on Pi. See README.md. Six synthetic tests passed including desktop controls. Live audio and real MIDI remain untested.
