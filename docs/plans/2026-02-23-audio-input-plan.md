# Audio Input System Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add audio input devices and chainable analysis modules (envelope follower, band filter, FFT, beat detector) to the routing diagram so audio drives visuals alongside MIDI.

**Architecture:** New `engine/audio.py` AudioEngine daemon thread captures audio via `sounddevice`. Audio analysis modules are per-scene nodes stored in `scene_data["audio_nodes"]`. Modules form a processing chain (audio buffers between them) and output 0-1 values via `write_to_target()`. Two connection types in the diagram: audio (green, buffer) and value (grey, 0-1).

**Tech Stack:** sounddevice (audio capture), scipy.signal (Butterworth filters), numpy (FFT, buffer math)

---

## Task 1: Config Foundation

Add audio-related fields to config defaults and scene data structure.

**Files:**
- Modify: `config/defaults.py:3-44` — add `audio_devices` to DEFAULT_CONFIG
- Modify: `config/state.py:63-93` — add audio fields to `_make_scene_data()`
- Modify: `config/state.py:1-46` — add audio runtime state variables

**Step 1: Add `audio_devices` to DEFAULT_CONFIG**

In `config/defaults.py`, add after `clock_settings` (line 41):

```python
    "audio_devices": [],
```

**Step 2: Add audio fields to `_make_scene_data()`**

In `config/state.py`, inside `_make_scene_data()`, add to the `sd` dict (after `"visible_outputs": []`):

```python
        "audio_nodes": [],
        "next_audio_id": 1,
```

**Step 3: Add audio runtime state variables**

In `config/state.py`, after the threshold runtime state block (after line 45):

```python
# Audio runtime state
audio_buffers = {}       # device_index -> numpy array (latest buffer from device)
audio_node_buffers = {}  # node_id -> numpy array or dict of arrays (processed audio output)
audio_node_values = {}   # node_id -> dict of current output values for UI
```

**Step 4: Commit**

```bash
git add config/defaults.py config/state.py
git commit -m "feat(audio): add config foundation for audio devices and nodes"
```

---

## Task 2: AudioEngine — Device Management

Create the audio engine with device open/close management (no processing yet).

**Files:**
- Create: `engine/audio.py`
- Modify: `vj.py:99-102` — start AudioEngine

**Step 1: Create `engine/audio.py`**

```python
"""Audio engine — captures audio input, runs analysis modules."""

import time
import threading

import numpy as np

try:
    import sounddevice as sd
    HAS_SOUNDDEVICE = True
except ImportError:
    HAS_SOUNDDEVICE = False

import config.state as st


class AudioEngine:
    def __init__(self):
        self.running = True
        self.streams = {}       # device_index -> sd.InputStream
        self.ring_buffers = {}  # device_index -> numpy ring buffer
        self.write_pos = {}     # device_index -> int (write position in ring buffer)
        self.lock = threading.Lock()
        self.RING_SIZE = 8192   # samples in ring buffer

    def start(self):
        if not HAS_SOUNDDEVICE:
            print("sounddevice not installed — audio input disabled")
            return
        threading.Thread(target=self._device_manager, daemon=True).start()
        threading.Thread(target=self._process_loop, daemon=True).start()

    def _make_callback(self, dev_idx):
        """Create audio callback for a device that writes into ring buffer."""
        def callback(indata, frames, time_info, status):
            mono = indata[:, 0] if indata.ndim > 1 else indata.flatten()
            with self.lock:
                rb = self.ring_buffers.get(dev_idx)
                if rb is None:
                    return
                wp = self.write_pos.get(dev_idx, 0)
                n = len(mono)
                end = wp + n
                if end <= len(rb):
                    rb[wp:end] = mono
                else:
                    first = len(rb) - wp
                    rb[wp:] = mono[:first]
                    rb[:n - first] = mono[first:]
                self.write_pos[dev_idx] = end % len(rb)
        return callback

    def _get_latest_buffer(self, dev_idx, size):
        """Read the latest `size` samples from a device's ring buffer."""
        with self.lock:
            rb = self.ring_buffers.get(dev_idx)
            if rb is None:
                return None
            wp = self.write_pos.get(dev_idx, 0)
            if size > len(rb):
                size = len(rb)
            start = (wp - size) % len(rb)
            if start + size <= len(rb):
                return rb[start:start + size].copy()
            else:
                return np.concatenate([rb[start:], rb[:size - (len(rb) - start)]]).copy()

    def _device_manager(self):
        """Monitor config['audio_devices'] and open/close streams as needed."""
        config = st.config
        while self.running:
            desired = {}
            for d in config.get("audio_devices", []):
                if d.get("enabled", True):
                    desired[d["index"]] = d

            # Close removed/disabled devices
            for idx in list(self.streams.keys()):
                if idx not in desired:
                    try:
                        self.streams[idx].close()
                    except Exception:
                        pass
                    del self.streams[idx]
                    with self.lock:
                        self.ring_buffers.pop(idx, None)
                        self.write_pos.pop(idx, None)
                    print(f"Audio Dev {idx} closed")

            # Open new devices
            available = sd.query_devices()
            for idx, dev_cfg in desired.items():
                if idx not in self.streams:
                    port_name = dev_cfg["port"]
                    # Find device index by name
                    dev_id = None
                    for i, d in enumerate(available):
                        if d["name"] == port_name and d["max_input_channels"] > 0:
                            dev_id = i
                            break
                    if dev_id is None:
                        continue
                    try:
                        sr = dev_cfg.get("sample_rate", 44100)
                        bs = dev_cfg.get("buffer_size", 1024)
                        with self.lock:
                            self.ring_buffers[idx] = np.zeros(self.RING_SIZE, dtype=np.float32)
                            self.write_pos[idx] = 0
                        stream = sd.InputStream(
                            device=dev_id,
                            channels=1,
                            samplerate=sr,
                            blocksize=bs,
                            dtype='float32',
                            callback=self._make_callback(idx),
                        )
                        stream.start()
                        self.streams[idx] = stream
                        print(f"Audio Dev {idx} opened: {port_name} @ {sr}Hz buf={bs}")
                    except Exception as e:
                        print(f"Audio Dev {idx} error opening {port_name}: {e}")

            time.sleep(0.5)

    def _process_loop(self):
        """Process audio nodes at ~60 FPS."""
        while self.running:
            time.sleep(1.0 / 60)
            # Processing will be added in Task 4
```

