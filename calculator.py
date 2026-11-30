"""
Liquid Glass Calculator
Requires:  pip install pillow
Run:       python glass_calculator.py

The glass look is rendered with Pillow (backdrop + frosted card + translucent
pill buttons) and drawn on a tk.Canvas, so it looks the same on every machine.
"""

import ast
import ctypes
import operator
import re
import tkinter as tk

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageTk

# Crisp rendering on high-DPI Windows screens (must happen before Tk starts)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

# ---------------- LAYOUT (design units, scaled by DPI) ----------------

W, H = 420, 630
CARD = (29, 48, 391, 564)
CARD_R = 30
DISPLAY = (43, 103, 378, 216)
DISPLAY_R = 26

BTN_X0, BTN_W, BTN_PITCH_X = 43, 78, 86
BTN_Y0, BTN_H, BTN_PITCH_Y = 236, 52, 63.5

ROWS = [
    ["AC", "⌫", "%", "÷"],
    ["7", "8", "9", "×"],
    ["4", "5", "6", "−"],
    ["1", "2", "3", "+"],
    ["0", ".", "="],
]
OPS = "+−×÷"

FONT = "Segoe UI"
TEXT = "#FFFFFF"
MUTED = "#9AA5BD"


# ---------------- IMAGE HELPERS ----------------

