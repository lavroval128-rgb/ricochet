#!/usr/bin/env python3
"""Рикошет — уворачивайся мышью от шариков. Запуск: python3 ricochet.py"""

import math
import random
import sqlite3
import sys
import time
import tkinter as tk
from collections import deque
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


WIDTH, HEIGHT = 900, 600
LEFT, TOP, RIGHT, BOTTOM = 24, 80, 876, 542
PLAYER_RADIUS = 6

BG, FIELD, PANEL = "#10171d", "#142128", "#192a31"
EDGE, MUTED, WHITE = "#31444b", "#a4b7b9", "#f2f6ef"
MINT, MINT_LIGHT, CORAL = "#8ff1c0", "#d4ffe5", "#ff8b79"
BUTTON = (188, 385, 378, 431)
CHANGE_MODE_BUTTON = (393, 385, 576, 431)
EPS = 1e-8


@dataclass(frozen=True)
class Mode:
    title: str
    count: int
    min_speed: int
    max_speed: int
    score_slot: int


# В ячейке 1 хранится результат предыдущей версии игры.
MODES = {
    "easy": Mode("Лёгкий", 5, 185, 235, 2),
    "medium": Mode("Средний", 9, 265, 335, 3),
    "hard": Mode("Сложный", 14, 355, 455, 4),
}
MODE_BUTTONS = {key: (188 + i*177, 309, 355 + i*177, 364) for i, key in enumerate(MODES)}


def clamp(value, low, high):
    return max(low, min(value, high))


def inside(x, y, bounds):
    left, top, right, bottom = bounds
    return left <= x <= right and top <= y <= bottom


def format_time(tenths):
    minutes, rest = divmod(tenths, 600)
    return f"{minutes:02d}:{rest // 10:02d},{rest % 10}"