**Step 2: Start AudioEngine in `vj.py`**

In `vj.py`, add import (after line 32):
```python
    from engine.audio import AudioEngine
```

After `midi.start()` (line 102), add:
```python
        audio = AudioEngine()
        audio.start()
```

**Step 3: Verify — run `python vj.py`**

Expected: app starts, prints "sounddevice not installed — audio input disabled" if not installed, or no errors if installed.

**Step 4: Commit**

```bash
git add engine/audio.py vj.py
git commit -m "feat(audio): add AudioEngine with device management"
```

---

## Task 3: Audio Processing Pipeline

Implement topological sort and per-frame processing of audio nodes in `engine/audio.py`.

**Files:**
- Modify: `engine/audio.py` — add `_process_frame()` with topo sort + module dispatch
- Modify: `config/state.py` — add `get_active_audio_nodes()` accessor

**Step 1: Add accessor to `config/state.py`**

After `get_active_routes()` (line 119):

```python
def get_active_audio_nodes():
    return get_active_scene_data().get("audio_nodes", [])
```

**Step 2: Add topological sort and frame processing to AudioEngine**

Replace the `_process_loop` method and add `_topo_sort` and `_process_frame`:

```python
    def _process_loop(self):
        """Process audio nodes at ~60 FPS."""
        last = time.time()
        while self.running:
            time.sleep(1.0 / 60)
            now = time.time()
            dt = now - last
            last = now
            try:
                self._process_frame(dt)
            except Exception as e:
                pass  # don't crash the loop

    def _topo_sort(self, nodes):
        """Sort audio nodes so that upstream nodes are processed first."""
        by_id = {n["id"]: n for n in nodes}
        order = []
        visited = set()
        visiting = set()

        def visit(nid):
            if nid in visited:
                return
            if nid in visiting:
                return  # cycle — skip
            visiting.add(nid)
            node = by_id.get(nid)
            if node:
                inp = node.get("input", "")
                # If input is from another audio node, visit that first
                if inp.startswith("audio:"):
                    parts = inp.split(":")
                    if len(parts) >= 2:
                        dep_id = int(parts[1])
                        visit(dep_id)
            visiting.discard(nid)
            visited.add(nid)
            order.append(nid)

        for n in nodes:
            visit(n["id"])
        return [by_id[nid] for nid in order if nid in by_id]

    def _process_frame(self, dt):
        """Process all audio nodes for the active scene."""
        nodes = st.get_active_audio_nodes()
        if not nodes:
            return

        sorted_nodes = self._topo_sort(nodes)
        frame_buffers = {}  # node_id -> buffer or dict of buffers

        for node in sorted_nodes:
            nid = node["id"]
            ntype = node.get("type", "")
            inp = node.get("input", "")
            settings = node.get("settings", {})

            # Resolve input buffer
            buf = None
            if inp.startswith("device:"):
                dev_idx = int(inp.split(":")[1])
                dev_cfg = None
                for d in st.config.get("audio_devices", []):
                    if d["index"] == dev_idx:
                        dev_cfg = d
                        break
                bs = dev_cfg.get("buffer_size", 1024) if dev_cfg else 1024
                buf = self._get_latest_buffer(dev_idx, bs)
            elif inp.startswith("audio:"):
                parts = inp.split(":")
                src_id = int(parts[1])
                src_buf = frame_buffers.get(src_id)
                if isinstance(src_buf, dict) and len(parts) >= 4:
                    # e.g. audio:2:band:0
                    band_key = f"{parts[2]}:{parts[3]}"
                    buf = src_buf.get(band_key)
                elif isinstance(src_buf, np.ndarray):
                    buf = src_buf

            if buf is None or len(buf) == 0:
                continue

            # Dispatch to module processor
            if ntype == "envelope":
                out_val = self._process_envelope(nid, buf, settings, dt)
                st.audio_node_values[nid] = {"level": out_val}
                self._write_node_outputs(node, out_val)
            elif ntype == "bandfilter":
                band_bufs = self._process_bandfilter(nid, buf, settings)
                frame_buffers[nid] = band_bufs
                st.audio_node_values[nid] = {
                    "bands": [float(np.sqrt(np.mean(b ** 2))) for b in band_bufs.values()]
                }
            elif ntype == "fft":
                band_vals = self._process_fft(nid, buf, settings)
                st.audio_node_values[nid] = {"bands": band_vals}
                self._write_fft_outputs(node, band_vals)
            elif ntype == "beat":
                fired = self._process_beat(nid, buf, settings, dt)
                st.audio_node_values[nid] = {"beat": 1.0 if fired else 0.0}
                if fired:
                    self._write_node_outputs(node, 1.0)

    def _write_node_outputs(self, node, value):
        """Write a single value to all outputs of an audio node."""
        for out_entry in node.get("outputs", []):
            target = out_entry.get("target")
            if not target:
                continue
            st.write_to_target(target, value)

    def _write_fft_outputs(self, node, band_vals):
        """Write per-band FFT values to indexed outputs."""
        outputs = node.get("outputs", [])
        for i, val in enumerate(band_vals):
            if i < len(outputs):
                target = outputs[i].get("target")
                if target:
                    st.write_to_target(target, val)
```

