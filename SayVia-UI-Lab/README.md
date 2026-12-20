# SayVia interaction studio

Open [index.html](index.html) in a browser. The gallery works offline. External references need a connection. No installation, server, microphone, patient data or API key is required. These are simulated interactions with sample text. No audio plays and no appointment, clinical or pharmacy action takes place.

[Desktop](preview-1360.png) · [Phone](preview-390.png) · [Photo contact sheet](contact.jpg)

## What to try first

1. Move over the orb, change language and advance the sample conversation. Pause motion to inspect the still state.
2. In Queue ticket, call the next person three times. Only the changing information moves.
3. In Floor guide, step through the levels. The diagram is an abstract stack of floors, with imaginary directions.
4. Review a dictation correction and try the mismatched pharmacy pack. Keep clinical actions explicit.
5. Open each photo to see framing advice. Follow the 14 reference links at the bottom for design examples and component documentation.

## Where to use each idea

| Existing area | Suggested change | Interaction contract |
|---|---|---|
| frontend/src/components/landing/sayvia-landing.tsx | Keep the existing portrait and typography. Let a compact waveform become the orb on entering voice mode. | Show a static poster until entry. Preserve the main call to action while assets load. |
| frontend/src/components/voice/voice-sphere-3d.tsx | Study [orb.js](orb.js) for the luminous line effect. Use one renderer at a time. | In the app drive the visual from real idle, listening, processing and speaking states. Show visible text and microphone permission status. Provide typing and stop controls. |
| frontend/src/components/kiosk | Keep the token fixed. Animate the new position over 220 ms and announce the change once. | Use the latest server position. Show when updates are disconnected. Never animate through fictional positions. |
| Kiosk directions | Use the CSS floor stack in [studio.css](studio.css) with actual floor names. | Mark the current floor in text. Provide a step-free route when verified. Always offer written directions. |
| Doctor workspace | Keep transcript and edited draft distinct. Use short highlight changes on the reviewed phrase. | No automatic approval. Keep focus on the correction. Preserve uncertainty in text. |
| Pharmacy workspace | Compare the scanned pack and expected item side by side. | Pair color with words and icons. Hold the mismatch until corrected. Do not animate medication names or auto-dismiss errors. |

## Visual system

Use the existing Manrope headings and Inter body face with Noto Sans Gujarati and Devanagari fallbacks. The offline preview uses installed fonts. Keep the left edge of the heading, helper copy and primary control aligned. On phones stack the orb above the question. Keep medical information on steady light surfaces.

| Role | Value |
|---|---|
| Page | #eff2f5 |
| Voice stage | #09172d |
| Text | #101e32 |
| Primary action | #2157a8 |
| Signal | #77efd7 on navy |
| Surface | #ffffff |

Reuse the existing 150, 220 and 360 ms durations for touch feedback, content changes and floor movement. Keep controls at least 48 CSS pixels tall in these examples. Treat 3D as optional. Keep the orb out of transaction forms. On low-powered hardware use a static frame. The canvas limits pixel density and pauses when hidden. Before porting into React, disconnect observers, cancel animation frames and remove event listeners on unmount. Verify performance on the target kiosk and a physical phone. Test keyboard access, high zoom, long translations and screen-reader announcements.

## Photo sources

The six new images came from the Pexels image CDN. Review the [Pexels license](https://www.pexels.com/license/) before publishing. Use for visual exploration. Do not present pictured people as real hospital employees, patients or endorsers. Confirm rights for legacy images separately.

| Local photo | Source | Direction |
|---|---|---|
| [Emergency](photos/pexels-263402.jpg) | [Pexels 263402](https://www.pexels.com/photo/263402/) | Signage contrast |
| [Pharmacy](photos/pexels-3683098.jpg) | [Pexels 3683098](https://www.pexels.com/photo/3683098/) | Editorial still life |
| [Portrait](photos/pexels-5215024.jpg) | [Pexels 5215024](https://www.pexels.com/photo/5215024/) | Eye-level framing |
| [Consultation](photos/pexels-7089401.jpg) | [Pexels 7089401](https://www.pexels.com/photo/7089401/) | Staff training |
| [Conversation](photos/pexels-7578803.jpg) | [Pexels 7578803](https://www.pexels.com/photo/7578803/) | Patient journey |
| [Clinician](photos/pexels-8460094.jpg) | [Pexels 8460094](https://www.pexels.com/photo/8460094/) | Team editorial |
| [Lobby](photos/hospital-editorial.jpg), [doctor](photos/doctor-hero.jpg), [home](photos/patient-pip.jpg), [A](photos/avatar-1.jpg), [B](photos/avatar-2.jpg), [C](photos/avatar-3.jpg) | Existing frontend/public/images | Current SayVia palette and framing |

## Reference library

Use the linked work to study interactions. Check each license before importing assets. All demo code here is standalone.

- [Three.js · Glass](https://threejs.org/examples/webgl_materials_physical_transmission.html) — Study how light passes through a 3D object for a softer orb.
- [Three.js · CSS 3D](https://threejs.org/examples/css3d_periodictable.html) — Explore spatial arrangements for floor selection.
- [Spline](https://spline.design/) — Prototype a hospital cutaway before committing to a model.
- [Rive](https://rive.app/marketplace/) — Explore state-driven icons for listening and confirmation.
- [GSAP · Flip](https://gsap.com/docs/v3/Plugins/Flip/) — Keep a chosen doctor visible as the directory becomes a booking.
- [GSAP · matchMedia](https://gsap.com/docs/v3/GSAP/gsap.matchMedia()/) — Adjust timelines for smaller screens and motion preferences.
- [React Bits](https://reactbits.dev/animations/animated-content) — Study short content entrances for a single confirmed update.
- [Lucide](https://lucide.dev/icons/) — Use consistent microphone, ticket and navigation symbols.
- [NHS design system](https://service-manual.nhs.uk/design-system/components) — Study form errors, clear instructions and confirmation patterns.
- [Radix · Dialog](https://www.radix-ui.com/primitives/docs/components/dialog) — Check keyboard focus and dismissal behavior for review panels.
- [Apple accessibility](https://www.apple.com/accessibility/) — Explore alternatives for sight, hearing, mobility and speech.
- [W3C · Motion](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html) — Keep spatial effects optional. Preserve every instruction in text.
- [W3C · Targets](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) — Review spacing between language and booking controls.
- [Pexels · License](https://www.pexels.com/license/) — Review permitted uses before publishing any reference photography.
