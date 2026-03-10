"""Render engine — Pygame + ModernGL rendering loop at 60 FPS."""

import os
import time
import threading
from pathlib import Path

import pygame
from pygame.locals import DOUBLEBUF, OPENGL, FULLSCREEN, QUIT, KEYDOWN, K_ESCAPE
import moderngl
import numpy as np

import config.state as st
from scenes import get_all_scenes, get_scene

import sys
if getattr(sys, 'frozen', False):
    _SHADER_DIR = Path(sys._MEIPASS) / "shaders"
else:
    _SHADER_DIR = Path(__file__).parent.parent / "shaders"


def _load_shader(name):
    return (_SHADER_DIR / f"{name}.glsl").read_text()


def _load_scene_shader(scene_name):
    """Concatenate header + scene + footer into a complete fragment shader."""
    header = (_SHADER_DIR / "_header.glsl").read_text()
    sdef = get_scene(scene_name)
    scene = (_SHADER_DIR / sdef["shader"]).read_text()
    footer = (_SHADER_DIR / "_footer.glsl").read_text()
    return header + "\n" + scene + "\n" + footer


def _build_uniform_map(sdef):
    """Build mapping from param/trigger names to their uniform names."""
    umap = {"params": {}, "triggers": {}}
    for pname, pinfo in sdef.get("params", {}).items():
        umap["params"][pname] = pinfo["uniform"]
    for tname, tinfo in sdef.get("triggers", {}).items():
        umap["triggers"][tname] = tinfo["uniform"]
    return umap