**Step 3: Commit**

```bash
git add engine/audio.py config/state.py
git commit -m "feat(audio): add processing pipeline with topological sort"
```

---

## Task 4: Envelope Follower Module

Implement the envelope follower audio analysis.

**Files:**
- Modify: `engine/audio.py` — add `_process_envelope()` method and state dict

**Step 1: Add envelope follower state and processing**

Add to `AudioEngine.__init__()`:
```python
        self.env_states = {}  # node_id -> {"smooth": 0.0}
```

Add method:
```python
    def _process_envelope(self, nid, buf, settings, dt):
        """Envelope follower — track signal level with attack/release smoothing."""
        if nid not in self.env_states:
            self.env_states[nid] = {"smooth": 0.0}
        es = self.env_states[nid]

        mode = settings.get("mode", "rms")
        attack_ms = settings.get("attack", 10)
        release_ms = settings.get("release", 100)

        # Measure current level
        if mode == "peak":
            level = float(np.max(np.abs(buf)))
        else:  # rms
            level = float(np.sqrt(np.mean(buf ** 2)))

        # Smooth with attack/release
        if level > es["smooth"]:
            coeff = 1.0 - np.exp(-dt / max(0.001, attack_ms / 1000.0))
        else:
            coeff = 1.0 - np.exp(-dt / max(0.001, release_ms / 1000.0))

        es["smooth"] += (level - es["smooth"]) * coeff
        return max(0.0, min(1.0, es["smooth"]))
```

**Step 2: Verify — add a test audio device and envelope node via config JSON, run app, check values in state broadcast**

**Step 3: Commit**

```bash
git add engine/audio.py
git commit -m "feat(audio): implement envelope follower module"
```

---

## Task 5: Band Filter Module

Implement Butterworth band-pass filters for splitting audio into frequency bands.

**Files:**
- Modify: `engine/audio.py` — add `_process_bandfilter()` method

**Step 1: Add import and filter state**

Add to imports at top of `engine/audio.py`:
```python
try:
    from scipy.signal import butter, sosfilt
    HAS_SCIPY = True
except ImportError:
    HAS_SCIPY = False
```

Add to `AudioEngine.__init__()`:
```python
        self.filter_states = {}  # node_id -> {"sos": [...], "zi": [...]}
```

**Step 2: Add band filter processing**

