# Application icon artwork

The private preliminary build uses a pinned registry of 23 original, independently drawn visual cues (13 Android and 10 iOS): 22 refreshed SVGs from the supplied `PUMA-App-Icons` pack (12 Android and 10 iOS) plus the preserved `puma-app-v2-whatsapp-business.svg` cue. No vendor artwork or fonts are embedded. These are not publisher artwork, endorsements, legal clearance or a promise the app can run here. Only the original SVGs, previous original Settings gear and registry are admitted (LF line endings pinned via `.gitattributes`). Unknown applications retain a labelled fallback. Historical publisher PNGs described below are neither served nor included in the archive.

> **Explicit `EUPL-1.2` Exclusion & Unresolved Redistribution Rights:** The third-party application and platform icons in this directory (`33` third-party PNG files out of `34` total PNGs, excluding `android_settings.png`, historically catalogued for the alpha release) are retained in `0.1.0-alpha.0` solely for usability and application identification. They are **explicitly excluded from the PUMA Canvas `EUPL-1.2` licensing grant**. Copyright, trademark, and design rights remain exclusively with their respective owners. Inclusion does **not** imply endorsement by or affiliation with any publisher. **Redistribution permission is NOT established — attribution in this notice identifies provenance and rights holders, and does not constitute permission to redistribute.** Downstream redistributors must verify publisher trademark/artwork terms or remove third-party PNGs (Canvas automatically falls back to built-in monogram badges when an icon file is absent).
>
> `android_settings.png` (`SHA-256: 962556b28ad841768be3a61809fa17d1b29da360077d5d114d963a7f66b20897`) is locally drawn generic gear artwork licensed under `EUPL-1.2` alongside PUMA Canvas.

Local copies of publisher artwork (Google Play listings, Wikimedia Commons for Google Play) plus one original generic gear for Android Settings. Trademarks and copyright remain with their owners. Redistribution permission is NOT established. The current registry describes the original symbols only.

`PUMA_Local_Icons_Partial.zip` was reviewed and not installed over these files. That pack is 13 monochrome Font Awesome brand symbols plus the same generic Settings gear, and it marks eight applications as missing. Its readme describes those symbols as a temporary fallback, not official launcher artwork. The files in this folder are the publisher images already produced by `PUMA_Icon_Source_Pack` `build_icons.py` (Android Settings remains the original generic gear, not an OEM icon). Font Awesome licensing does not apply to this folder because those symbols are not used.

## iOS inventory and platform marks

Downloaded by `PUMA_Canvas_iOS_Icon_Downloader` and stored here as 128px PNGs. The SVG marks were rasterized locally from the downloaded files. Android package entries above are unchanged. The iOS WhatsApp and Telegram bundle ids (`net.whatsapp.WhatsApp`, `ph.telegra.Telegraph`) reuse the existing local publisher files `whatsapp.png` and `telegram.png`.

Artwork belongs to the respective owners. This folder does not grant redistribution permission. Check publisher trademark and artwork terms before any public release.

| Mark | Source |
| --- | --- |
| Safari, Apple Maps, Calendar, Contacts, Reminders, Messages, Settings | Apple Apps page, https://www.apple.com/apps/ . Apple intellectual property guidelines: https://www.apple.com/legal/intellectual-property/guidelinesfor3rdparties.html |
| App Store | https://commons.wikimedia.org/wiki/File:App_Store_logo.svg |
| Android platform mark | Android robot (2019–2023), https://commons.wikimedia.org/wiki/File:Android_robot_head.svg . Reproduced from work created and shared by Google and used according to terms described in the Creative Commons 3.0 Attribution License. Verify the Wikimedia source page conditions for the selected asset. |
| iOS platform mark | https://commons.wikimedia.org/wiki/File:Apple_logo_black.svg |
| WhatsApp (iOS bundle) | Reuses the local WhatsApp publisher image already stored for `com.whatsapp` |
| Telegram (iOS bundle) | Reuses the local Telegram publisher image already stored for `org.telegram.messenger` |
| Telegram Web (Android direct install) | Reuses `telegram.png` for `org.telegram.messenger.web` with the same rights status and a separate package entry |

Current original-symbol SHA-256 values are in `registry.json`.
Apple icon scale values compensate for transparent padding in the original
PNG files. The stored artwork and its hashes are unchanged.

Canvas's inline browser, conversation, directions, files and camera pictograms in `ui/icons.js` are original generic shapes, licensed under EUPL-1.2. They are not publisher logos. Labelled apps retain their own names; the pictogram identifies purpose only.
