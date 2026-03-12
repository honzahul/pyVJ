"""Audio engine — captures audio input, runs analysis modules."""

import time
import threading
from collections import deque

import numpy as np

try:
    from scipy.signal import butter, sosfilt, sosfilt_zi
    HAS_SCIPY = True
except ImportError:
    HAS_SCIPY = False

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
        self.channel_mode = {}  # device_index -> "mix"|"left"|"right"
        self.lock = threading.Lock()
        self.RING_SIZE = 8192   # samples in ring buffer
        self.env_states = {}    # node_id -> {"smooth": 0.0}
        self.filter_states = {} # node_id -> {"sos": [...], "zi": [...]}
        self.fft_states = {}    # node_id -> {"prev_bands": [...]}
        self.beat_states = {}   # node_id -> {"energy_history": deque, "last_beat": 0, "time": 0}

    def start(self):
        if not HAS_SOUNDDEVICE:
            print("sounddevice not installed — audio input disabled")
            return
        threading.Thread(target=self._device_manager, daemon=True).start()
        threading.Thread(target=self._process_loop, daemon=True).start()

    def _make_callback(self, dev_idx):
        """Create audio callback for a device that writes into ring buffer."""
        def callback(indata, frames, time_info, status):
            mode = self.channel_mode.get(dev_idx, "mix")
            if indata.ndim > 1 and indata.shape[1] >= 2:
                if mode == "left":
                    mono = indata[:, 0]
                elif mode == "right":
                    mono = indata[:, 1]
                else:  # "mix"
                    mono = np.mean(indata, axis=1)
            else:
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
                        ch_mode = dev_cfg.get("channel", "mix")
                        max_ch = d["max_input_channels"]
                        hw_channels = min(max_ch, 2) if max_ch >= 2 else 1
                        self.channel_mode[idx] = ch_mode
                        with self.lock:
                            self.ring_buffers[idx] = np.zeros(self.RING_SIZE, dtype=np.float32)
                            self.write_pos[idx] = 0
                        stream = sd.InputStream(
                            device=dev_id,
                            channels=hw_channels,
                            samplerate=sr,
                            blocksize=bs,
                            dtype='float32',
                            callback=self._make_callback(idx),
                        )
                        stream.start()
                        self.streams[idx] = stream
                        print(f"Audio Dev {idx} opened: {port_name} @ {sr}Hz buf={bs} ch={hw_channels} mode={ch_mode}")
                    except Exception as e:
                        print(f"Audio Dev {idx} error opening {port_name}: {e}")

            # Sync channel mode for running devices (no restart needed)
            for idx, dev_cfg in desired.items():
                self.channel_mode[idx] = dev_cfg.get("channel", "mix")

            time.sleep(0.5)

    def _process_loop(self):
        """Process audio nodes at ~60 FPS."""
        last = time.time()
        while self.running:
            time.sleep(1.0 / 60)
            now = time.time()
            dt = now - last
            last = now
            try:
                self._update_device_levels()
                self._process_frame(dt)
            except Exception:
                pass  # don't crash the loop

    def _update_device_levels(self):
        """Measure RMS level for all active devices (always, even without nodes)."""
        for d in st.config.get("audio_devices", []):
            if not d.get("enabled", True):
                continue
            idx = d["index"]
            bs = d.get("buffer_size", 1024)
            buf = self._get_latest_buffer(idx, bs)
            if buf is not None and len(buf) > 0:
                rms = float(np.sqrt(np.mean(buf ** 2)))
                # dB-based scaling: map -80..0 dB to 0..1 for better visibility
                if rms > 1e-10:
                    db = 20.0 * np.log10(rms)
                    level = max(0.0, min(1.0, (db + 80.0) / 80.0))
                else:
                    level = 0.0
                st.audio_device_levels[idx] = level
            else:
                st.audio_device_levels[idx] = 0.0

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
        # Always populate audio buffers for devices referenced by shader sources
        sd = st.get_active_scene_data()
        shader_dev_idxs = set()
        for src_key in (sd.get("shader_fft_source"), sd.get("shader_wave_source")):
            if src_key and isinstance(src_key, str) and src_key.startswith("dev:"):
                shader_dev_idxs.add(int(src_key[4:]))
        for dev_idx in shader_dev_idxs:
            dev_cfg = None
            for d in st.config.get("audio_devices", []):
                if d["index"] == dev_idx:
                    dev_cfg = d
                    break
            bs = dev_cfg.get("buffer_size", 1024) if dev_cfg else 1024
            buf = self._get_latest_buffer(dev_idx, bs)
            if buf is not None:
                st.audio_buffers[dev_idx] = buf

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
                st.audio_buffers[dev_idx] = buf
            elif inp.startswith("audio:"):
                parts = inp.split(":")
                src_id = int(parts[1])
                src_buf = frame_buffers.get(src_id)
                if src_buf is None:
                    src_buf = st.audio_node_buffers.get(src_id)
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
                st.audio_node_buffers[nid] = band_bufs
                band_vals = [float(np.sqrt(np.mean(b ** 2))) for b in band_bufs.values()]
                st.audio_node_values[nid] = {"bands": band_vals}
                self._write_fft_outputs(node, band_vals)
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
        """Write per-band FFT values to outputs using explicit band mapping."""
        for out in node.get("outputs", []):
            target = out.get("target")
            if not target:
                continue
            band = out.get("band")
            if band is not None and 0 <= band < len(band_vals):
                st.write_to_target(target, band_vals[band])

    # ---- Envelope Follower ----

    def _process_envelope(self, nid, buf, settings, dt):
        """Envelope follower — track signal level with attack/release smoothing."""
        if nid not in self.env_states:
            self.env_states[nid] = {"smooth": 0.0}
        es = self.env_states[nid]

        mode = settings.get("mode", "rms")
        attack_ms = settings.get("attack", 10)
        release_ms = settings.get("release", 100)
        gain_db = settings.get("gain", 40)  # dB boost for quiet mic signals

        # Measure current level
        if mode == "peak":
            raw = float(np.max(np.abs(buf)))
        else:  # rms
            raw = float(np.sqrt(np.mean(buf ** 2)))

        # Apply gain (in dB) then clamp to 0-1
        if raw > 1e-10:
            gain_linear = 10.0 ** (gain_db / 20.0)
            level = min(1.0, raw * gain_linear)
        else:
            level = 0.0

        # Smooth with attack/release
        if level > es["smooth"]:
            coeff = 1.0 - np.exp(-dt / max(0.001, attack_ms / 1000.0))
        else:
            coeff = 1.0 - np.exp(-dt / max(0.001, release_ms / 1000.0))

        es["smooth"] += (level - es["smooth"]) * coeff
        return max(0.0, min(1.0, es["smooth"]))

    # ---- Band Filter ----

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
            if band_key not in fs or not np.array_equal(fs[band_key]["sos"], sos):
                zi = sosfilt_zi(sos) * buf[0]
                fs[band_key] = {"sos": sos, "zi": zi}

            filtered, fs[band_key]["zi"] = sosfilt(
                sos, buf, zi=fs[band_key]["zi"]
            )
            bands[band_key] = filtered.astype(np.float32)

        return bands

    # ---- FFT Spectrum ----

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

    # ---- Beat Detector ----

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