class RenderEngine:
    def __init__(self):
        self.running = True
        self.t = 0
        self.last_time = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            self._run_inner()
        except Exception as e:
            import traceback
            print(f"RENDER CRASH: {e}")
            traceback.print_exc()
            import sys
            sys.stdout.flush()
            sys.stderr.flush()

    def _run_inner(self):
        config = st.config
        DISPLAY = st.DISPLAY

        pygame.init()
        num_disp = 1
        try:
            num_disp = pygame.display.get_num_displays()
        except Exception:
            pass
        modes = pygame.display.list_modes()
        DISPLAY["modes"] = [[m[0], m[1]] for m in modes] if modes else [[1280, 720]]
        DISPLAY["num_displays"] = num_disp
        try:
            DISPLAY["display_sizes"] = [list(s) for s in pygame.display.get_desktop_sizes()]
        except Exception:
            DISPLAY["display_sizes"] = []

        def create_window():
            nonlocal w, h
            info = pygame.display.Info()
            w = DISPLAY["width"] or info.current_w
            h = DISPLAY["height"] or info.current_h
            flags = DOUBLEBUF | OPENGL
            disp_idx = DISPLAY.get("display", 0)
            if DISPLAY["fullscreen"]:
                flags |= FULLSCREEN
            os.environ['SDL_VIDEO_WINDOW_POS'] = ''
            if disp_idx > 0:
                try:
                    sizes = pygame.display.get_desktop_sizes()
                    x_offset = sum(s[0] for s in sizes[:disp_idx])
                    os.environ['SDL_VIDEO_WINDOW_POS'] = f'{x_offset},0'
                except Exception:
                    pass
            return pygame.display.set_mode((w, h), flags)

        w, h = 0, 0
        screen = create_window()

        ctx = moderngl.create_context()

        vertex_shader = _load_shader("vertex")

        # Dynamic shader loading from scene registry
        progs = {}
        vaos = {}
        uniform_maps = {}
        vbo = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype='f4').tobytes())

        for scene_name in get_all_scenes():
            sdef = get_scene(scene_name)
            try:
                frag = _load_scene_shader(scene_name)
                p = ctx.program(vertex_shader=vertex_shader, fragment_shader=frag)
                progs[scene_name] = p
                vaos[scene_name] = ctx.simple_vertex_array(p, vbo, 'in_pos')
                uniform_maps[scene_name] = _build_uniform_map(sdef)
                print(f"Shader '{scene_name}' compiled OK")
            except Exception as e:
                print(f"SHADER ERROR ({scene_name}): {e}")

        if not progs:
            print("No shaders compiled, quitting")
            pygame.quit()
            return

        print(f"{len(progs)} shaders compiled")
        active_scene = config.get("scene", "clouds")
        if active_scene not in progs:
            active_scene = next(iter(progs))
        prog = progs[active_scene]
        vao = vaos[active_scene]

        # Blit shader for upscaling low-res FBO + wireframe post-processing
        blit_prog = ctx.program(
            vertex_shader='#version 330\nin vec2 in_pos;out vec2 uv;void main(){uv=in_pos*0.5+0.5;gl_Position=vec4(in_pos,0,1);}',
            fragment_shader="""#version 330
uniform sampler2D tex;
uniform float wireframe;
in vec2 uv;
out vec4 f;
void main(){
    vec4 c=texture(tex,uv);
    if(wireframe>0.01){
        vec2 ts=1.0/textureSize(tex,0);
        float tl=dot(texture(tex,uv+vec2(-ts.x,ts.y)).rgb,vec3(.299,.587,.114));
        float t=dot(texture(tex,uv+vec2(0,ts.y)).rgb,vec3(.299,.587,.114));
        float tr=dot(texture(tex,uv+vec2(ts.x,ts.y)).rgb,vec3(.299,.587,.114));
        float l=dot(texture(tex,uv+vec2(-ts.x,0)).rgb,vec3(.299,.587,.114));
        float r=dot(texture(tex,uv+vec2(ts.x,0)).rgb,vec3(.299,.587,.114));
        float bl=dot(texture(tex,uv+vec2(-ts.x,-ts.y)).rgb,vec3(.299,.587,.114));
        float b=dot(texture(tex,uv+vec2(0,-ts.y)).rgb,vec3(.299,.587,.114));
        float br=dot(texture(tex,uv+vec2(ts.x,-ts.y)).rgb,vec3(.299,.587,.114));
        float gx=tl+2.0*l+bl-tr-2.0*r-br;
        float gy=tl+2.0*t+tr-bl-2.0*b-br;
        float edge=clamp(sqrt(gx*gx+gy*gy)*3.0,0.0,1.0);
        c.rgb=mix(c.rgb,c.rgb*edge*3.0,wireframe);
    }
    f=c;
}""",
        )
        blit_vao = ctx.simple_vertex_array(blit_prog, vbo, 'in_pos')

        fbo = None
        fbo_tex = None
        current_scale = -1.0
        rw, rh = w, h

        def rebuild_fbo(scale):
            nonlocal fbo, fbo_tex, current_scale, rw, rh
            if fbo_tex:
                fbo_tex.release()
                fbo.release()
                fbo = None
                fbo_tex = None
            current_scale = scale
            rw, rh = max(1, int(w * scale)), max(1, int(h * scale))
            fbo_tex = ctx.texture((rw, rh), 4)
            fbo_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
            fbo = ctx.framebuffer(color_attachments=[fbo_tex])
            for p in progs.values():
                try: p['R'].value = (float(rw), float(rh))
                except KeyError: pass
            print(f"Quality: {scale:.0%} ({rw}x{rh} -> {w}x{h})")

        # --- Feedback ping-pong textures ---
        fb_texA = None
        fb_texB = None
        fb_fboA = None
        fb_fboB = None
        fb_flip = False  # which buffer is "previous"

        def rebuild_feedback(tw, th):
            nonlocal fb_texA, fb_texB, fb_fboA, fb_fboB
            for obj in [fb_texA, fb_texB, fb_fboA, fb_fboB]:
                if obj: obj.release()
            fb_texA = ctx.texture((tw, th), 4)
            fb_texA.filter = (moderngl.LINEAR, moderngl.LINEAR)
            fb_texB = ctx.texture((tw, th), 4)
            fb_texB.filter = (moderngl.LINEAR, moderngl.LINEAR)
            fb_fboA = ctx.framebuffer(color_attachments=[fb_texA])
            fb_fboB = ctx.framebuffer(color_attachments=[fb_texB])

        # --- Audio textures (FFT, waveform, spectrogram) ---
        FFT_SIZE = 64
        WAVE_SIZE = 512
        SPECT_ROWS = 64

        audio_fft_tex = ctx.texture((FFT_SIZE, 1), 1, dtype='f1')
        audio_fft_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        audio_wave_tex = ctx.texture((WAVE_SIZE, 1), 1, dtype='f1')
        audio_wave_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        audio_spect_tex = ctx.texture((FFT_SIZE, SPECT_ROWS), 1, dtype='f1')
        audio_spect_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)

        spect_buffer = np.zeros((SPECT_ROWS, FFT_SIZE), dtype=np.uint8)

        # Bind sampler uniforms for all programs
        FEEDBACK_TEX_LOC = 4
        for pname, p in progs.items():
            for uname, loc in [('u_fft', 1), ('u_wave', 2), ('u_spectrogram', 3),
                                ('u_feedback_tex', FEEDBACK_TEX_LOC)]:
                try:
                    p[uname].value = loc
                except KeyError:
                    pass

        def su(name, val):
            try:
                prog[name].value = val
            except KeyError:
                pass

        clock = pygame.time.Clock()
        self.last_time = time.time()
        state_broadcast_timer = 0.0

        while self.running:
            for ev in pygame.event.get():
                if ev.type == QUIT or (ev.type == KEYDOWN and ev.key == K_ESCAPE):
                    self.running = False
                    break

            if st.display_change_pending:
                st.display_change_pending = False
                try:
                    screen = create_window()
                    current_scale = -1.0
                    print(f"Display: {w}x{h} fs={DISPLAY['fullscreen']} disp={DISPLAY.get('display', 0)}")
                except Exception as e:
                    print(f"Display change error: {e}")

            now = time.time()
            dt = now - self.last_time
            self.last_time = now

            new_scene = config.get("scene", "clouds")
            if new_scene in progs and new_scene != active_scene:
                active_scene = new_scene
                prog = progs[active_scene]
                vao = vaos[active_scene]
                prog['R'].value = (float(rw), float(rh))
                print(f"Scene: {active_scene}")

            p = config["params"]
            q = p["quality"]["value"]
            if abs(q - current_scale) > 0.01:
                rebuild_fbo(q)
                rebuild_feedback(rw, rh)

            spd = p["speed"]["value"]
            slow_val = config["triggers"]["slow"]["value"]
            normal_speed = 0.1 + spd * 3.9
            speed_mul = normal_speed * (1.0 - slow_val) + 0.15 * slow_val
            self.t += dt * speed_mul

            # Process LFOs first (they may modulate envelopes)
            st.process_lfos(dt)
            # Process envelopes (may write to triggers/params)
            st.process_envelopes(dt)
            # Process thresholds (after LFOs and envelopes)
            st.process_thresholds()
            # Process attenuators and offsets (after all modulation sources)
            st.process_attenuators()
            st.process_offsets()
            # Decay wire flash states
            st.decay_flashes(dt)
            # Gate-level enforcement for direct gate->trigger routes
            for tname, level in st.trigger_gate_levels.items():
                t = st.find_trigger(tname)
                if t is not None and t["value"] < level:
                    t["value"] = level

            # Per-scene data (needed for both broadcast and uniforms)
            sd = st.get_active_scene_data()

            # Periodic UI state broadcast (~15 fps)
            state_broadcast_timer += dt
            if state_broadcast_timer >= 0.066 and st.connected_ws:
                state_broadcast_timer = 0.0
                state_params = {}
                for k, v in config["params"].items():
                    state_params[k] = round(v["value"], 4)
                state_triggers = {}
                for k, v in config["triggers"].items():
                    state_triggers[k] = round(v["value"], 4)
                for k, v in sd.get("params", {}).items():
                    state_params[k] = round(v["value"], 4)
                for k, v in sd.get("triggers", {}).items():
                    state_triggers[k] = round(v["value"], 4)
                # Wire activity for diagram visualization
                wire_act = {}
                for logic_node in sd.get("logic_nodes", []):
                    lid = logic_node["id"]
                    if logic_node.get("mode", "gate") == "gate" and st.logic_output_gate.get(lid, False):
                        wire_act[f"logic:{lid}"] = 1.0
                for env_node in sd.get("envelope_nodes", []):
                    eid = env_node["id"]
                    est = st.envelope_states.get(eid)
                    if est and est["phase"] != "idle":
                        val = est["value"] * env_node.get("amp", 1.0) * est.get("amp_mod", 1.0)
                        wire_act[f"env:{eid}"] = round(max(0.0, min(1.0, val)), 3)
                for lfo_node in sd.get("lfo_nodes", []):
                    lid = lfo_node["id"]
                    lst = st.lfo_states.get(lid)
                    if lst and lst["running"]:
                        val = lst["value"] * lfo_node.get("amp", 1.0) * lst.get("amp_mod", 1.0)
                        wire_act[f"lfo:{lid}"] = round(max(0.0, min(1.0, val)), 3)
                for thr_node in sd.get("threshold_nodes", []):
                    tid = thr_node["id"]
                    if thr_node.get("mode", "gate") == "trigger":
                        fv = st.node_flash.get(f"thr:{tid}", 0.0)
                        if fv > 0.01:
                            wire_act[f"thr:{tid}"] = round(fv, 3)
                    else:
                        tst = st.threshold_states.get(tid)
                        if tst and tst["above"]:
                            wire_act[f"thr:{tid}"] = 1.0
                for k, v in list(st.node_flash.items()):
                    if v > 0.01 and k not in wire_act:
                        wire_act[k] = round(v, 3)
                for rid, val in st.gate_states.items():
                    if val > 0:
                        wire_act[f"route:{rid}"] = round(val, 3)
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
                st.broadcast_sync({"type": "state", "params": state_params, "triggers": state_triggers, "wires": wire_act})
                # Audio levels for diagram visualization
                if st.audio_node_values or st.audio_device_levels:
                    st.broadcast_sync({"type": "audio_levels", "nodes": {
                        str(k): v for k, v in st.audio_node_values.items()
                    }, "devices": {
                        str(k): round(v, 3) for k, v in st.audio_device_levels.items()
                    }})

            # --- Update audio textures (explicit source from routing) ---
            fft_bands = None
            wave_buf = None
            fft_src = sd.get("shader_fft_source")
            if fft_src and isinstance(fft_src, str):
                if fft_src.startswith("node:"):
                    # Parse node:ID or node:ID:band:X
                    nid = int(fft_src.split(":")[1])
                    av = st.audio_node_values.get(nid, {})
                    fft_bands = av.get("bands")
                elif fft_src.startswith("dev:"):
                    dev_idx = int(fft_src[4:])
                    raw = st.audio_buffers.get(dev_idx)
                    if raw is not None and len(raw) > 0:
                        windowed = raw * np.hanning(len(raw))
                        fft_abs = np.abs(np.fft.rfft(windowed))
                        n_bands = FFT_SIZE
                        fft_len = len(fft_abs)
                        if fft_len >= 2:
                            indices = np.logspace(0, np.log10(fft_len), n_bands + 1, dtype=int)
                            indices = np.clip(indices, 0, fft_len - 1)
                            bands = []
                            for i in range(n_bands):
                                lo, hi = indices[i], max(indices[i] + 1, indices[i + 1])
                                chunk = fft_abs[lo:hi]
                                rms = float(np.sqrt(np.mean(chunk ** 2))) if len(chunk) > 0 else 0.0
                                db = 20 * np.log10(max(rms, 1e-10))
                                bands.append(max(0.0, min(1.0, (db + 60) / 60)))
                            fft_bands = bands
            wave_src = sd.get("shader_wave_source")
            if wave_src and isinstance(wave_src, str):
                if wave_src.startswith("dev:"):
                    dev_idx = int(wave_src[4:])
                    wave_buf = st.audio_buffers.get(dev_idx)
                elif wave_src.startswith("node:"):
                    nid = int(wave_src.split(":")[1])
                    wave_buf = st.audio_buffers.get(nid)

            # FFT texture
            if fft_bands and len(fft_bands) > 0:
                src = np.array(fft_bands, dtype=np.float32)
                x_new = np.linspace(0, len(src) - 1, FFT_SIZE)
                x_old = np.arange(len(src))
                resampled = np.interp(x_new, x_old, src)
                fft_data = np.clip(resampled * 255, 0, 255).astype(np.uint8)
                audio_fft_tex.write(fft_data.tobytes())

            # Waveform texture
            if wave_buf is not None and len(wave_buf) > 0:
                indices = np.linspace(0, len(wave_buf) - 1, WAVE_SIZE).astype(int)
                samples = wave_buf[indices]
                wave_data = np.clip((samples * 0.5 + 0.5) * 255, 0, 255).astype(np.uint8)
                audio_wave_tex.write(wave_data.tobytes())

            # Spectrogram texture (scroll + new row)
            if fft_bands and len(fft_bands) > 0:
                spect_buffer[:-1] = spect_buffer[1:]
                src = np.array(fft_bands, dtype=np.float32)
                x_new = np.linspace(0, len(src) - 1, FFT_SIZE)
                x_old = np.arange(len(src))
                resampled = np.interp(x_new, x_old, src)
                spect_buffer[-1] = np.clip(resampled * 255, 0, 255).astype(np.uint8)
                audio_spect_tex.write(spect_buffer.tobytes())

            # Global uniforms
            su('t', self.t)
            su('fogA', p["fog"]["value"])
            su('zm', p["zoom"]["value"])
            su('grn', p["grain"]["value"])
            su('pulse', config["triggers"]["pulse"]["value"])
            su('flash', config["triggers"]["flash"]["value"])
            su('quake', config["triggers"]["quake"]["value"] * p["quake_amt"]["value"])
            su('tear', config["triggers"]["tear"]["value"] * p["tear_amt"]["value"])
            su('corrupt', config["triggers"]["corrupt"]["value"] * p["corrupt_amt"]["value"])
            su('displace', config["triggers"]["displace"]["value"] * p["displace_amt"]["value"])
            su('noi', config["triggers"]["noise"]["value"] * p["noise_amt"]["value"])
            su('u_kaleido', p.get("kaleido", {}).get("value", 0.0))
            su('u_kaleido_segs', p.get("kaleido_segs", {}).get("value", 0.3))
            su('u_kaleido_rot', p.get("kaleido_rot", {}).get("value", 0.0))
            su('u_kflip', config["triggers"].get("kflip", {}).get("value", 0.0))
            su('u_chromatic', p.get("chromatic", {}).get("value", 0.0))
            su('u_hue_shift', p.get("hue_shift", {}).get("value", 0.0))
            su('u_pixelate', p.get("pixelate", {}).get("value", 0.0))
            su('u_bloom', p.get("bloom", {}).get("value", 0.0))
            su('u_tunnel', p.get("tunnel", {}).get("value", 0.0))
            su('u_mirror', p.get("mirror", {}).get("value", 0.0))
            su('u_spin', p.get("spin", {}).get("value", 0.0))
            su('u_feedback', p.get("feedback", {}).get("value", 0.0))

            # Per-scene uniforms (dynamic from uniform map)
            umap = uniform_maps.get(active_scene, {"params": {}, "triggers": {}})
            for pname, uniform_name in umap["params"].items():
                val = sd.get("params", {}).get(pname, {}).get("value", 0.0)
                su(uniform_name, val)
            for tname, uniform_name in umap["triggers"].items():
                val = sd.get("triggers", {}).get(tname, {}).get("value", 0.0)
                su(uniform_name, val)

            # Desaturation (global param, fallback to scene default)
            desat_val = config.get("params", {}).get("desat", {}).get("value", get_scene(active_scene).get("desat", 1.0))
            su('u_desat', desat_val)

            audio_fft_tex.use(location=1)
            audio_wave_tex.use(location=2)
            audio_spect_tex.use(location=3)

            # Bind previous feedback frame for the shader
            fb_prev_tex = fb_texB if fb_flip else fb_texA
            if fb_prev_tex:
                fb_prev_tex.use(location=FEEDBACK_TEX_LOC)

            fbo.use()
            ctx.viewport = (0, 0, rw, rh)
            ctx.clear()
            vao.render(moderngl.TRIANGLE_STRIP)

            # Copy rendered frame into feedback buffer (ping-pong)
            if fb_fboA and fb_fboB:
                fb_dst_fbo = fb_fboA if fb_flip else fb_fboB
                ctx.copy_framebuffer(fb_dst_fbo, fbo)
                fb_flip = not fb_flip

            ctx.screen.use()
            ctx.viewport = (0, 0, w, h)
            fbo_tex.use(location=0)
            try: blit_prog['wireframe'].value = config["triggers"]["wireframe"]["value"]
            except KeyError: pass
            blit_vao.render(moderngl.TRIANGLE_STRIP)
            pygame.display.flip()
            clock.tick(DISPLAY["fps"])

        pygame.quit()
