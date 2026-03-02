# Routing UI Redesign

## Problems
1. MIDI/Audio Devices sections take too much vertical space, leaving little room for the routing diagram
2. New blocks sometimes placed outside current viewport or overlapping existing blocks
3. "+" output port buttons on blocks are too small to click comfortably

## Design

### 1. Collapsible Device Panels
- Two separate collapsible panels: "MIDI Devices" and "Audio Devices"
- Both collapsed by default
- Header shows device count: `▶ MIDI Devices (2)`
- Click header to toggle expand/collapse
- Smooth `max-height` CSS transition
- Select + "Add" button visible only when expanded

### 2. Collision-Aware Block Placement
- After computing candidate position in `autoLayout()`, check for overlap with existing blocks
- Use bounding box collision detection with 10px padding
- If collision detected, shift candidate down by `BLOCK_H + BLOCK_GAP` and recheck
- Max 20 iterations before fallback to original position
- Always place within currently visible viewport bounds (accounting for zoom and pan)

### 3. Larger "+" Port Buttons on Blocks
- `.logic-out-port.add-out` and equivalents on env/lfo/thr/audio blocks:
  - `padding: 6px 10px` (up from `4px 6px`)
  - `font-size: 18px` (up from `16px`)
  - `min-width: 28px; min-height: 28px`
- Applies to all block types that have add-output ports

## Files to Modify
- `web/index.html` — CSS styles + HTML structure + JS `autoLayout()` function
