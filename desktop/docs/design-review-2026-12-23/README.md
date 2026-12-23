# NeuroEdit visual review · 23 December 2026

**Keep the layout. Give the editor a clearer visual hierarchy.** The black viewer, visible timeline and aperture mark already establish an identity. The biggest improvement for a surgeon scanning a case is to make three things unmistakable at a glance — the current clip, the active tool and the playhead time.

## 1. Start a case · Needs emphasis

![Empty case](01-start.png)

The Add Video Files button is obvious. The center of the viewer has a small drop instruction and a lot of unused black space. Use the existing aperture mark above a larger “Drop video or images here” and one quiet line about files staying in place. Keep the camera area completely clear once media loads. In the empty timeline, extend the lane backgrounds to the right edge so they do not end abruptly at the one-second mark.

## 2. Edit a case · Strong structure, busy controls

![Editor with three synthetic clips, a label and narration](02-edit.png)

Keep the unobstructed frame and filmstrip. Play, Snap and Add Video Files all have a dark fill while the current clip has only a faint outline. Give selected items a consistent pale blue fill and outline, reserve solid fills for primary actions, and keep tools like Mark and Split Clip quiet until hovered. Replace the two time readouts with a single fixed-width current time and duration beside Play. Retain the full autosave path in a tooltip and show “Autosaved” at rest. Keep save errors prominent.

The bars crossing “Narration” repeat a five-height pattern in [the audio painter](../../src/neuroedit_desktop/ui/editor_panels.py#L867). They do not represent audio samples. Leave that space clear and use neutral track names with small color keys. Keep the red playhead and chapter flags.

## 3. Annotate · Highest priority

**Current light appearance**

![Current Labels workspace](03-labels.png)

**Proposed light appearance, same frame and window size**

![Temporary preview with darker text, color swatches and a clearer selection](06-proposed.png)

**Current dark appearance**

![Dark Labels workspace](03b-dark.png)

The current on-video label reads well. Preserve it exactly. In [Quick Label Presets](../../src/neuroedit_desktop/ui/labels_panel.py#L367), use the annotation color for a swatch and the theme's primary ink for the name. The 10 px preset names miss a 4.5:1 contrast target for 15 of 15 light presets and four of 15 dark presets. “Cranial nerve” is 1.49:1 in light mode. The preview uses 12 px names at 12.65:1 against white. Keep the preset names visible so recognition never depends on color alone.

The preview also uses smaller corner radii, Mac symbols with text, a visible selected clip, and a single time display. At this size it shows all three clips instead of two. Treat the list height as responsive. Retain focus rings and a clear hover state for the editable case title. Keep the existing dark option and adapt selection and text contrast to each theme.

## 4. Review PHI · Good placement, uneven spacing

![Guided review at section two](04-review.png)

Preserve review beside the footage. The clip name floats far above the instructions. In [the review panel](../../src/neuroedit_desktop/ui/dialogs.py#L274), align the section count, clip name, time range and instructions at the top with an 8–12 px gap. Leave flexible space above the footer. Give “Mark reviewed and next” the primary fill and keep Back, Skip and Restart secondary. Preserve the exact review state and all available actions.

## 5. Export · Clear choices, weak grouping

![Export with narration and incomplete checks](05-export.png)

The filename, duration and audio warning are useful. The unchecked white boxes almost disappear against the pale background. In [the export sheet](../../src/neuroedit_desktop/ui/dialogs.py#L576), align checkboxes and wrapped text, increase unchecked outline contrast and separate output settings, destination and privacy with compact headings and fine rules. Keep the spoken-audio warning next to its confirmation. Preserve every requirement for enabling Export.

## Scope and verification

Captured the current macOS Qt widgets from `bff04c0` using isolated settings, three synthetic clips and synthetic audio. The editor is 1440 × 900 logical pixels. The temporary visual study changes presentation in a separate copy. It does not change this checkout's app or the exported video. Contrast numbers use the declared foreground and background colors at rest. They are not a full accessibility assessment.

Start with the Labels view. Before shipping, verify both themes at minimum window size and 1440 × 900, keyboard focus, hover, disabled states, long case names, and accurate status updates during playback and autosave. Confirm that preset colors and export behavior are unchanged. These captures do not establish VoiceOver support, performance or behavior in the installed app.