```python
    def _process_bandfilter(self, nid, buf, settings):
        """Split audio into frequency bands using Butterworth filters."""
        if not HAS_SCIPY:
            return {"band:0": buf}

        n_bands = settings.get("bands", 3)
        freqs = settings.get("freqs", [200, 2000])
        sr = 44100
        # Find sample rate from the device connected to this node
        for d in st.config.get("audio_devices", []):
            if d.get("enabled", True):
                sr = d.get("sample_rate", 44100)
                break

        nyq = sr / 2.0
        order = 4
        state_key = nid

        if state_key not in self.filter_states:
            self.filter_states[state_key] = {}

        bands = {}
        for i in range(n_bands):
            band_key = f"band:{i}"
            if i == 0:
                # Low-pass
                freq = min(freqs[0], nyq * 0.99) if freqs else nyq * 0.99
                sos = butter(order, freq / nyq, btype='low', output='sos')
            elif i == n_bands - 1:
                # High-pass
                freq = min(freqs[-1], nyq * 0.99) if freqs else nyq * 0.5
                sos = butter(order, freq / nyq, btype='high', output='sos')
            else:
                # Band-pass
                low_f = min(freqs[i - 1], nyq * 0.99)
                high_f = min(freqs[i], nyq * 0.99)
                if low_f >= high_f:
                    high_f = low_f + 1
                sos = butter(order, [low_f / nyq, high_f / nyq], btype='band', output='sos')

            # Apply filter with state continuity
            fs = self.filter_states[state_key]
            if band_key not in fs or fs[band_key]["sos"].shape != sos.shape:
                from scipy.signal import sosfilt_zi
                zi = sosfilt_zi(sos) * buf[0]
                fs[band_key] = {"sos": sos, "zi": zi}

            filtered, fs[band_key]["zi"] = sosfilt(
                fs[band_key]["sos"], buf, zi=fs[band_key]["zi"]
            )
            bands[band_key] = filtered.astype(np.float32)

        return bands
```

**Step 3: Commit**

```bash
git add engine/audio.py
git commit -m "feat(audio): implement band filter module with Butterworth filters"
```

---

## Task 6: FFT Spectrum Module

Implement FFT-based spectral analysis with aggregated band outputs.

**Files:**
- Modify: `engine/audio.py` — add `_process_fft()` method

**Step 1: Add FFT state and processing**

Add to `AudioEngine.__init__()`:
```python
        self.fft_states = {}  # node_id -> {"prev_bands": [...]}
```

Add method:
```python
    def _process_fft(self, nid, buf, settings):
        """FFT spectrum analysis — returns list of normalized band values."""
        n_bands = settings.get("bands", 8)
        scale = settings.get("scale", "log")
        smoothing = settings.get("smoothing", 0.8)
        min_db = settings.get("min_db", -60)
        max_db = settings.get("max_db", 0)

        # Apply Hanning window and compute FFT
        windowed = buf * np.hanning(len(buf))
        fft = np.abs(np.fft.rfft(windowed))
        fft_len = len(fft)

        if fft_len < 2:
            return [0.0] * n_bands

        # Create band boundaries
        if scale == "log":
            # Logarithmic frequency distribution
            indices = np.logspace(0, np.log10(fft_len), n_bands + 1, dtype=int)
        else:
            indices = np.linspace(0, fft_len, n_bands + 1, dtype=int)

        indices = np.clip(indices, 0, fft_len - 1)

        band_vals = []
        for i in range(n_bands):
            lo = indices[i]
            hi = max(lo + 1, indices[i + 1])
            chunk = fft[lo:hi]
            if len(chunk) == 0:
                band_vals.append(0.0)
                continue
            rms = float(np.sqrt(np.mean(chunk ** 2)))
            # Convert to dB and normalize
            db = 20 * np.log10(max(rms, 1e-10))
            normalized = (db - min_db) / (max_db - min_db)
            band_vals.append(max(0.0, min(1.0, normalized)))

        # Smoothing
        if nid not in self.fft_states:
            self.fft_states[nid] = {"prev_bands": band_vals[:]}
        else:
            prev = self.fft_states[nid]["prev_bands"]
            if len(prev) == len(band_vals):
                band_vals = [
                    prev[i] * smoothing + band_vals[i] * (1 - smoothing)
                    for i in range(len(band_vals))
                ]
            self.fft_states[nid]["prev_bands"] = band_vals[:]

        return band_vals
```

**Step 2: Commit**

```bash
git add engine/audio.py
git commit -m "feat(audio): implement FFT spectrum analysis module"
```

---

## Task 7: Beat Detector Module

Implement energy-flux beat detection.

**Files:**
- Modify: `engine/audio.py` — add `_process_beat()` method

**Step 1: Add beat state and processing**

Add to `AudioEngine.__init__()`:
```python
        self.beat_states = {}  # node_id -> {"energy_history": deque, "last_beat": 0}
```