def make_backdrop(w, h):
    """Dark blue 'wallpaper' with a red glow bottom-left and a light sweep top-right."""
    bg = (8, 12, 26)
    layer = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(layer)
    d.polygon([(w * 0.50, 0), (w, 0), (w, h * 0.50), (w * 0.60, h * 0.32)], fill=(38, 64, 122))
    d.ellipse([w * 0.15, h * 0.12, w * 1.25, h * 0.78], fill=(24, 40, 88))
    d.ellipse([-w * 0.70, h * 0.22, w * 0.45, h * 0.72], fill=(5, 8, 18))
    d.ellipse([-w * 0.55, h * 0.64, w * 0.55, h * 1.20], fill=(132, 30, 52))
    d.ellipse([w * 0.40, h * 0.86, w * 1.30, h * 1.35], fill=(30, 54, 118))
    layer = layer.filter(ImageFilter.GaussianBlur(w * 0.085))

    # soft light ridge in the top-right, like the wallpaper in the mockup
    edge = Image.new("L", (w, h), 0)
    ImageDraw.Draw(edge).arc(
        [w * 0.45, -h * 0.30, w * 1.60, h * 0.30], start=20, end=160, fill=130, width=max(2, w // 180)
    )
    edge = edge.filter(ImageFilter.GaussianBlur(max(1, w // 260)))
    layer.paste((150, 190, 255), mask=edge)
    return layer


def _rr(w, h, r, inset=0, ss=4):
    m = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(m).rounded_rectangle(
        [inset * ss, inset * ss, w * ss - 1 - inset * ss, h * ss - 1 - inset * ss],
        radius=max(r - inset, 0) * ss,
        fill=255,
    )
    return m


def rr_mask(w, h, r):
    return _rr(w, h, r).resize((w, h), Image.LANCZOS)


def ring_mask(w, h, r, bw):
    ring = ImageChops.subtract(_rr(w, h, r), _rr(w, h, r, inset=bw))
    return ring.resize((w, h), Image.LANCZOS)


def v_alpha(w, h, a_top, a_bot):
    grad = Image.linear_gradient("L").resize((w, h))  # black (top) -> white (bottom)
    return grad.point(lambda v: int((a_top + (a_bot - a_top) * v / 255) * 255))


def make_glass(base, box, r, a_top, a_bot, border, bw=1, blur=0, fill=None):
    """Return an RGBA 'glass' tile cut from `base` at `box`."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    img = base.crop(box).convert("RGB")
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))

    white = Image.new("RGB", (w, h), (255, 255, 255))

    if fill:  # coloured gradient glass (the = key)
        c1, c2 = fill
        hgrad = Image.linear_gradient("L").rotate(90).resize((w, h))
        colored = Image.composite(Image.new("RGB", (w, h), c2), Image.new("RGB", (w, h), c1), hgrad)
        img = Image.blend(img, colored, 0.93)

    img = Image.composite(white, img, v_alpha(w, h, a_top, a_bot))

    ring = ring_mask(w, h, r, bw).point(lambda v: int(v * border))
    img = Image.composite(white, img, ring)

    out = img.convert("RGBA")
    out.putalpha(rr_mask(w, h, r))
    return out


def lighten(c, k):
    return tuple(min(255, int(v + (255 - v) * k)) for v in c)


# ---------------- SCENE ----------------

def button_layout():
    """[(label, kind, (x0, y0, x1, y1) in design units)]"""
    out = []
    for r, row in enumerate(ROWS):
        for c, label in enumerate(row):
            span = 2 if label == "0" else 1
            col = c + 1 if (r == 4 and c > 0) else c
            x0 = BTN_X0 + col * BTN_PITCH_X
            x1 = x0 + BTN_W + (BTN_PITCH_X if span == 2 else 0)
            y0 = BTN_Y0 + r * BTN_PITCH_Y
            kind = "equals" if label == "=" else "op" if label in OPS else "fn" if label in ("AC", "⌫", "%") else "num"
            out.append((label, kind, (x0, y0, x1, y0 + BTN_H)))
    return out


def build_scene(S):
    p = lambda v: int(round(v * S))
    pb = lambda box: tuple(p(v) for v in box)

    w, h = p(W), p(H)
    backdrop = make_backdrop(w, h)
    base = backdrop.copy()

    # frosted card
    cb = pb(CARD)
    card = make_glass(backdrop, cb, p(CARD_R), 0.10, 0.04, 0.30, bw=max(1, p(1)), blur=p(14))
    base.paste(card, cb[:2], card)

    # display well
    db = pb(DISPLAY)
    disp = make_glass(base, db, p(DISPLAY_R), 0.07, 0.02, 0.20, bw=max(1, p(1)), blur=p(3))
    base.paste(disp, db[:2], disp)

    buttons = button_layout()

    # soft red glow under the = key
    for label, kind, box in buttons:
        if kind == "equals":
            bx = pb(box)
            glow = Image.new("L", (w, h), 0)
            pad = p(4)
            ImageDraw.Draw(glow).rounded_rectangle(
                [bx[0] - pad, bx[1] - pad, bx[2] + pad, bx[3] + pad], radius=p(BTN_H / 2 + 4), fill=255
            )
            glow = glow.filter(ImageFilter.GaussianBlur(p(9))).point(lambda v: int(v * 0.45))
            base.paste((240, 50, 82), mask=glow)

    EQ1, EQ2 = (240, 66, 86), (168, 58, 112)
    styles = {  # (a_top, a_bot, border)
        "num": (0.10, 0.03, 0.22),
        "fn": (0.13, 0.05, 0.24),
        "op": (0.18, 0.09, 0.26),
        "equals": (0.20, 0.0, 0.40),
    }

    tiles = []
    for label, kind, box in buttons:
        bx = pb(box)
        r = (bx[3] - bx[1]) // 2
        a_top, a_bot, bd = styles[kind]
        states = {}
        for name, boost in (("normal", 0.0), ("hover", 0.07), ("press", 0.15)):
            if kind == "equals":
                fill = (lighten(EQ1, boost * 2), lighten(EQ2, boost * 2))
                tile = make_glass(base, bx, r, a_top, a_bot, bd, bw=max(1, p(1)), fill=fill)
            else:
                tile = make_glass(base, bx, r, a_top + boost, a_bot + boost, bd + boost, bw=max(1, p(1)))
            states[name] = tile
        tiles.append((label, kind, bx, states))

    return base, tiles


# ---------------- CALCULATOR LOGIC ----------------

OPERATIONS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def safe_calculate(expr):
    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATIONS:
            return OPERATIONS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPERATIONS:
            return OPERATIONS[type(node.op)](ev(node.operand))
        raise ValueError("Invalid expression")

    return ev(ast.parse(expr, mode="eval"))


def evaluate(expr):
    e = expr.replace("×", "*").replace("÷", "/").replace("−", "-")
    e = e.rstrip("+-*/")
    result = safe_calculate(e)
    if isinstance(result, float):
        if result.is_integer() and abs(result) < 1e15:
            result = int(result)
        else:
            return f"{result:.10g}".replace("-", "−")
    return str(result).replace("-", "−")


def pretty(expr):
    return re.sub(r"(?<=[\d.)])([+−×÷])", r" \1 ", expr)


# ---------------- APP ----------------

class GlassCalculator:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Calculator")
        self.root.resizable(False, False)

        self.S = self.root.winfo_fpixels("1i") / 96
        self.p = lambda v: int(round(v * self.S))
        self.root.geometry(f"{self.p(W)}x{self.p(H)}")
        self.root.configure(bg="#080C1A")

        self.expr = ""
        self.hist = ""
        self.done = False
        self.error = False

        self.canvas = tk.Canvas(
            self.root, width=self.p(W), height=self.p(H), highlightthickness=0, bd=0, bg="#080C1A"
        )
        self.canvas.pack()

        base, tiles = build_scene(self.S)
        self._base = ImageTk.PhotoImage(base)
        self.canvas.create_image(0, 0, image=self._base, anchor="nw")

        self._imgs = []
        self._draw_header()
        self._draw_display()
        self._draw_buttons(tiles)
        self.refresh()

        self.root.bind("<Key>", self.on_key)
        self.root.update_idletasks()
        self.style_titlebar()

    # ----- drawing -----
    def font(self, px, weight="normal", family=FONT):
        return (family, -self.p(px), weight)

    def _draw_header(self):
        c, p = self.canvas, self.p
        # tiny calculator icon, top-left of the card
        x, y, s = 49, 66, 26
        icon = make_glass(
            Image.new("RGB", (p(W), p(H)), (40, 48, 70)),
            (0, 0, p(s), p(s)), p(7), 0.10, 0.02, 0.30,
        )
        self._icon = ImageTk.PhotoImage(icon)
        c.create_image(p(x), p(y), image=self._icon, anchor="nw")
        for dx, dy, ch, col in ((7, 8, "+", TEXT), (19, 8, "−", TEXT), (7, 19, "×", TEXT)):
            c.create_text(p(x + dx), p(y + dy), text=ch, fill=col, font=self.font(10, "bold"))
        c.create_rectangle(p(x + 14), p(y + 14), p(x + 25), p(y + 25), fill="#E0405A", outline="")
        c.create_text(p(x + 19.5), p(y + 19.5), text="=", fill=TEXT, font=self.font(10, "bold"))
        c.create_text(p(78), p(y + s / 2), text="Calculator", fill=MUTED, anchor="w", font=self.font(12))

    def _draw_display(self):
        p = self.p
        right = p(372)
        self.hist_id = self.canvas.create_text(
            right, p(131), text="", fill=MUTED, anchor="e", font=self.font(20)
        )
        self.main_id = self.canvas.create_text(
            right, p(177), text="0", fill=TEXT, anchor="e", font=self.font(56)
        )

    def _draw_buttons(self, tiles):
        c = self.canvas
        for i, (label, kind, bx, states) in enumerate(tiles):
            imgs = {k: ImageTk.PhotoImage(v) for k, v in states.items()}
            self._imgs.append(imgs)
            tag = f"btn{i}"
            img_id = c.create_image(bx[0], bx[1], image=imgs["normal"], anchor="nw", tags=tag)

            if label == "⌫":
                font = self.font(22, "normal", "Segoe UI Symbol")
            elif kind == "fn":
                font = self.font(19)
            else:
                font = self.font(26)
            c.create_text(
                (bx[0] + bx[2]) // 2 if label != "0" else bx[0] + self.p(40),
                (bx[1] + bx[3]) // 2,
                text=label, fill=TEXT, font=font, tags=tag,
            )

            c.tag_bind(tag, "<Enter>", lambda e, a=img_id, im=imgs: (c.itemconfig(a, image=im["hover"]), c.config(cursor="hand2")))
            c.tag_bind(tag, "<Leave>", lambda e, a=img_id, im=imgs: (c.itemconfig(a, image=im["normal"]), c.config(cursor="")))
            c.tag_bind(tag, "<ButtonPress-1>", lambda e, a=img_id, im=imgs: c.itemconfig(a, image=im["press"]))
            c.tag_bind(
                tag, "<ButtonRelease-1>",
                lambda e, a=img_id, im=imgs, l=label: (c.itemconfig(a, image=im["hover"]), self.press(l)),
            )

    def refresh(self):
        if self.error:
            main = "Error"
        else:
            main = pretty(self.expr) if self.expr else "0"
        n = max(len(main), 1)
        size = min(56, 320 / (0.56 * n))
        self.canvas.itemconfig(self.main_id, text=main, font=self.font(max(size, 22)))
        self.canvas.itemconfig(self.hist_id, text=pretty(self.hist))

    # ----- behaviour -----
    def press(self, label):
        if self.error:
            self.expr, self.hist, self.error, self.done = "", "", False, False

        if label.isdigit() or label == ".":
            if self.done:
                self.expr, self.done = "", False
            if label == ".":
                last = re.split(r"[+−×÷]", self.expr)[-1]
                if "." in last:
                    return
                if last == "":
                    label = "0."
            self.expr += label

        elif label in OPS:
            self.done = False
            if not self.expr:
                if label == "−":
                    self.expr = "−"
            elif self.expr[-1] in OPS:
                if len(self.expr) > 1 or label == "−":
                    self.expr = self.expr[:-1] + label
            else:
                self.expr += label

        elif label == "AC":
            self.expr, self.hist, self.done = "", "", False

        elif label == "⌫":
            self.expr = self.expr[:-1]
            self.done = False

        elif label == "%":
            if self.expr:
                try:
                    value = float(evaluate(self.expr).replace("−", "-")) / 100
                    self.hist = f"{pretty(self.expr.rstrip('+−×÷'))} %"
                    self.expr = evaluate(repr(value))
                    self.done = True
                except Exception:
                    self.error = True

        elif label == "=":
            if self.expr:
                try:
                    res = evaluate(self.expr)
                    self.hist = self.expr.rstrip("+−×÷")
                    self.expr, self.done = res, True
                except Exception:
                    self.error = True
                    self.expr = self.hist = ""

        self.refresh()

    def on_key(self, e):
        ch, ks = e.char, e.keysym
        if ch and ch in "0123456789.":
            self.press(ch)
        elif ch in ("+", "-", "*", "/"):
            self.press({"+": "+", "-": "−", "*": "×", "/": "÷"}[ch])
        elif ch == "%":
            self.press("%")
        elif ks in ("Return", "KP_Enter") or ch == "=":
            self.press("=")
        elif ks == "BackSpace":
            self.press("⌫")
        elif ks in ("Escape", "Delete"):
            self.press("AC")

    # ----- Windows 11 title bar to match the glass look -----
    def style_titlebar(self):
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            dwm = ctypes.windll.dwmapi

            def setattr_(attr, value):
                v = ctypes.c_int(value)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

            setattr_(20, 1)                                   # dark mode title bar
            setattr_(35, (26 << 16) | (12 << 8) | 8)          # caption colour  (#080C1A)
            setattr_(34, (26 << 16) | (12 << 8) | 8)          # border colour
            setattr_(36, 0x00FFFFFF)                          # caption text
        except Exception:
            pass  # older Windows / non-Windows: just keep the default bar

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    GlassCalculator().run()