def store_best(slot, tenths=0):
    """Возвращает и при необходимости обновляет рекорд выбранного режима."""
    try:
        path = Path.home() / ".ricochet-score.sqlite3"
        with closing(sqlite3.connect(str(path), timeout=0.25)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS record (id INTEGER PRIMARY KEY, score INTEGER)")
            if tenths:
                db.execute("INSERT OR IGNORE INTO record VALUES (?, 0)", (slot,))
                db.execute("UPDATE record SET score = max(score, ?) WHERE id = ?", (tenths, slot))
            entry = db.execute("SELECT score FROM record WHERE id = ?", (slot,)).fetchone()
            return entry[0] if entry else 0
    except (OSError, RuntimeError, sqlite3.Error):
        return tenths  # Без доступа к файлу рекорд всё равно виден до закрытия игры.


def contact_fraction(x, y, dx, dy, radius):
    """Момент первого касания на отрезке относительного движения двух кругов."""
    gap = x * x + y * y - radius * radius
    if gap <= 0:
        return 0.0
    length_sq = dx * dx + dy * dy
    approach = -(x * dx + y * dy)
    if not length_sq or approach <= 0:
        return None
    discriminant = approach * approach - length_sq * gap
    if discriminant >= 0:
        fraction = gap / (approach + math.sqrt(discriminant))
        if fraction <= 1:
            return fraction
    return None


def time_to_wall(position, velocity, low, high):
    if velocity == 0:
        return math.inf
    wall = high if velocity > 0 else low
    return max(0.0, (wall - position) / velocity)


@dataclass
class Ball:
    x: float
    y: float
    vx: float
    vy: float
    radius: int

    def next_event(self):
        return min(time_to_wall(self.x, self.vx, LEFT + self.radius, RIGHT - self.radius),
                   time_to_wall(self.y, self.vy, TOP + self.radius, BOTTOM - self.radius))

    def move(self, seconds):
        x0, x1 = LEFT + self.radius, RIGHT - self.radius
        y0, y1 = TOP + self.radius, BOTTOM - self.radius
        self.x = clamp(self.x + self.vx * seconds, x0, x1)
        self.y = clamp(self.y + self.vy * seconds, y0, y1)
        if (self.vx < 0 and self.x <= x0 + EPS) or (self.vx > 0 and self.x >= x1 - EPS):
            self.vx = -self.vx
        if (self.vy < 0 and self.y <= y0 + EPS) or (self.vy > 0 and self.y >= y1 - EPS):
            self.vy = -self.vy


class Round:
    def __init__(self, x, y, mode="medium"):
        self.x, self.y = x, y
        self.elapsed = 0.0
        self.mode = mode
        self.balls = []
        for _ in range(MODES[mode].count):
            self.add_ball()

    def add_ball(self):
        preset = MODES[self.mode]
        speed = random.uniform(preset.min_speed, preset.max_speed)
        radius = random.randint(10, 17)
        x0, x1 = LEFT + radius, RIGHT - radius
        y0, y1 = TOP + radius, BOTTOM - radius
        edges = []
        for _ in range(3):
            edges.extend([(x0, random.uniform(y0, y1)), (x1, random.uniform(y0, y1)),
                          (random.uniform(x0, x1), y0), (random.uniform(x0, x1), y1)])
        random.shuffle(edges)
        edges.extend([(x0, y0), (x1, y0), (x0, y1), (x1, y1)])
        safe_distance = speed * 0.7 + radius + PLAYER_RADIUS

        def clearance(point):
            x, y = point
            distance = min(safe_distance, math.hypot(self.x - x, self.y - y))
            spacing = min([65] + [math.hypot(b.x - x, b.y - y) for b in self.balls])
            return distance, spacing

        x, y = max(edges, key=clearance)
        if len(self.balls) % 3 == 2:
            aim_x, aim_y = random.uniform(x0+25, x1-25), random.uniform(y0+25, y1-25)
        else:
            aim_x = clamp(self.x + random.uniform(-115, 115), x0 + 25, x1 - 25)
            aim_y = clamp(self.y + random.uniform(-75, 75), y0 + 25, y1 - 25)
        angle = math.atan2(aim_y - y, aim_x - x)
        self.balls.append(Ball(x, y, speed * math.cos(angle), speed * math.sin(angle),
                               radius))

    def advance(self, seconds, target_x, target_y):
        """Делит движение на прямые участки в моменты отскока от стен."""
        target_x = clamp(target_x, LEFT + PLAYER_RADIUS, RIGHT - PLAYER_RADIUS)
        target_y = clamp(target_y, TOP + PLAYER_RADIUS, BOTTOM - PLAYER_RADIUS)
        remaining = seconds
        while True:
            step = min([remaining] + [b.next_event() for b in self.balls])
            share = step / remaining if remaining else 1.0
            dx, dy = (target_x - self.x) * share, (target_y - self.y) * share
            hits = []
            for ball in self.balls:
                hit = contact_fraction(self.x - ball.x, self.y - ball.y,
                                       dx - ball.vx * step, dy - ball.vy * step,
                                       PLAYER_RADIUS + ball.radius)
                if hit is not None:
                    hits.append(hit)
            fraction = min(hits, default=1.0)
            for ball in self.balls:
                ball.move(step * fraction)
            self.x += dx * fraction
            self.y += dy * fraction
            self.elapsed += step * fraction
            if hits:
                return True
            remaining -= step
            if remaining <= 0:
                return False


class Game:
    def __init__(self, root):
        self.root = root
        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self.font = {"darwin": "Helvetica Neue", "win32": "Segoe UI"}.get(sys.platform, "DejaVu Sans")
        self.mono = {"darwin": "Menlo", "win32": "Consolas"}.get(sys.platform, "DejaVu Sans Mono")
        self.scale, self.ox, self.oy = 1.0, 0.0, 0.0
        self.state = "menu"
        self.round = None
        self.mode = "medium"
        self.bests = {key: store_best(mode.score_slot) for key, mode in MODES.items()}
        self.legacy_best = store_best(1)
        self.new_best = False
        self.trail = deque(maxlen=5)
        self.last_tick = time.perf_counter()
        self.button_id = None
        self.timer_id = None
        self.space_down = False
        self.space_release_id = None

        root.title("Рикошет")
        w = min(WIDTH, max(440, root.winfo_screenwidth() - 64))
        h = min(HEIGHT, max(330, root.winfo_screenheight() - 110))
        root.geometry(f"{w}x{h}")
        root.minsize(min(600, w), min(400, h))
        self.canvas.bind("<Configure>", self.resize)
        self.canvas.bind("<Motion>", self.motion)
        self.canvas.bind("<Leave>", lambda _: self.pause())
        self.canvas.bind("<Button-1>", self.click)
        root.bind("<KeyPress-space>", self.press_space)
        root.bind("<KeyRelease-space>", self.release_space)
        root.bind("<FocusOut>", lambda _: root.after_idle(self.check_focus))
        root.bind("<Unmap>", lambda e: self.pause() if e.widget == root else None)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.redraw()
        self.timer_id = root.after(16, self.tick)

    # Координаты арены общие для графики и физики при любом размере окна.
    def xy(self, *coordinates):
        return tuple(v * self.scale + (self.oy if i % 2 else self.ox)
                     for i, v in enumerate(coordinates))

    def point(self, x, y):
        return (x - self.ox) / self.scale, (y - self.oy) / self.scale

    def line(self, *coords, color, width=1, **options):
        return self.canvas.create_line(*self.xy(*coords), fill=color,
                                       width=width * self.scale, **options)

    def circle(self, x, y, r, fill="", outline="", width=1):
        return self.canvas.create_oval(*self.xy(x-r, y-r, x+r, y+r), fill=fill,
                                       outline=outline, width=width * self.scale)

    def box(self, x0, y0, x1, y1, fill, outline=""):
        return self.canvas.create_rectangle(*self.xy(x0, y0, x1, y1), fill=fill, outline=outline)

    def rounded(self, x0, y0, x1, y1, radius, fill, outline=""):
        r = radius
        points = (x0+r, y0, x1-r, y0, x1, y0, x1, y0+r, x1, y1-r, x1, y1,
                  x1-r, y1, x0+r, y1, x0, y1, x0, y1-r, x0, y0+r, x0, y0)
        return self.canvas.create_polygon(*self.xy(*points), smooth=True, splinesteps=12,
                                          fill=fill, outline=outline, width=self.scale)

    def label(self, x, y, message, size, color=WHITE, *, bold=False, mono=False, anchor="w"):
        font = (self.mono if mono else self.font, -max(1, round(size * self.scale)),
                "bold" if bold else "normal")
        return self.canvas.create_text(*self.xy(x, y), text=message, anchor=anchor,
                                       font=font, fill=color)

    def resize(self, event):
        if event.width <= 1 or event.height <= 1:
            return
        self.pause(redraw=False)
        self.scale = min(event.width / WIDTH, event.height / HEIGHT)
        self.ox = (event.width - WIDTH * self.scale) / 2
        self.oy = (event.height - HEIGHT * self.scale) / 2
        self.redraw()

    def redraw(self):
        self.canvas.delete("all")
        self.button_id = None
        self.ball_views = []
        self.rounded(24, 20, 64, 60, 10, "#243b38")
        self.line(31, 47, 42, 33, 48, 41, 54, 32, color=MINT, width=2.5)
        self.circle(54, 32, 3, MINT)
        self.label(76, 40, "Рикошет", 30, bold=True)
        self.label(609, 24, "ВРЕМЯ", 11, MUTED, bold=True)
        self.clock_id = self.label(608, 47, "", 24, mono=True, bold=True)
        self.line(741, 21, 741, 58, color=EDGE)
        self.label(760, 24, "РЕКОРД", 11, MUTED, bold=True)
        self.label(759, 47, format_time(self.bests[self.mode]), 24, MINT, mono=True, bold=True)
        self.box(LEFT, TOP, RIGHT, BOTTOM, FIELD, EDGE)
        for x in range(46, RIGHT-8, 28):
            for y in range(103, BOTTOM-7, 28):
                self.box(x, y, x+1.35, y+1.35, "#2a3a40")
        for x, direction in ((LEFT, 1), (RIGHT, -1)):
            for y, vertical in ((TOP, 1), (BOTTOM, -1)):
                self.line(x+direction*15, y, x, y, x, y+vertical*15, color="#5e7b7d", width=2)
        self.label(24, 571, "Режим", 14, MUTED)
        self.label(82, 571, MODES[self.mode].title, 15, bold=True)
        self.rounded(719, 558, 796, 583, 6, "#1c2a30", EDGE)
        self.label(757, 570, "Пробел", 13, anchor="center")
        self.label(808, 570, "Пауза", 14, MUTED)
        self.shown_time = None
        if self.round:
            self.make_actors()
            self.paint_actors()
        self.update_hud()
        if self.state == "menu":
            for x, y, r, dx, dy in [(113, 207, 13, -17, 11), (765, 151, 15, 17, -10),
                                    (733, 475, 11, 12, 9), (133, 444, 10, -12, -8)]:
                self.line(x+dx, y+dy, x, y, color="#583b3b", width=r, capstyle="round")
                self.circle(x, y, r, CORAL)
                self.circle(x-r*.28, y-r*.3, r*.22, "#ffcbad")
        if self.state in ("menu", "over"):
            self.draw_card()
        elif self.state == "paused":
            self.draw_pause()
        self.update_cursor(*self.pointer())

    def draw_card(self):
        top = 143 if self.state == "menu" else 189
        self.rounded(168, top+6, 742, 461, 18, "#0e191f")
        self.rounded(162, top, 736, 455, 18, PANEL, "#45605f")
        self.line(190, top+1, 266, top+1, color=MINT if self.state == "menu" else CORAL, width=2)
        if self.state == "menu":
            self.label(187, 183, "Увернись", 35, bold=True)
            self.label(187, 221, "от шариков", 35, bold=True)
            self.label(189, 263, "Веди бирюзовую точку мышью.", 16, MUTED)
            self.line(511, 267, 548, 267, 577, 206, 625, 196, 672, 198,
                      color="#437767", width=2, smooth=True, dash=(4, 5))
            self.line(617, 266, 603, 251, color="#694845", width=15, capstyle="round")
            self.circle(601, 248, 19, CORAL)
            self.circle(596, 242, 4, "#ffd2b3")
            self.circle(670, 198, 17, "", "#3c7465", 1.5)
            self.circle(670, 198, 8, MINT)
            self.circle(669, 197, 3, MINT_LIGHT)
            self.label(189, 294, "Выбери режим", 13, MUTED, bold=True)
            for key, (x0, y0, x1, y1) in MODE_BUTTONS.items():
                chosen = key == self.mode
                self.rounded(x0, y0, x1, y1, 9, "#243f38" if chosen else "#17252c",
                             MINT if chosen else EDGE)
                self.label(x0+13, y0+18, MODES[key].title, 16, MINT if chosen else WHITE, bold=True)
                self.label(x0+13, y0+39, f"{MODES[key].count} шариков", 13, MUTED)
                if chosen:
                    self.line(x1-25, y0+18, x1-21, y0+22, x1-14, y0+14, color=MINT, width=2)
            if self.legacy_best:
                self.label(396, 408, f"Рекорд до обновления  {format_time(self.legacy_best)}", 13, MUTED)
            caption = "Начать игру"
        else:
            self.label(187, 231, "Раунд окончен", 29, bold=True)
            self.label(185, 287, format_time(self.score()), 46, mono=True, bold=True)
            note = "Новый рекорд!  ·  " if self.new_best else ""
            self.label(189, 338, note + MODES[self.mode].title + " режим", 17, MINT if self.new_best else MUTED)
            for radius, color in ((56, "#394349"), (41, "#554448"), (28, "#85554e")):
                self.circle(603, 288, radius, "", color, 1.5)
            self.circle(603, 288, 15, CORAL)
            self.circle(598, 283, 3.5, "#ffd2b3")
            x0, y0, x1, y1 = CHANGE_MODE_BUTTON
            self.rounded(x0, y0, x1, y1, 9, "#203038", EDGE)
            self.label((x0+x1)/2, (y0+y1)/2, "Сменить режим", 16, anchor="center")
            caption = "Ещё раз"
        x0, y0, x1, y1 = BUTTON
        self.button_id = self.rounded(x0, y0, x1, y1, 9, MINT)
        self.label(x0+18, (y0+y1)/2, caption, 17, "#11251c", bold=True)
        self.line(x1-35, y0+23, x1-19, y0+23, color="#183c2b", width=2)
        self.line(x1-25, y0+17, x1-19, y0+23, x1-25, y0+29, color="#183c2b", width=2)

    def make_actors(self):
        self.trail_ids = [self.circle(0, 0, 1, color) for color in
                          ("#284039", "#315346", "#3e6956", "#548a6c", "#75af8b")]
        self.ball_views = [(self.line(0, 0, 1, 1, color="#654242", width=b.radius, capstyle="round"),
                            self.circle(0, 0, 1, CORAL), self.circle(0, 0, 1, "#ffcfb3"))
                           for b in self.round.balls]
        self.player_halo = self.circle(0, 0, 10, outline="#4d896e")
        self.player_body = self.circle(0, 0, PLAYER_RADIUS, MINT_LIGHT, MINT)

    def set_circle(self, item, x, y, radius):
        self.canvas.coords(item, *self.xy(x-radius, y-radius, x+radius, y+radius))

    def paint_actors(self):
        game = self.round
        for ball, (streak, body, highlight) in zip(game.balls, self.ball_views):
            x, y, r = ball.x, ball.y, ball.radius
            tail = r * 1.35 / math.hypot(ball.vx, ball.vy)
            tail_x = clamp(x - ball.vx * tail, LEFT + r/2, RIGHT - r/2)
            tail_y = clamp(y - ball.vy * tail, TOP + r/2, BOTTOM - r/2)
            self.canvas.coords(streak, *self.xy(tail_x, tail_y, x, y))
            self.set_circle(body, x, y, r)
            self.set_circle(highlight, x-r*.28, y-r*.30, r*.22)
        for i, (item, (x, y)) in enumerate(zip(self.trail_ids, self.trail)):
            self.set_circle(item, x, y, 1.3 + i * .65)
        self.set_circle(self.player_halo, game.x, game.y, 10)
        self.set_circle(self.player_body, game.x, game.y, PLAYER_RADIUS)

    def score(self):
        return int(self.round.elapsed * 10 + EPS) if self.round else 0

    def update_hud(self):
        score = self.score()
        if score != self.shown_time:
            self.canvas.itemconfigure(self.clock_id, text=format_time(score))
            self.shown_time = score

    def draw_pause(self):
        game = self.round
        y = 436 if game.y < (TOP + BOTTOM) / 2 else 104
        self.rounded(214, y, 686, y+82, 12, PANEL, "#58766c")
        self.label(450, y+25, "Пауза", 23, bold=True, anchor="center")
        self.label(450, y+55, "Нажми на свою точку, чтобы продолжить.", 16, MUTED, anchor="center")
        self.circle(game.x, game.y, 17, outline=MINT, width=2)

    def pointer(self):
        x, y = self.canvas.winfo_pointerxy()
        return self.point(x - self.canvas.winfo_rootx(), y - self.canvas.winfo_rooty())

    def near_player(self, x, y):
        return math.hypot(x - self.round.x, y - self.round.y) <= 19

    def update_cursor(self, x, y):
        if self.state == "play":
            cursor = "none"
        elif self.state == "paused":
            cursor = "hand2" if self.near_player(x, y) else ""
        else:
            hover = inside(x, y, BUTTON)
            self.canvas.itemconfigure(self.button_id, fill="#b9ffd8" if hover else MINT)
            other_buttons = MODE_BUTTONS.values() if self.state == "menu" else (CHANGE_MODE_BUTTON,)
            cursor = "hand2" if hover or any(inside(x, y, b) for b in other_buttons) else ""
        if str(self.canvas["cursor"]) != cursor:
            self.canvas.configure(cursor=cursor)

    def start(self, x, y):
        self.round = Round(x, y, self.mode)
        self.trail = deque([(x, y)] * 5, maxlen=5)
        self.state = "play"
        self.last_tick = time.perf_counter()
        self.redraw()

    def pause(self, redraw=True):
        if self.state == "play":
            self.state = "paused"
            if redraw:
                self.redraw()

    def resume(self, x, y):
        if inside(x, y, (LEFT, TOP, RIGHT, BOTTOM)) and self.near_player(x, y):
            self.state = "play"
            self.last_tick = time.perf_counter()
            self.redraw()
            self.sync(x, y)

    def sync(self, x, y):
        now = time.perf_counter()
        dt = now - self.last_tick
        self.last_tick = now
        if dt > 0.5:  # После сна компьютера раунд продолжится с паузы.
            self.pause()
            return
        if self.round.advance(dt, x, y):
            score = self.score()
            old_best = self.bests[self.mode]
            best = max(old_best, store_best(MODES[self.mode].score_slot, score))
            self.bests[self.mode] = best
            self.new_best = score > old_best and score == best
            self.state = "over"
            self.redraw()

    def motion(self, event):
        x, y = self.point(event.x, event.y)
        if self.state == "play":
            self.sync(x, y)
            if not inside(x, y, (LEFT, TOP, RIGHT, BOTTOM)):
                self.pause()
        else:
            self.update_cursor(x, y)

    def click(self, event):
        self.canvas.focus_set()
        x, y = self.point(event.x, event.y)
        if self.state in ("menu", "over") and inside(x, y, BUTTON):
            self.start(x, y)
        elif self.state == "menu":
            for key, bounds in MODE_BUTTONS.items():
                if inside(x, y, bounds):
                    self.mode = key
                    self.bests[key] = max(self.bests[key], store_best(MODES[key].score_slot))
                    self.redraw()
                    break
        elif self.state == "over" and inside(x, y, CHANGE_MODE_BUTTON):
            self.round = None
            self.state = "menu"
            self.redraw()
        elif self.state == "paused":
            self.resume(x, y)

    def press_space(self, _):
        if self.space_release_id is not None:
            self.root.after_cancel(self.space_release_id)
            self.space_release_id = None
        if self.space_down:
            return
        self.space_down = True
        if self.state == "play":
            self.pause()
        elif self.state == "paused":
            self.resume(*self.pointer())

    def release_space(self, _):
        # В X11 автоповтор клавиши приходит как отпускание и нажатие подряд.
        if self.space_release_id is not None:
            self.root.after_cancel(self.space_release_id)
        self.space_release_id = self.root.after_idle(self.clear_space)

    def clear_space(self):
        self.space_down = False
        self.space_release_id = None

    def check_focus(self):
        if self.root.focus_displayof() is None:
            self.clear_space()
            self.pause()

    def tick(self):
        if self.state == "play":
            self.sync(self.round.x, self.round.y)
            if self.state == "play":
                self.trail.append((self.round.x, self.round.y))
                self.paint_actors()
                self.update_hud()
        self.timer_id = self.root.after(16, self.tick)

    def close(self):
        if self.round and self.score() > self.bests[self.round.mode]:
            store_best(MODES[self.round.mode].score_slot, self.score())
        if self.timer_id is not None:
            self.root.after_cancel(self.timer_id)
        self.root.destroy()


def main():
    root = tk.Tk()
    Game(root)
    root.mainloop()


if __name__ == "__main__":
    main()