Add import at top:
```python
from collections import deque
```

Add method:
```python
    def _process_beat(self, nid, buf, settings, dt):
        """Beat/onset detection via energy flux."""
        sensitivity = settings.get("sensitivity", 0.5)
        min_interval_ms = settings.get("min_interval_ms", 100)

        energy = float(np.mean(buf ** 2))

        if nid not in self.beat_states:
            self.beat_states[nid] = {
                "energy_history": deque(maxlen=43),  # ~0.7s at 60fps
                "last_beat": 0.0,
                "time": 0.0,
            }

        bs = self.beat_states[nid]
        bs["time"] += dt
        bs["energy_history"].append(energy)

        if len(bs["energy_history"]) < 10:
            return False

        avg_energy = sum(bs["energy_history"]) / len(bs["energy_history"])
        threshold = avg_energy * (1.0 + (1.0 - sensitivity) * 3.0)

        since_last = (bs["time"] - bs["last_beat"]) * 1000

        if energy > threshold and since_last > min_interval_ms and avg_energy > 1e-8:
            bs["last_beat"] = bs["time"]
            return True

        return False
```

**Step 2: Commit**

```bash
git add engine/audio.py
git commit -m "feat(audio): implement beat detector module"
```

---

## Task 8: WebSocket Handlers — Audio Device CRUD

Add WebSocket commands for managing audio devices.

**Files:**
- Modify: `server/handlers.py` — add audio device commands after MIDI device commands (after line 455)

**Step 1: Add audio device commands**

After the `midi_remove_device` handler (line 455), add:

```python
            # ---- Audio Devices ----
            elif cmd == "audio_add_device":
                port_name = data.get("port")
                if port_name:
                    devices = config.get("audio_devices", [])
                    existing_indices = [d["index"] for d in devices]
                    next_idx = max(existing_indices, default=0) + 1
                    devices.append({
                        "index": next_idx, "port": port_name, "enabled": True,
                        "buffer_size": int(data.get("buffer_size", 1024)),
                        "sample_rate": int(data.get("sample_rate", 44100)),
                    })
                    config["audio_devices"] = devices
                    st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_remove_device":
                idx = int(data.get("index", 0))
                devices = config.get("audio_devices", [])
                config["audio_devices"] = [d for d in devices if d["index"] != idx]
                # Remove audio nodes referencing this device in all scenes
                for sd_val in config["scene_data"].values():
                    sd_val["audio_nodes"] = [
                        n for n in sd_val.get("audio_nodes", [])
                        if n.get("input") != f"device:{idx}"
                    ]
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_device_set":
                idx = int(data.get("index", 0))
                for d in config.get("audio_devices", []):
                    if d["index"] == idx:
                        if "buffer_size" in data:
                            d["buffer_size"] = int(data["buffer_size"])
                        if "sample_rate" in data:
                            d["sample_rate"] = int(data["sample_rate"])
                        if "enabled" in data:
                            d["enabled"] = bool(data["enabled"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
```

**Step 2: Commit**

```bash
git add server/handlers.py
git commit -m "feat(audio): add WebSocket handlers for audio device CRUD"
```

---

## Task 9: WebSocket Handlers — Audio Node CRUD

Add WebSocket commands for creating, deleting, and configuring audio analysis nodes.

**Files:**
- Modify: `server/handlers.py` — add audio node commands after audio device commands

**Step 1: Add audio node commands**

After the audio device handlers added in Task 8, add:

```python
            # ---- Audio Nodes ----
            elif cmd == "audio_create":
                sd = config["scene_data"][config["scene"]]
                atype = data.get("type", "envelope")
                aid = sd.get("next_audio_id", 1)
                default_settings = {
                    "envelope": {"mode": "rms", "attack": 10, "release": 100},
                    "bandfilter": {"bands": 3, "freqs": [200, 2000]},
                    "fft": {"bands": 8, "scale": "log", "smoothing": 0.8, "min_db": -60, "max_db": 0},
                    "beat": {"sensitivity": 0.5, "min_interval_ms": 100},
                }
                node = {
                    "id": aid, "type": atype, "input": "",
                    "settings": default_settings.get(atype, {}),
                    "outputs": [],
                }
                sd.setdefault("audio_nodes", []).append(node)
                sd["next_audio_id"] = aid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_delete":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                sd["audio_nodes"] = [n for n in sd.get("audio_nodes", []) if n["id"] != aid]
                # Remove references from other audio nodes that use this as input
                prefix = f"audio:{aid}:"
                for n in sd.get("audio_nodes", []):
                    if n.get("input", "").startswith(prefix):
                        n["input"] = ""
                # Clean up runtime state
                st.audio_node_buffers.pop(aid, None)
                st.audio_node_values.pop(aid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_set":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        if "settings" in data:
                            n["settings"].update(data["settings"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_set_input":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        n["input"] = data.get("input", "")
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_add_output":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_remove_output":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
```

