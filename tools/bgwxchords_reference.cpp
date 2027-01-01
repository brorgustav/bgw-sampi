// Optional developer check against a local bgwxmidichords checkout.
// The sampler never builds or loads this executable.
#include <algorithm>
#include <cstdio>
#include <cstring>
#include "bgwxmidichords.h"

static bool active[128];
static unsigned attacksByPitch[128];
static void on(uint8_t, uint8_t pitch, uint8_t) {
    active[pitch] = true;
    ++attacksByPitch[pitch];
}
static void off(uint8_t, uint8_t pitch, uint8_t) { active[pitch] = false; }

static bool init(MidiChords& chords, int preset) {
    if (!configureBgwMidiChords(chords, false)) return false;
    chords.setHandleNoteOn(on);
    chords.setHandleNoteOff(off);
    chords.timingMode = chordTimingOff;
    chords.setScaleKeysMonophonic(false);
    std::fill(active, active+128, false);
    return chords.setPerformancePreset(static_cast<ChordPerformancePreset>(preset));
}

static void pitches() {
    for (int i = 0; i < 128; ++i) if (active[i]) std::printf("%d ", i);
    std::puts("");
}

static int buttons(bool compareAttacks) {
    int event, a, b;
    MidiChords chords;
    uint32_t ms = 100;
    while (std::scanf("%d%d%d", &event, &a, &b) == 3) {
        std::fill(attacksByPitch, attacksByPitch+128, 0);
        if (event == 0) {
            if (!init(chords, a) || !chords.setKorgMelodyTranspose(0)) return 1;
            if (compareAttacks) {
                int style, chord, up, held, remove, repeat, drop;
                if (std::scanf("%d%d%d%d%d%d%d", &style, &chord, &up, &held,
                              &remove, &repeat, &drop) != 7) return 2;
                // Explicit release modes use the independent API. CC Gate's
                // factory preset hardwires "last button up" on all releases.
                chords.applyPlayStylePreset(a ? ccTriggerPlay : freePlay);
                chords.releaseMode = static_cast<ChordReleaseMode>(b);
                auto& controls = chords.behavior;
                controls.extensionTriggersSilentRoots = a != 0;  // Match the five preset defaults.
                controls.chordButtons = static_cast<ChordButtonBehavior>(style);
                if (style == triggerUnchordedRoots) {
                    controls.defaultChordEnabled = controls.rememberLastChord = false;
                }
                controls.chordRetrigger = chord;
                controls.extensionRetrigger = up;
                controls.extensionRetriggerWithChordHeld = held;
                controls.extensionReleaseRemoves = remove;
                controls.repeatChordStops = repeat;
                controls.repeatExtensionRemoves = drop;
            }
        } else if (event == 1) {
            if (b) chords.sendNoteOn(a, b, 1);
            else chords.sendNoteOff(a, 0, 1);
        } else {
            chords.sendControlChange(a, b, 1);
        }
        ms += 200;  // Let the hardware CC release debounce expire.
        chords.service(ms);
        if (compareAttacks) {
            for (int p = 0; p < 128; ++p)
                for (unsigned count = 0; count < attacksByPitch[p]; ++count) std::printf("%d ", p);
            std::printf("-1 ");
        }
        pitches();
    }
    return 0;
}

static int elapsed;
static void stamp(uint8_t, uint8_t, uint8_t) { std::printf("%d ", elapsed); }

static int attacks() {
    int human, roll, variation, base, bass;
    while (std::scanf("%d%d%d%d%d", &human, &roll, &variation, &base, &bass) == 5) {
        MidiChords chords;
        if (!init(chords, 4)) return 1;
        chords.setHandleNoteOn(stamp);
        chords.bassNoteEnabled = bass;
        chords.timingMode = human ? chordTimingHumanize : chordTimingRoll;
        chords.timingStepMs = roll;
        chords.humanizeAmountMs = variation;
        chords.humanizeBasePercent = base;
        elapsed = 0;
        chords.service(0);
        if (!chords.sendNoteOn(61, 100, 1)) return 2;
        for (; elapsed < 600; ++elapsed) chords.service(elapsed);
        std::puts("");
    }
    return 0;
}

int main(int argc, char** argv) {
    if (argc == 2 && std::strcmp(argv[1], "timing") == 0) return attacks();
    if (argc == 2 && std::strcmp(argv[1], "buttons") == 0) return buttons(false);
    if (argc == 2 && std::strcmp(argv[1], "advanced") == 0) return buttons(true);
    if (argc != 1) return 2;
    int preset, tonic, scale, shape, extensions, voicing, inversion, bass, doubled, melody, input;
    while (std::scanf("%d%d%d%d%d%d%d%d%d%d%d", &preset, &tonic, &scale, &shape,
           &extensions, &voicing, &inversion, &bass, &doubled, &melody, &input) == 11) {
        MidiChords chords;
        if (!init(chords, preset)) return 1;
        chords.bassNoteEnabled = bass;
        chords.strumTwoOctavesEnabled = doubled;
        if (!chords.setMusicalKey(tonic, static_cast<ChordScale>(scale))
                || !chords.setChord(static_cast<ChordType>(shape))
                || !chords.setKorgMelodyTranspose(melody)
                || !chords.setVoicing(MIDI_CHORDS_NEUTRAL_VOICING + voicing)
                || !chords.setInversion(inversion)) return 2;
        for (int i = 0; i < 4; ++i)
            if (!chords.setExtension(static_cast<ChordExtension>(1<<i), extensions & (1<<i))) return 3;
        if (!chords.sendNoteOn(input, 100, 1)) return 4;
        pitches();
        if (!chords.sendNoteOff(input, 0, 1)) return 5;
        for (bool held : active) if (held) return 6;
    }
    return 0;
}
