# RealCount design

RealCount lets visitors inspect fictional follower evidence and practice an individual account review. Each page has one primary action. Navigation stays available through loading, empty and error states.

## Layout

Use a centered container capped at 72rem, with 2rem desktop gutters and 1rem mobile gutters. White panels sit on a pale canvas. Panels have 1.5rem padding on desktop and 1rem below 48rem. The mobile Menu replaces desktop navigation and includes Reset demo.

Headings and controls wrap. Below 48rem, group summaries take a full row with no minimum width. The evidence table becomes labeled rows; the graph follows it. Below 30rem, the tier table stacks each tier's count and share. Account IDs wrap without truncation.

## Tokens

`src/index.css` owns HSL values for both root and dark selectors. This demo has no theme switch. JSX uses semantic classes.

| Role | Value |
| --- | --- |
| Canvas, card | `#F6F8FC`, `#FFFFFF` |
| Text, supporting text | `#16243A`, `#526078` |
| Primary, hover, pressed | `#185BD8`, `#134DB9`, `#103F96` |
| Neutral hover, pressed | `#EAF1FF`, `#D9E1EE` |
| Decorative border, control boundary | `#D9E1EE`, `#718198` |
| Graph line | `#677B96` |
| Protected text, background | `#176443`, `#E9F7EE` |
| Caution text, background | `#83510B`, `#FFF4DC` |
| Error text, background | `#A72A32`, `#FFF0F1` |
| Destructive hover, pressed | `#8F242B`, `#741D23` |

Disabled controls use supporting text on the neutral hover background at full opacity. Protected badges are pills with a shield and text.

Use the system sans stack, with monospace for IDs and Cypher. Sizes are 0.75rem for relationship labels, 0.875rem for supporting values, 1rem for body text, 1.25rem for section headings, 1.5rem for secondary counts, 2rem for page headings and 2.5rem for the main count. Counts use tabular numerals. Body line height is 1.5; page headings use 1.2 and the main count uses 1.1.

Spacing uses 0.25, 0.375, 0.5, 0.75, 1, 1.5, 2 and 3rem. Cards use a 0.75rem radius, controls 0.5rem and badges 999px. Borders are 1px. The focus outline is 3px with a 3px offset. Shadows are reserved for the mobile menu.

## Controls and state

Buttons, text inputs, selects and navigation targets are at least 2.75rem high. Checkboxes remain 1.25rem inside labels at least 2.75rem high. Button labels wrap. Native buttons and links rendered as buttons share hover, pressed and focus treatments.

Approval starts unchecked and binds each decision to an exact account ID. Only the pending action changes its label. Both action buttons remain disabled during that operation. A failed action shows its alert and Reload review beside its button. Completed practice reports zero real removals and preserves follow relationships. Reset or refresh clears practice state.

Account review links use the same eligibility policy as the practice producer. Other accounts open the generic review page. The footer discloses the exported fictional graph and the temporary browser state.

Control colors transition over 120ms. The menu uses its dropdown transition. Reduced-motion preferences shorten animations and transitions. No counts or graph paths animate.

## Contrast

Ratios use the WCAG relative-luminance formula for the listed sRGB values.

| Pair | Ratio |
| --- | ---: |
| Text on canvas | 14.66:1 |
| Supporting text on card | 6.36:1 |
| Disabled text on disabled background | 5.61:1 |
| White on primary | 5.95:1 |
| White on primary hover | 7.53:1 |
| White on primary pressed | 9.66:1 |
| Control boundary on canvas | 3.73:1 |
| Control boundary on card | 3.97:1 |
| Protected text on its background | 6.46:1 |
| Error text on its background | 6.29:1 |
| Graph line on canvas | 4.07:1 |