**Step 2: Commit**

```bash
git add server/handlers.py
git commit -m "feat(audio): add WebSocket handlers for audio node CRUD"
```

---

## Task 10: Client Config, Save/Load, Migrate

Extend `get_client_config()`, save/load, and migration for audio data.

**Files:**
- Modify: `config/state.py:129-182` — extend `get_client_config()`
- Modify: `server/handlers.py:502-584` — extend `_build_save_data()` and `_apply_config()`
- Modify: `config/state.py:841-956` — extend `migrate_config()`

**Step 1: Extend `get_client_config()` in `config/state.py`**

Add to the return dict in `get_client_config()` (after `"clock_settings"`, before `"display"`):

```python
        "audio_nodes": sd.get("audio_nodes", []),
        "audio_devices": config.get("audio_devices", []),
        "audio_ports": _get_audio_ports(),
        "audio_levels": audio_node_values.copy(),
```

Add helper function (before `get_client_config`):
```python
def _get_audio_ports():
    """List available audio input devices."""
    try:
        import sounddevice as sd
        devices = sd.query_devices()
        return [
            {"index": i, "name": d["name"], "channels": d["max_input_channels"],
             "sample_rate": d["default_samplerate"]}
            for i, d in enumerate(devices) if d["max_input_channels"] > 0
        ]
    except Exception:
        return []
```

**Step 2: Extend `_build_save_data()` in `server/handlers.py`**

In the `save_data` dict, add after `"clock_settings"`:
```python
        "audio_devices": config.get("audio_devices", []),
```

In the per-scene loop, add to the scene save dict:
```python
            "audio_nodes": sd.get("audio_nodes", []),
            "next_audio_id": sd.get("next_audio_id", 1),
```

**Step 3: Extend `_apply_config()` in `server/handlers.py`**

In the per-scene loop, add after threshold_nodes:
```python
                sd["audio_nodes"] = saved_sd.get("audio_nodes", [])
                sd["next_audio_id"] = saved_sd.get("next_audio_id", 1)
```

After `config["clock_settings"]` line:
```python
    config["audio_devices"] = saved.get("audio_devices", [])
```

**Step 4: Extend `migrate_config()` in `config/state.py`**

Add near end of `migrate_config()` (before `return saved`):
```python
    saved.setdefault("audio_devices", [])
```

**Step 5: Extend `vj.py` config loading**

In the per-scene config loading loop in `vj.py` (after threshold_nodes line 70):
```python
                        sd["audio_nodes"] = saved_sd.get("audio_nodes", [])
                        sd["next_audio_id"] = saved_sd.get("next_audio_id", 1)
```

After `config["clock_settings"]` (line 78):
```python
                config["audio_devices"] = saved.get("audio_devices", [])
```

**Step 6: Commit**

```bash
git add config/state.py server/handlers.py vj.py
git commit -m "feat(audio): extend client config, save/load, and migration for audio"
```

---

## Task 11: Audio Level Broadcast in Render Loop

Add audio node activity to the periodic state broadcast for UI visualization.

**Files:**
- Modify: `engine/render.py:272-305` — add audio node wire activity and levels to state broadcast

**Step 1: Add audio wire activity to state broadcast**

In the render loop's state broadcast section (after the `node_flash` loop around line 301), add:

```python
                # Audio node activity
                for audio_node in sd.get("audio_nodes", []):
                    aid = audio_node["id"]
                    av = st.audio_node_values.get(aid, {})
                    level = av.get("level", 0.0)
                    beat = av.get("beat", 0.0)
                    bands = av.get("bands")
                    val = 0.0
                    if level > 0.01:
                        val = level
                    elif beat > 0.5:
                        val = 1.0
                    elif bands:
                        val = max(bands) if bands else 0.0
                    if val > 0.01:
                        wire_act[f"audio:{aid}"] = round(val, 3)
```

Also add `audio_levels` to the broadcast message. Change the `broadcast_sync` call to include audio levels:

After the `st.broadcast_sync({"type": "state", ...})` line, add a separate audio levels broadcast (throttled to same rate):

```python
                # Audio levels for diagram visualization
                if st.audio_node_values:
                    st.broadcast_sync({"type": "audio_levels", "nodes": {
                        str(k): v for k, v in st.audio_node_values.items()
                    }})
```

**Step 2: Commit**

```bash
git add engine/render.py
git commit -m "feat(audio): add audio node activity to state broadcast"
```

---

## Task 12: Store Audio Buffers for Chaining in AudioEngine

