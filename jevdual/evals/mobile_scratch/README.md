# Footwork Scratch

These two self-contained fixture apps expose the same disposable order board. They have no accounts,
network access, payments or persistence. Each fresh launch begins with the unfiltered list and a
prefilled name. The result labels use separate identifiers so a press acknowledgment alone cannot
satisfy the verification step.

## Build

Run from `jevdual/`. Each script prints a path under a new temporary directory and stops before
installation. Use only a simulator or emulator reserved for this exercise.

```sh
# macOS, full Xcode, installed simulator SDK and a matching iOS 17+ simulator runtime
evals/mobile_scratch/ios/build.sh

# JDK 21, Android SDK platform 36, build-tools 36.0.0, zip
ANDROID_HOME="$HOME/Library/Android/sdk" evals/mobile_scratch/android/build.sh
```

Install the resulting Scratch.app or Scratch.apk on the chosen test device. The iOS binary targets
the host architecture. Each Android build uses a disposable signing key. For a signature mismatch,
choose a clean test emulator or use the previously installed build. The package on both platforms is
`org.footwork.Scratch`. Start the app with the bound launcher and follow [the session guide](../../docs/mobile.md).
Keep launcher configuration and session data outside the repository.

## Exercise

Use a fresh observation and a unique operation ID for every action. On Android prefix each control
ID below with `org.footwork.Scratch:id/`. The text is synthetic and travels through standard input.

| Stage | Action | Required postcondition |
| --- | --- | --- |
| Filter | Tap `apply_filter` | `filter_applied` appears |
| Focus on iOS | Tap `project_name` | That field becomes focused |
| Edit | Replace `project_name` with a short test name | Full field value matches exactly |
| Save | Tap `save_name` | `name_saved` appears |
| Find the list | Scroll `scroll_panel` down | Content moves up in that panel |
| Continue reading | Swipe `scroll_panel` up | A second displacement is measured |

For the last two steps use `--distance-percent 15 --expect-state moved` with the same panel as
observer. Scroll direction describes navigation, swipe direction describes finger travel.
Use `--wait-ms 10000` to allow keyboard dismissal and inertia to settle. A planned contact over an
interactive child is refused. Never rerun an uncertain send. Inspect the device and cancel the
session before recording a reviewed operation. Keep Android system UI and iOS overlay checks on.

The [development run](../../results/mobile-scratch-20261214/) reports launcher, backend, scoped
outcomes and negative cases. It does not assess visible touches or the quality of a recording.
