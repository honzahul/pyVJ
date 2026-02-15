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

_SHADER_DIR = Path(__file__).parent.parent / "shaders"


def _load_shader(name):
    return (_SHADER_DIR / f"{name}.glsl").read_text()


class RenderEngine:
    def __init__(self):
        self.running = True
        self.t = 0
        self.last_time = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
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
        shader_sources = {
            "clouds": _load_shader("clouds"),
            "city": _load_shader("city"),
            "forest": _load_shader("forest"),
            "planet": _load_shader("planet"),
        }
        progs = {}
        vaos = {}
        vbo = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype='f4').tobytes())
        for name, frag in shader_sources.items():
            try:
                p = ctx.program(vertex_shader=vertex_shader, fragment_shader=frag)
                progs[name] = p
                vaos[name] = ctx.simple_vertex_array(p, vbo, 'in_pos')
                print(f"Shader '{name}' compiled OK")
            except Exception as e:
                print(f"SHADER ERROR ({name}): {e}")

        if not progs:
            pygame.quit()
            return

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

        def su(name, val):
            try:
                prog[name].value = val
            except KeyError:
                pass

        clock = pygame.time.Clock()
        self.last_time = time.time()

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

            spd = p["speed"]["value"]
            slow_val = config["triggers"]["slow"]["value"]
            normal_speed = 0.1 + spd * 1.2
            speed_mul = normal_speed * (1.0 - slow_val) + 0.15 * slow_val
            self.t += dt * speed_mul

            # Process LFOs first (they may modulate envelopes)
            st.process_lfos(dt)
            # Process envelopes (may write to triggers/params)
            st.process_envelopes(dt)
            # Gate-level enforcement for direct gate->trigger routes
            for tname, level in st.trigger_gate_levels.items():
                if tname in config["triggers"] and config["triggers"][tname]["value"] < level:
                    config["triggers"][tname]["value"] = level

            su('t', self.t)
            su('fogA', p["fog"]["value"])
            su('zm', p["zoom"]["value"])
            su('grn', p["grain"]["value"])
            su('pulse', config["triggers"]["pulse"]["value"])
            su('flash', config["triggers"]["flash"]["value"])
            su('quake', config["triggers"]["quake"]["value"])
            su('tear', config["triggers"]["tear"]["value"])
            su('corrupt', config["triggers"]["corrupt"]["value"])
            su('displace', config["triggers"]["displace"]["value"])
            su('noi', config["triggers"]["noise"]["value"])
            su('cloudcover', p["cloudcover"]["value"])
            su('cloudspeed', p["cloudspeed"]["value"])
            su('edgeglow', p["edgeglow"]["value"])
            su('edgepulse', config["triggers"]["edgepulse"]["value"])
            su('edgespeed', p["edgespeed"]["value"])
            su('orbs', config["triggers"]["orbs"]["value"])
            su('orbspeed', p["orbspeed"]["value"])
            su('rays', config["triggers"]["rays"]["value"])
            su('morph', p["morph"]["value"])

            fbo.use()
            ctx.viewport = (0, 0, rw, rh)
            ctx.clear()
            vao.render(moderngl.TRIANGLE_STRIP)
            ctx.screen.use()
            ctx.viewport = (0, 0, w, h)
            fbo_tex.use(location=0)
            try: blit_prog['wireframe'].value = config["triggers"]["wireframe"]["value"]
            except KeyError: pass
            blit_vao.render(moderngl.TRIANGLE_STRIP)
            pygame.display.flip()
            clock.tick(DISPLAY["fps"])

        pygame.quit()