Make the band filter results available for downstream nodes in the processing pipeline.

**Files:**
- Modify: `engine/audio.py` — store processed buffers in `st.audio_node_buffers` and use them in `_process_frame()`

**Step 1: Update `_process_frame()` to store and read from `st.audio_node_buffers`**

In `_process_frame()`, after processing each node, store audio outputs:

For `bandfilter` processing, after `frame_buffers[nid] = band_bufs`:
```python
                st.audio_node_buffers[nid] = band_bufs
```

Update the input resolution for `audio:` prefix to also check `st.audio_node_buffers` (fallback for cross-frame continuity):
```python
            elif inp.startswith("audio:"):
                parts = inp.split(":")
                src_id = int(parts[1])
                src_buf = frame_buffers.get(src_id)
                if src_buf is None:
                    src_buf = st.audio_node_buffers.get(src_id)
                if isinstance(src_buf, dict) and len(parts) >= 4:
                    band_key = f"{parts[2]}:{parts[3]}"
                    buf = src_buf.get(band_key)
                elif isinstance(src_buf, np.ndarray):
                    buf = src_buf
```

**Step 2: Commit**

```bash
git add engine/audio.py
git commit -m "feat(audio): store audio buffers for cross-node chaining"
```

---

## Task 13: UI — Audio Device Management

Add audio device management to the web UI (in the MIDI/Audio tab).

**Files:**
- Modify: `web/index.html` — add audio device section to MIDI tab, audio port listing

**Step 1: Locate the MIDI devices section in the HTML**

Find the MIDI devices management section in `buildUI()` or the MIDI tab builder. Add an equivalent section for audio devices below it.

**Key UI elements to add:**
- "Audio Devices" header
- Dropdown with available audio input ports (from `cfg.audio_ports`)
- Add button
- List of active audio devices with remove button
- Per-device settings: buffer size dropdown (256, 512, 1024, 2048, 4096), sample rate dropdown (22050, 44100, 48000)

**Step 2: Add audio device section**

The exact HTML/JS to add depends on the current structure of `web/index.html`. The pattern should mirror the MIDI devices section. Key functions:

```javascript
// In the MIDI tab builder, after MIDI devices section:
// Audio devices section
html += '<h3>Audio Devices</h3>';
html += '<div class="device-list">';
for (const dev of (cfg.audio_devices || [])) {
    html += `<div class="device-row">
        <span>${dev.port} (${dev.sample_rate}Hz, buf=${dev.buffer_size})</span>
        <button onclick="send({cmd:'audio_remove_device',index:${dev.index}})">×</button>
    </div>`;
}
html += '</div>';
// Add device dropdown
html += '<select id="audioPortSelect">';
for (const p of (cfg.audio_ports || [])) {
    html += `<option value="${p.name}">${p.name} (${p.channels}ch)</option>`;
}
html += '</select>';
html += '<button onclick="addAudioDevice()">Add Audio Device</button>';

// JS function:
function addAudioDevice() {
    const sel = document.getElementById('audioPortSelect');
    if (sel && sel.value) {
        send({cmd: 'audio_add_device', port: sel.value});
    }
}
```

NOTE: The engineer implementing this should read the full `web/index.html` to match the exact existing patterns for device management UI (classes, styles, etc).

**Step 3: Commit**

```bash
git add web/index.html
git commit -m "feat(audio): add audio device management UI"
```

---

## Task 14: UI — Audio Node Blocks in Diagram

Add audio analysis module blocks to the routing diagram.

**Files:**
- Modify: `web/index.html` — extend `buildDiagram()` to include audio node blocks

**Step 1: Study existing block creation pattern**

Read how `buildDiagram()` creates blocks for envelope, LFO, logic, and threshold nodes. Audio blocks follow the same pattern but with different colors and port types.

**Step 2: Add audio node blocks**

For each audio node in `cfg.audio_nodes`, create a block:

- **CSS class**: `.audio-block` with green left/right border
- **Envelope block**: shows mode, attack, release settings + level indicator bar
- **Band Filter block**: shows band count, frequency splits, per-band audio output ports
- **FFT block**: shows mini bar graph of band values + per-band value output ports
- **Beat block**: shows sensitivity + flash indicator on beat

**Block structure:**
```
┌─────────────────────┐
│ [●] Envelope #1     │  ← header with type icon + delete btn
│ Mode: RMS           │  ← editable settings
│ Atk: 10 Rel: 100    │
│ ████████░░░░ 0.73   │  ← level indicator from audio_levels
│ [audio in]  [val →] │  ← input port (left), output ports (right)
└─────────────────────┘
```

**Audio input port**: accepts connections from audio device blocks or other audio node outputs (band filter bands). Shown on left side with green dot.

