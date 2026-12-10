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
LEVEL_SECONDS, MAX_LEVEL = 10, 9

BG, FIELD, PANEL = "#10171d", "#142128", "#192a31"
EDGE, MUTED, WHITE = "#31444b", "#a4b7b9", "#f2f6ef"
MINT, MINT_LIGHT, CORAL = "#8ff1c0", "#d4ffe5", "#ff8b79"
BUTTON = (209, 353, 403, 399)
EPS = 1e-8


def clamp(value, low, high):
    return max(low, min(value, high))


def inside(x, y, bounds):
    left, top, right, bottom = bounds
    return left <= x <= right and top <= y <= bottom


def format_time(tenths):
    minutes, rest = divmod(tenths, 600)
    return f"{minutes:02d}:{rest // 10:02d},{rest % 10}"


def store_best(tenths):
    """Сохраняет лучший результат, даже если открыты два окна игры."""
    try:
        path = Path.home() / ".ricochet-score.sqlite3"
        with closing(sqlite3.connect(str(path), timeout=0.25)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS record (id INTEGER PRIMARY KEY, score INTEGER)")
            db.execute("INSERT OR IGNORE INTO record VALUES (1, 0)")
            db.execute("UPDATE record SET score = max(score, ?) WHERE id = 1", (tenths,))
            return db.execute("SELECT score FROM record WHERE id = 1").fetchone()[0]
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
    warning: float = 0.0

    def next_event(self):
        if self.warning > 0:
            return self.warning
        return min(time_to_wall(self.x, self.vx, LEFT + self.radius, RIGHT - self.radius),
                   time_to_wall(self.y, self.vy, TOP + self.radius, BOTTOM - self.radius))

    def move(self, seconds):
        if self.warning > 0:
            self.warning = max(0.0, self.warning - seconds)
            return
        x0, x1 = LEFT + self.radius, RIGHT - self.radius
        y0, y1 = TOP + self.radius, BOTTOM - self.radius
        self.x = clamp(self.x + self.vx * seconds, x0, x1)
        self.y = clamp(self.y + self.vy * seconds, y0, y1)
        if (self.vx < 0 and self.x <= x0 + EPS) or (self.vx > 0 and self.x >= x1 - EPS):
            self.vx = -self.vx
        if (self.vy < 0 and self.y <= y0 + EPS) or (self.vy > 0 and self.y >= y1 - EPS):
            self.vy = -self.vy


class Round:
    def __init__(self, x, y):
        self.x, self.y = x, y
        self.elapsed = 0.0
        self.level = 1
        self.balls = []
        for _ in range(3):
            self.add_ball(warning=0.0)

    def add_ball(self, warning):
        radius = random.randint(10, 17)
        x0, x1 = LEFT + radius, RIGHT - radius
        y0, y1 = TOP + radius, BOTTOM - radius
        edges = [(x0, random.uniform(y0, y1)), (x1, random.uniform(y0, y1)),
                 (random.uniform(x0, x1), y0), (random.uniform(x0, x1), y1)]
        random.shuffle(edges)

        def clearance(point):
            x, y = point
            return min([math.hypot(self.x - x, self.y - y) / 175] +
                       [math.hypot(b.x - x, b.y - y) / 75 for b in self.balls])

        # После перемешивания любая достаточно свободная сторона равноправна.
        x, y = max(edges, key=lambda p: min(1.0, clearance(p)))
        aim_x = clamp(self.x + random.uniform(-115, 115), x0 + 25, x1 - 25)
        aim_y = clamp(self.y + random.uniform(-75, 75), y0 + 25, y1 - 25)
        angle = math.atan2(aim_y - y, aim_x - x)
        speed = random.uniform(135, 165) + 13 * (self.level - 1)
        self.balls.append(Ball(x, y, speed * math.cos(angle), speed * math.sin(angle),
                               radius, warning))

    def raise_level(self):
        self.level += 1
        for ball in self.balls:
            factor = min(1.075, 340 / math.hypot(ball.vx, ball.vy))
            ball.vx *= factor
            ball.vy *= factor
        self.add_ball(warning=1.0)

    def advance(self, seconds, target_x, target_y):
        """Делит движение на прямые участки в моменты отскока и появления шаров."""
        target_x = clamp(target_x, LEFT + PLAYER_RADIUS, RIGHT - PLAYER_RADIUS)
        target_y = clamp(target_y, TOP + PLAYER_RADIUS, BOTTOM - PLAYER_RADIUS)
        remaining = seconds
        while True:
            until_level = (max(0.0, self.level * LEVEL_SECONDS - self.elapsed)
                           if self.level < MAX_LEVEL else math.inf)
            step = min(remaining, until_level, *(b.next_event() for b in self.balls))
            share = step / remaining if remaining else 1.0
            dx, dy = (target_x - self.x) * share, (target_y - self.y) * share
            hits = []
            for ball in self.balls:
                if ball.warning == 0:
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
            if step == until_level:
                self.raise_level()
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
        self.best = store_best(0)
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
        self.label(759, 47, format_time(self.best), 24, MINT, mono=True, bold=True)
        self.box(LEFT, TOP, RIGHT, BOTTOM, FIELD, EDGE)
        for x in range(46, RIGHT-8, 28):
            for y in range(103, BOTTOM-7, 28):
                self.box(x, y, x+1.35, y+1.35, "#2a3a40")
        for x, direction in ((LEFT, 1), (RIGHT, -1)):
            for y, vertical in ((TOP, 1), (BOTTOM, -1)):
                self.line(x+direction*15, y, x, y, x, y+vertical*15, color="#5e7b7d", width=2)
        level = self.round.level if self.round else 1
        self.level_id = self.label(24, 571, f"Уровень {level}", 14, bold=True)
        self.box(121, 569, 219, 573, "#2b3c42")
        self.progress = self.box(121, 569, 121, 573, MINT)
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
        self.rounded(187, 176, 717, 427, 18, "#0e191f")
        self.rounded(181, 170, 711, 421, 18, PANEL, "#45605f")
        self.line(210, 171, 286, 171, color=MINT if self.state == "menu" else CORAL, width=2)
        if self.state == "menu":
            self.label(207, 214, "Увернись", 39, bold=True)
            self.label(207, 256, "от шариков", 39, bold=True)
            self.label(209, 306, "Веди бирюзовую точку мышью.", 16, MUTED)
            self.label(209, 329, "Одно касание — и раунд окончен.", 16, MUTED)
            self.line(500, 324, 548, 324, 569, 257, 614, 244, 656, 247,
                      color="#437767", width=2, smooth=True, dash=(4, 5))
            self.line(608, 312, 594, 297, color="#694845", width=15, capstyle="round")
            self.circle(592, 294, 19, CORAL)
            self.circle(587, 288, 4, "#ffd2b3")
            self.circle(651, 247, 17, "", "#3c7465", 1.5)
            self.circle(651, 247, 8, MINT)
            self.circle(650, 246, 3, MINT_LIGHT)
            caption = "Начать игру"
        else:
            self.label(209, 213, "Столкновение", 29, bold=True)
            self.label(206, 269, format_time(self.score()), 46, mono=True, bold=True)
            note = "Новый рекорд!" if self.new_best else "Твоё время в этом раунде"
            self.label(209, 316, note, 17, MINT if self.new_best else MUTED)
            for radius, color in ((56, "#394349"), (41, "#554448"), (28, "#85554e")):
                self.circle(603, 288, radius, "", color, 1.5)
            self.circle(603, 288, 15, CORAL)
            self.circle(598, 283, 3.5, "#ffd2b3")
            caption = "Ещё раз"
        x0, y0, x1, y1 = BUTTON
        self.button_id = self.rounded(x0, y0, x1, y1, 9, MINT)
        self.label(x0+18, (y0+y1)/2, caption, 17, "#11251c", bold=True)
        self.line(x1-35, y0+23, x1-19, y0+23, color="#183c2b", width=2)
        self.line(x1-25, y0+17, x1-19, y0+23, x1-25, y0+29, color="#183c2b", width=2)

    def make_actors(self):
        self.trail_ids = [self.circle(0, 0, 1, color) for color in
                          ("#284039", "#315346", "#3e6956", "#548a6c", "#75af8b")]
        self.player_halo = self.circle(0, 0, 10, outline="#4d896e")
        self.player_body = self.circle(0, 0, PLAYER_RADIUS, MINT_LIGHT, MINT)
        self.canvas.addtag_withtag("player", self.player_halo)
        self.canvas.addtag_withtag("player", self.player_body)

    def set_circle(self, item, x, y, radius):
        self.canvas.coords(item, *self.xy(x-radius, y-radius, x+radius, y+radius))

    def paint_actors(self):
        game = self.round
        for i, ball in enumerate(game.balls):
            warned = ball.warning > 0
            if i == len(self.ball_views) or self.ball_views[i][0] != warned:
                if i < len(self.ball_views):
                    for item in self.ball_views[i][1:]:
                        self.canvas.delete(item)
                if warned:
                    view = (True, self.circle(0, 0, 1, outline=CORAL, width=1.6),
                            self.circle(0, 0, 3, CORAL))
                else:
                    view = (False, self.line(0, 0, 1, 1, color="#654242", width=ball.radius,
                                             capstyle="round"),
                            self.circle(0, 0, 1, CORAL), self.circle(0, 0, 1, "#ffcfb3"))
                self.ball_views[i:i+1] = [view]
                self.canvas.tag_raise("player")
            view = self.ball_views[i]
            x, y, r = ball.x, ball.y, ball.radius
            if warned:
                self.set_circle(view[1], x, y, r * (0.65 + 0.35 * abs(math.cos(ball.warning * 9))))
                self.set_circle(view[2], x, y, 2.5)
            else:
                tail = r * 1.35 / math.hypot(ball.vx, ball.vy)
                tail_x = clamp(x - ball.vx * tail, LEFT + r/2, RIGHT - r/2)
                tail_y = clamp(y - ball.vy * tail, TOP + r/2, BOTTOM - r/2)
                self.canvas.coords(view[1], *self.xy(tail_x, tail_y, x, y))
                self.set_circle(view[2], x, y, r)
                self.set_circle(view[3], x-r*.28, y-r*.30, r*.22)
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
            if self.round:
                game = self.round
                progress = 1 if game.level == MAX_LEVEL else game.elapsed % LEVEL_SECONDS / LEVEL_SECONDS
                self.canvas.coords(self.progress, *self.xy(121, 569, 121 + 98*progress, 573))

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
            cursor = "hand2" if hover else ""
        if str(self.canvas["cursor"]) != cursor:
            self.canvas.configure(cursor=cursor)

    def start(self, x, y):
        self.round = Round(x, y)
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
        level = self.round.level
        if self.round.advance(dt, x, y):
            score = self.score()
            old_best = self.best
            self.best = max(old_best, store_best(score))
            self.new_best = score > old_best and score == self.best
            self.state = "over"
            self.redraw()
        elif self.round.level != level:
            self.canvas.itemconfigure(self.level_id, text=f"Уровень {self.round.level}")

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
        if self.round and self.score() > self.best:
            store_best(self.score())
        if self.timer_id is not None:
            self.root.after_cancel(self.timer_id)
        self.root.destroy()


def main():
    root = tk.Tk()
    Game(root)
    root.mainloop()


if __name__ == "__main__":
    main()
