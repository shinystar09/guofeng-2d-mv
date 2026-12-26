"""Lightweight deterministic GPU stage; data starts at top-left, premultiplied alpha throughout."""

import moderngl as gl
import numpy as np
from PIL import Image

QUAD = """#version 330
out vec2 uv;
void main(){
    uv=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
    gl_Position=vec4(uv*2.-1.,0.,1.);
}"""
PROJECT = """
uniform vec4 lens;
uniform float focal;
vec4 project(vec3 w){
    float k=1.-w.z/focal;
    return vec4((w.xy-lens.xy)*lens.zw,-w.z/(5.*focal),k);
}
"""


def grid(nx, ny):
    a = np.arange(nx * ny, dtype="i4").reshape(ny, nx)[:-1, :-1].flatten()
    return (a[:, None] + np.array([0, 1, nx, 1, nx + 1, nx], dtype="i4")).tobytes()


def uniform(prog, **props):
    for name, x in props.items():
        if name not in prog:
            continue
        if isinstance(x, np.ndarray) and x.ndim == 2:
            prog[name].write(x.T.astype("f4").tobytes())
        elif np.ndim(x) > 0:
            prog[name].value = tuple(x)
        else:
            prog[name].value = float(x) if not isinstance(x, int) else x


class Mesh:
    """Vertices arranged in rows; dynamic order stays fixed during the shot."""

    def __init__(self, c, v, f, layout, attributes, verts, idx=None):
        self.c = c
        self.program = c.program(vertex_shader=v, fragment_shader=f)
        self.vbo = c.buffer(np.ascontiguousarray(verts, "f4").tobytes())
        self.ibo = c.buffer(idx) if idx is not None else None
        self.vao = c.vertex_array(
            self.program, [(self.vbo, layout, *attributes)], index_buffer=self.ibo
        )

    def stream(self, data):
        self.vbo.write(np.ascontiguousarray(data, "f4").tobytes())

    def draw(self, n=-1, count=1, mode=gl.TRIANGLES, **kw):
        uniform(self.program, **kw)
        self.vao.render(mode=mode, vertices=n, instances=count)

    def free(self):
        for a in [self.vbo, self.ibo, self.vao, self.program]:
            if a is not None:
                a.release()


class Pass:
    def __init__(self, c, frag):
        self.program = c.program(vertex_shader=QUAD, fragment_shader=frag)
        self.vao = c.vertex_array(self.program, [])

    def draw(self, **kw):
        uniform(self.program, **kw)
        self.vao.render(vertices=3)

    def free(self):
        self.program.release()
        self.vao.release()


class Stage:
    def __init__(self, size, ctx=None):
        self.c = ctx if ctx is not None else gl.create_standalone_context(require=330)
        self.size = tuple(size)
        self.refs = []
        self.info = self.c.info["GL_RENDERER"]
        self.screen = self.target(size, "f2")
        self.out = self.target(size, "f1")
        self.display = Pass(
            self.c,
            """#version 330
in vec2 uv; uniform sampler2D image; out vec4 color;
void main(){color=vec4(texture(image,uv).rgb,1.);}""",
        )
        self.refs.append(self.display)

    def target(self, size, dtype="f2"):
        a = self.c.texture(size, 4, dtype=dtype)
        a.repeat_x = a.repeat_y = False
        f = self.c.framebuffer([a])
        self.refs.extend([a, f])
        return f

    def texture(self, path, alpha=True):
        with Image.open(path) as im:
            im = im.convert("RGBA")
            if alpha and im.getextrema()[3][0] == 255:
                raise ValueError(f"No alpha channel in {path}")
            if im.getextrema()[3][1] == 0:
                raise ValueError(f"Invisible texture {path}")
            # GPU texture filtering is performed on premultiplied values.
            b = self.c.texture(im.size, 4, im.convert("RGBa").tobytes())
        b.repeat_x = b.repeat_y = False
        b.build_mipmaps()
        b.filter = gl.LINEAR_MIPMAP_LINEAR, gl.LINEAR
        self.refs.append(b)
        return b

    def quad(self, f):
        o = Pass(self.c, f)
        self.refs.append(o)
        return o

    def mesh(self, *args):
        o = Mesh(self.c, *args)
        self.refs.append(o)
        return o

    def blend(self, kind="over"):
        if kind == "off":
            self.c.disable(gl.BLEND)
        else:
            self.c.enable(gl.BLEND)
            self.c.blend_func = gl.ONE, gl.ONE if kind == "add" else gl.ONE_MINUS_SRC_ALPHA

    def begin(self):
        self.screen.use()
        self.screen.clear(0.0, 0.0, 0.0, 1.0)
        self.blend("off")

    def read(self, src=None):
        self.blend("off")
        self.out.use()
        (src or self.screen).color_attachments[0].use(0)
        self.display.draw(image=0)
        return self.out.read(components=3, alignment=1)

    def close(self):
        self.release_from(0)

    def release_from(self, marker):
        for ref in self.refs[marker:][::-1]:
            ref.free() if hasattr(ref, "free") else ref.release()
        del self.refs[marker:]