**Audio output ports** (band filter only): shown on right side with green dots, labeled "Low", "Mid", "High" etc.

**Value output ports**: shown on right side with grey dots (same as existing), connect to params/triggers/other nodes.

**Step 3: Add connection creation logic**

When user clicks an audio device output → audio node input: create `audio_set_input` command
When user clicks an audio node band output → audio node input: create `audio_set_input` with `audio:{id}:band:{n}`
When user clicks an audio node value output → target: create `audio_add_output` command

**Step 4: Add block creation buttons**

In the diagram toolbar, add buttons for creating audio nodes:
- "Envelope" button → `send({cmd: 'audio_create', type: 'envelope'})`
- "Band Filter" button → `send({cmd: 'audio_create', type: 'bandfilter'})`
- "FFT" button → `send({cmd: 'audio_create', type: 'fft'})`
- "Beat" button → `send({cmd: 'audio_create', type: 'beat'})`

**Step 5: Update audio_levels handling**

Add WebSocket message handler for `audio_levels` messages to update visual indicators:

```javascript
if (msg.type === 'audio_levels') {
    // Update level bars, FFT bar graphs, beat indicators
    for (const [nodeId, vals] of Object.entries(msg.nodes)) {
        // Update DOM elements for node nodeId
    }
}
```

**Step 6: Commit**

```bash
git add web/index.html
git commit -m "feat(audio): add audio node blocks and connections to diagram"
```

---

## Task 15: UI — Audio Connection Rendering

Render audio connections as distinct green lines in the diagram.

**Files:**
- Modify: `web/index.html` — update connection drawing to distinguish audio vs value connections

**Step 1: Identify audio connections**

Audio connections are those where:
- Source is an audio device block output → target is an audio node's `input` field
- Source is an audio node's band output → target is another audio node's `input` field

These are stored in each audio node's `input` field (not in `outputs`).

**Step 2: Draw audio connections**

In the diagram's connection rendering code, iterate over audio nodes and draw their `input` connection:

```javascript
for (const node of (cfg.audio_nodes || [])) {
    if (!node.input) continue;
    // Find source element (device block or band output port)
    // Find target element (this node's audio input port)
    // Draw green line between them (thicker than value lines)
}
```

The value output connections (from `node.outputs[]`) use the existing grey line rendering.

**Step 3: Style audio connections**

```css
.audio-connection {
    stroke: #4CAF50;
    stroke-width: 3;
}
```

**Step 4: Commit**

```bash
git add web/index.html
git commit -m "feat(audio): render audio connections as green lines in diagram"
```

---

## Task 16: Integration Test & Polish

Verify the full audio pipeline works end-to-end.

**Steps:**
1. Run `python vj.py`
2. Open web UI at `http://localhost:8765`
3. Go to MIDI tab → add an audio device
4. Go to diagram → create an Envelope node → connect device to it → connect output to a param (e.g. fog)
5. Make noise into the mic → verify fog param moves
6. Create a Band Filter → connect device → create 3 Envelopes → connect each band to one → connect each to a different param
7. Create FFT → connect to device → connect bands to params
8. Create Beat Detector → connect to device → connect to a trigger (e.g. pulse)
9. Save config → reload → verify everything persists
10. Switch scenes → verify per-scene audio nodes are independent

**Fix any issues found during testing.**

**Final commit:**
```bash
git add -A
git commit -m "feat(audio): integration fixes and polish"
```

---

## Summary of All Files Changed

| Task | Files | Description |
|------|-------|-------------|
| 1 | `config/defaults.py`, `config/state.py` | Config foundation |
| 2 | `engine/audio.py` (new), `vj.py` | AudioEngine + device management |
| 3 | `engine/audio.py`, `config/state.py` | Processing pipeline + topo sort |
| 4 | `engine/audio.py` | Envelope follower |
| 5 | `engine/audio.py` | Band filter |
| 6 | `engine/audio.py` | FFT spectrum |
| 7 | `engine/audio.py` | Beat detector |
| 8 | `server/handlers.py` | WS: audio device CRUD |
| 9 | `server/handlers.py` | WS: audio node CRUD |
| 10 | `config/state.py`, `server/handlers.py`, `vj.py` | Client config, save/load, migrate |
| 11 | `engine/render.py` | Audio level broadcast |
| 12 | `engine/audio.py` | Buffer storage for chaining |
| 13 | `web/index.html` | UI: audio device management |
| 14 | `web/index.html` | UI: audio node blocks |
| 15 | `web/index.html` | UI: audio connection rendering |
| 16 | All | Integration test & polish |

## Dependencies to Install

```bash
pip install sounddevice scipy
```

(`numpy` already in project dependencies)
