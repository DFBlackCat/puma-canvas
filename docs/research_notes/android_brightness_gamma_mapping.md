# Forensic Research Note: Android 15 Raw Brightness vs Displayed Percentage

- **Date:** 20 December 2026
- **Environment:** Disposable Android 15 AVD (`PUMA_Farm_Disposable_API35`, API 35, `sdk_gphone64_x86_64`, build `AE3A.240806.005`)
- **Status:** Recorded independent observation (does not block execution acceptance)

## Observation

When querying Android 15 directly alongside the Settings UI during the C4-4 live XML audit:

- `adb shell settings get system screen_brightness` reported raw value **`102`** (on the `0..255` legacy integer scale, which would be `40.0%` linearly).
- Android 15 Settings (`Display & touch` → `Brightness level`) displayed **`83%`**.

## Interpretation

Modern AOSP does not map `screen_brightness` linearly to the Settings UI slider percentage. Instead, Android applies a perceptual gamma curve (`BrightnessUtils.convertLinearToGammaFloat`) so low-luminance steps receive finer human-perceptible resolution.

## Forensic Implication

Do not directly compare raw `settings.system.screen_brightness` integers (`0..255`) with PUMA `settings.get_brightness()` slider percentages (`0..100`) using linear division (`raw / 255 * 100`). When reconciling intended vs observed brightness in ground-truth datasets, record both:

1. The PUMA action parameter and reported slider percentage (`0..100`), and
2. The raw Android `system` setting value (`screen_brightness`) alongside OS version and device model.
