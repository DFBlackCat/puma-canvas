# Prepare a reference picture on this computer

In **Normal → Canvas tools → Prepare a test image**:

1. Choose a saved action and its registered phone. The picture stays on the computer; the phone is the intended role, not its source.
2. Enter a seed and choose **Create picture**. It creates a 48×48 reference PNG from the seed. No source photograph, file path, account, camera or gallery is read.
3. Choose the exact prepared picture and press **Check and download**. Canvas reopens the original stored bytes, verifies their length, SHA-256 and reproducible content, then packs that PNG with its reference receipt. Two pictures may share a seed, filename or even the same bytes. Canvas does not choose one by position or name.

The local receipt is scoped to the saved scenario revision, step and phone registration. If any changes, return to the correct saved step or prepare a new picture. Reusing a seed can reproduce the PNG, not another role’s receipt. The ZIP contains no private phone identifier or scenario text. It is **not** an execution report and does not say that any phone stored, sent or displayed the file.

## What cannot yet be chained on a handset

At the pinned PUMA 7.1.0 source `2692ddc896c624d12ea8f8c877948992375cb877`, Google Camera and Open Camera `take_picture` do not return an exact created item; WhatsApp `send_media`, Telegram `send_media_from_gallery`, and Slack/TeleGuard `send_picture` use gallery selections. No existing Windows Normal-approved routine creates an exact owned file and passes it to another approved action. A gallery index does not establish which bytes were selected.

An exact mobile pair still needs an owned on-device producer and consumer in the supported runtime, a receipt on the actual producing attempt and output port, same device and registration enforcement, and independent checks of the exact object before consumption. A failed or ambiguous match must stop rather than picking a likely photo. Never infer delivery from a process return. Current workstation preparation and the separate fixture in `tests/contract/F3-file-binding.md` are **not** that mobile capability.
