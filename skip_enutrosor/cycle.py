# Dofus cycle. F12 stops immediately; only run with the game visible.
# In Dofus_templates/, use distinct cropped PNGs named <step>_context.png and <step>_target.png.
# Context identifies the screen; target identifies the button or NPC to click.
# Match the visible action in the exit or entry phase. Popups take priority.
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import time, math, random
from threading import Lock

from chasse.interaction import curved_path

import win32con
import win32gui
from auto_end_round.window_capture import BackgroundUnavailable, capture_background
try:
    import cv2, numpy as np
    from PIL import ImageGrab
except ImportError:
    raise SystemExit("Dependencies missing: opencv-python, numpy and Pillow")
try: C.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass
u = C.windll.user32
u.GetForegroundWindow.restype = W.HWND
u.IsWindow.argtypes = [W.HWND]
u.IsWindow.restype = W.BOOL
u.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
u.GetCursorPos.argtypes = [C.POINTER(W.POINT)]
u.SetCursorPos.argtypes = [C.c_int, C.c_int]
u.GetAsyncKeyState.argtypes = [C.c_int]
u.GetAsyncKeyState.restype = C.c_short
ROOT = Path(__file__).resolve().parent / "Dofus_templates"
POPUPS = ("nouveaute", "level", "result")
EXIT_ACTIONS = ("sortir", "exit_npc")
ENTRY_ACTIONS = ("yes", "key", "entry_npc", "door")
NAMES = (*POPUPS, *EXIT_ACTIONS, *ENTRY_ACTIONS, "inside")
THRESHOLD = 0.91
POLL_INTERVAL = 0.03
CLICK_HOLD = 0.02
GAME = None
STOP = None
RUN_LOCK = Lock()


def load_templates():
    data = {}
    for name in NAMES:
        kinds = ("context",) if name == "inside" else ("context", "target")
        paths = [ROOT / (name + "_" + kind + ".png") for kind in kinds]
        if name == "level" and not any(p.exists() for p in paths): continue
        for kind, path in zip(kinds, paths):
            if not path.is_file(): raise SystemExit("Missing image: " + str(path))
            image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if image is None or min(image.shape) < 8 or image.std() < 5:
                raise SystemExit("Invalid or uninformative image: " + str(path))
            if name == "nouveaute":
                # Both supplied crops are zoomed to about twice the usual UI size.
                image = cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            data[(name, kind)] = image
    for kind in ("context", "target"):
        path = ROOT / f"result_{kind}_alt.png"
        image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if image is None or min(image.shape) < 8 or image.std() < 5:
            raise SystemExit("Invalid or missing result template: " + str(path))
        data[("result", kind, "alt")] = image
    return data


def check():
    if (STOP is not None and STOP.is_set()) or u.GetAsyncKeyState(0x7B) & 0x8000:
        raise InterruptedError("Cycle stopped")
    if GAME and not u.IsWindow(GAME):
        raise RuntimeError("Game window closed")


class FocusLost(Exception):
    """Abort a foreground mouse movement if the user switches windows."""


class PointerBusy(Exception):
    """A drag or movement interrupted the approach. Reacquire before clicking."""


def require_foreground():
    check()
    if u.GetForegroundWindow() != GAME:
        raise FocusLost


def screenshot(on_frame=None):
    check()
    r = W.RECT()
    if not u.GetWindowRect(GAME, C.byref(r)):
        raise RuntimeError("Game window not found")
    width, height = r.right - r.left, r.bottom - r.top
    if width <= 0 or height <= 0:
        raise RuntimeError("Invalid game window")
    if u.GetForegroundWindow() == GAME and not win32gui.IsIconic(GAME):
        image = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
        check()
        if u.GetForegroundWindow() == GAME:
            rgb = np.array(image)
            if on_frame is not None and on_frame(GAME, (r.left, r.top, r.right, r.bottom), rgb):
                # An end-turn action invalidates any pending dungeon target.
                raise SceneChanged
            frame = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            return frame, (r.left, r.top)
    try:
        rgb = capture_background(GAME, width, height)
    except BackgroundUnavailable:
        # A game on another monitor can still be visible if PrintWindow fails.
        # Only the turn watcher may use this frame, with a window ownership check.
        if on_frame and not win32gui.IsIconic(GAME):
            box = (r.left, r.top, r.right, r.bottom)
            visible = np.asarray(ImageGrab.grab(bbox=box, all_screens=True).convert("RGB"))
            check()
            if on_frame(GAME, box, visible):
                raise SceneChanged
        raise
    check()
    if on_frame and on_frame(GAME, (r.left, r.top, r.right, r.bottom), rgb, background=True):
        raise SceneChanged
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (r.left, r.top)


# Search a small preview first. Only a candidate verified at native resolution
# may be clicked. Text and world sprites can have different scaling.
COARSE_SCALES = tuple(range(65, 156, 5)) + (111,)


def _candidates(preview, pattern, reduction):
    h, w = pattern.shape
    peaks = []
    sizes = set()
    for percent in COARSE_SCALES:
        check()
        scale = percent / (100 * reduction)
        size = round(w * scale), round(h * scale)
        sw, sh = size
        if size in sizes or sw > preview.shape[1] or sh > preview.shape[0] or min(size) < 3:
            continue
        sizes.add(size)
        small = cv2.resize(pattern, size, interpolation=cv2.INTER_AREA)
        heat = cv2.matchTemplate(preview, small, cv2.TM_CCOEFF_NORMED)
        for _ in range(2):
            _, score, _, (x, y) = cv2.minMaxLoc(heat)
            if score < 0.40 or not math.isfinite(score):
                break
            peaks.append((score, percent, (x + sw / 2) * reduction, (y + sh / 2) * reduction))
            cv2.rectangle(heat, (x - sw // 2, y - sh // 2), (x + sw // 2, y + sh // 2), -1, -1)

    # Nearby scales typically give many matches for the same object.
    centers = []
    for score, percent, cx, cy in sorted(peaks, reverse=True):
        if any(abs(cx - x) < w * 0.25 and abs(cy - y) < h * 0.25
               and abs(percent - size) <= 5 for x, y, size in centers):
            continue
        yield percent, cx, cy
        centers.append((cx, cy, percent))
        if len(centers) >= 8:
            break


def _refine(frame, pattern, percent, cx, cy):
    h, w = pattern.shape
    best = None
    for offset in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5):
        check()
        scale = (percent + offset) / 100
        sw, sh = round(w * scale), round(h * scale)
        x1, y1 = max(0, round(cx - sw / 2) - 8), max(0, round(cy - sh / 2) - 8)
        local = frame[y1:round(cy + sh / 2) + 8, x1:round(cx + sw / 2) + 8]
        if local.shape[0] < sh or local.shape[1] < sw:
            continue
        method = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
        part = cv2.resize(pattern, (sw, sh), interpolation=method)
        heat = cv2.matchTemplate(local, part, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(heat)
        if score >= THRESHOLD and (best is None or score > best[0]):
            best = score, x1 + x, y1 + y, sw, sh
            if score > 0.99:
                break
    return best


def _preview(frame):
    h, w = frame.shape
    reduction = 3 if w <= 1280 else 4
    size = (max(1, round(w / reduction)), max(1, round(h / reduction)))
    return cv2.resize(frame, size, interpolation=cv2.INTER_AREA), reduction


def _lit(frame, box):
    # Correlation alone also accepts a darkened FERMER behind the active modal.
    x, y, w, h = box
    return cv2.countNonZero(cv2.inRange(frame[y:y+h, x:x+w], 205, 255)) >= 4


def locate(frame, *patterns, preview=None, require_lit=False):
    if preview is None:
        preview = _preview(frame)
    small, reduction = preview
    best = None
    for pattern in patterns:
        for candidate in _candidates(small, pattern, reduction):
            if best is not None:
                _, bx, by, bw, bh = best
                _, cx, cy = candidate
                if abs(cx - bx - bw / 2) < bw / 4 and abs(cy - by - bh / 2) < bh / 4:
                    continue
            hit = _refine(frame, pattern, *candidate)
            if hit is None or (require_lit and not _lit(frame, hit[1:])):
                continue
            if best is not None:
                _, bx, by, bw, bh = best
                _, x, y, w, h = hit
                if (abs(x + w / 2 - bx - bw / 2) > max(w, bw) / 2
                        or abs(y + h / 2 - by - bh / 2) > max(h, bh) / 2):
                    return None
            if best is None or hit[0] > best[0]:
                best = hit
    return best[1:] if best else None


def absolute(box, origin):
    if box is None: return None
    x, y, w, h = box
    return x + origin[0], y + origin[1], w, h


# Use the actual answer text, not the width or hover colour of a dialogue row.
DIALOGS = {
    "sortir": ("sortir", ("mercipour", "koffrerie", "peutetresortir")),
    "key": ("donnerlaclefetentrer", ("bonjourbonjour", "fabriquedemallefisk")),
    "yes": ("oui", ("vraimentutiliseruneclef", "utiliseruneclefpourentrer")),
}


def _letters(image):
    return cv2.boundingRect(cv2.threshold(image, 148, 255, cv2.THRESH_BINARY)[1])


def _text_rows(frame):
    # Join letters and words on the same line, keeping separate choices apart.
    white = cv2.threshold(frame, 148, 255, cv2.THRESH_BINARY)[1]
    rows = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((3, 13), np.uint8))
    # The white outlines around the question and answers enclose the text.
    # Include nested contours or the outlines hide every label inside them.
    contours, _ = cv2.findContours(rows, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if 5 <= h <= 30 and w >= 10 and x >= 3 and y >= 3:
            patch = frame[y-3:y+h+3, x-3:x+w+3]
            if cv2.countNonZero(cv2.inRange(patch, 0, 144)) > patch.size * 0.45:
                yield x, y, w, h


def _answer_scale(frame, row, pattern, bounds):
    # Compare only the label. Its final dot may disappear when downscaled.
    x, y, w, h = row
    px, py, pw, ph = bounds
    left, top = max(0, x - 10), max(0, y - 10)
    local = frame[top:y+h+10, left:x+w+18]
    ref = pattern[:, :px+pw+4]
    best = (0, None)
    for percent in range(max(55, round(w / pw * 100) - 9), min(181, round(w / pw * 100) + 25)):
        scale = percent / 100
        scaled = cv2.resize(ref, None, fx=scale, fy=scale)
        part = scaled[round((py-3)*scale):round((py+ph+3)*scale), round((px-3)*scale):]
        if part.shape[0] > local.shape[0] or part.shape[1] > local.shape[1]:
            continue
        score = cv2.matchTemplate(local, part, cv2.TM_CCOEFF_NORMED).max()
        if score > best[0]:
            best = score, scale
            if score > 0.98:
                break
    return best[1] if best[0] >= 0.81 else None


def _above(line, target):
    x, y, w, h = line
    tx, ty, _, th = target
    return (w >= 100 and abs(x - tx) <= max(60, 5 * th)
            and 2 * th <= ty - y <= max(340, 34 * th) and h < th * 2.5)


def _dialog_context(frame, rows, target, pattern, scale):
    # Match just the start of the first line, independent of paragraph wrapping.
    anchor = pattern[:22, :195]
    for x, y, w, h in sorted(rows, key=lambda row: row[1]):
        if not _above((x, y, w, h), target):
            continue
        left, top = max(0, x - 22), max(0, y - 24)
        area = frame[top:y+h+20, left:x+390]
        for percent in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5, -6, 6, -7, 7):
            factor = round(scale * 100 + percent) / 100
            part = cv2.resize(anchor, None, fx=factor, fy=factor)
            ph, pw = part.shape
            if ph > area.shape[0] or pw > area.shape[1]:
                continue
            _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, part, cv2.TM_CCOEFF_NORMED))
            if score >= 0.83:
                return left + dx, top + dy, pw, ph
    return None


def _dialog(name, frame, origin, templates, rows=None):
    pattern = templates[name, "target"]
    px, py, pw, ph = _letters(pattern)
    if rows is None:
        rows = list(_text_rows(frame))
    possible, matches = [], []
    for target in rows:
        x, y, w, h = target
        if not (0.48 <= w / pw <= 1.85 and 0.56 <= (w * ph) / (h * pw) <= 1.45):
            continue
        if not any(_above(row, target) for row in rows):
            continue
        possible.append(target)
        scale = _answer_scale(frame, target, pattern, (px, py, pw, ph))
        if scale:
            matches.append((target, scale))
    if len(matches) > 1:
        return None
    if matches:
        target, scale = matches[0]
        context = _dialog_context(frame, rows, target, templates[name, "context"], scale)
        if context:
            return name, absolute(context, origin), absolute(target, origin)
    if possible:
        return _read_dialog(name, frame, origin, rows, possible)
    return None


def _read_dialog(name, frame, origin, rows, possible):
    # When the font itself changes, read only nearby dialogue lines locally.
    # A short "Oui" by itself must never authorize a click.
    import re
    import unicodedata
    import pytesseract

    answer, phrases = DIALOGS[name]
    candidates = []
    for target in possible:
        x, y, w, h = target
        if frame[y:y+h, x:x+w].max() < 220:
            continue
        above = [row for row in rows if _above(row, target)
                 and frame[row[1]:row[1]+row[3], row[0]:row[0]+row[2]].max() >= 240]
        if not above:
            continue
        # Exclude chat and noisy map images: the answer sits in a dark row.
        strip = frame[y:y+h, x+w+5:x+w+48]
        if strip.size and (np.mean(strip < 145) < 0.85 or strip.std() > 14):
            continue
        candidates.append((target, above))
    if not candidates:
        return None

    default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if default.is_file() and pytesseract.pytesseract.tesseract_cmd == "tesseract":
        pytesseract.pytesseract.tesseract_cmd = str(default)
    # Keep each rendered line separate so that the answer must match exactly.
    ordered = sorted({line for target, above in candidates for line in [target, *above]},
                     key=lambda row: row[1])
    if len(ordered) > 20 or any(w > 1000 for _, _, w, _ in ordered):
        return None
    tiles = []
    for x, y, w, h in ordered:
        image = frame[y-2:y+h+2, x-2:x+w+2]
        zoom = 44 / image.shape[0]
        tile = cv2.resize(255 - image, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
        tiles.append(cv2.normalize(tile, None, 0, 255, cv2.NORM_MINMAX))
    sheet = np.full((len(tiles) * 66, max(tile.shape[1] for tile in tiles) + 40), 255, np.uint8)
    for index, tile in enumerate(tiles):
        sheet[index*66+11:index*66+55, 20:20+tile.shape[1]] = tile
    check()
    try:
        data = pytesseract.image_to_data(sheet, config="--psm 6", timeout=2,
                                         output_type=pytesseract.Output.DICT)
    except (OSError, RuntimeError):
        return None
    check()
    texts = dict.fromkeys(ordered, "")
    for word, y in zip(data["text"], data["top"]):
        plain = unicodedata.normalize("NFKD", word.lower())
        texts[ordered[y // 66]] += re.sub("[^a-z]", "", plain)
    matches = []
    for target, above in candidates:
        if texts[target] != answer:
            continue
        lines = sorted(above, key=lambda row: row[1])
        paragraph = "".join(texts[line] for line in lines)
        if any(phrase in paragraph for phrase in phrases):
            matches.append((name, absolute(lines[0], origin), absolute(target, origin)))
    return matches[0] if len(matches) == 1 else None


def _patterns(templates, name, kind):
    base = templates[name, kind]
    alt = templates.get((name, kind, "alt"))
    if name == "nouveaute" and kind == "target":
        alt = templates.get(("level", "target"))
    if kind == "target" and name in ("door", "entry_npc", "exit_npc"):
        # Exclude animated scenery and the outline highlighted on hover.
        h, w = base.shape
        alt = base[h//5:h-h//5, w//5:w-w//5]
    if kind == "context" and name in ("door", "entry_npc", "inside"):
        # Include "Enutrosor" to distinguish entry from the similar exit title.
        alt = base[:, base.shape[1]//2:] if name == "inside" else base[:, :235]
    return (base,) if alt is None else (base, alt)


def _locate_original(frame, pattern, checkpoint=None):
    """The standalone script matches full templates at native resolution."""
    hits = []
    h, w = pattern.shape
    for scale in (0.65, 0.75, 0.85, 0.95, 1.00, 1.05, 1.15, 1.25, 1.35, 1.45, 1.55):
        check()
        if checkpoint:
            checkpoint()
        sw, sh = round(w * scale), round(h * scale)
        if sw < 8 or sh < 8 or sw > frame.shape[1] or sh > frame.shape[0]:
            continue
        part = cv2.resize(pattern, (sw, sh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
        heat = cv2.matchTemplate(frame, part, cv2.TM_CCOEFF_NORMED)
        for _ in range(2):
            _, score, _, (x, y) = cv2.minMaxLoc(heat)
            if not math.isfinite(score) or score < THRESHOLD:
                break
            hits.append((score, x, y, sw, sh))
            cv2.rectangle(heat, (max(0, x-sw//2), max(0, y-sh//2)), (min(heat.shape[1]-1, x+sw//2), min(heat.shape[0]-1, y+sh//2)), -1, -1)
    if not hits:
        return None
    hits.sort(reverse=True)
    _, bx, by, bw, bh = hits[0]
    for _, x, y, sw, sh in hits[1:]:
        if abs(x+sw/2-bx-bw/2) > max(sw, bw)/2 or abs(y+sh/2-by-bh/2) > max(sh, bh)/2:
            return None
    return bx, by, bw, bh


def _recognize_original(name, frame, origin, templates, checkpoint=None):
    context = _locate_original(frame, templates[name, "context"], checkpoint)
    if context is None:
        return None
    target = _locate_original(frame, templates[name, "target"], checkpoint)
    if target is None:
        return None
    return name, absolute(context, origin), absolute(target, origin)


def _popup(name, frame, origin, templates, preview):
    context = locate(frame, *_patterns(templates, name, "context"),
                     preview=preview, require_lit=True)
    if context is None:
        return None
    target = locate(frame, *_patterns(templates, name, "target"),
                    preview=preview, require_lit=True)
    return name, absolute(context, origin), absolute(target, origin)


def recognize(name, frame, origin, templates, *, preview=None, full_search=True):
    if name in DIALOGS:
        match = _dialog(name, frame, origin, templates)
        if match is None and name == "sortir" and full_search:
            match = _recognize_original(name, frame, origin, templates)
        return match
    if preview is None:
        preview = _preview(frame)
    if name in POPUPS:
        popup = _popup(name, frame, origin, templates, preview)
        return popup if popup and popup[2] else None
    context = locate(frame, *_patterns(templates, name, "context"), preview=preview)
    if context is not None:
        if name == "inside":
            return name, absolute(context, origin), None
        # Prefer a complete exit sprite over a partial match in the scenery.
        if name == "exit_npc":
            target = locate(frame, templates[name, "target"], preview=preview)
            if target is None:
                target = locate(frame, *_patterns(templates, name, "target"), preview=preview)
        else:
            target = locate(frame, *_patterns(templates, name, "target"), preview=preview)
        if target is not None:
            return name, absolute(context, origin), absolute(target, origin)
    if name == "exit_npc" and full_search:
        return _recognize_original(name, frame, origin, templates)
    return None


def _still_visible(frame, origin, box, patterns):
    # Confirm the exact coordinates on a new frame before moving the pointer.
    x, y, w, h = box
    x -= origin[0]
    y -= origin[1]
    if x < 0 or y < 0 or x + w > frame.shape[1] or y + h > frame.shape[0]:
        return False
    area = frame[y:y+h, x:x+w]
    for pattern in patterns:
        method = cv2.INTER_AREA if w < pattern.shape[1] else cv2.INTER_LINEAR
        resized = cv2.resize(pattern, (w, h), interpolation=method)
        if cv2.matchTemplate(area, resized, cv2.TM_CCOEFF_NORMED)[0, 0] >= THRESHOLD:
            return True
    return False


def _confirmed(previous, frame, origin, templates):
    name, context, target = previous
    if name in DIALOGS or name in POPUPS:
        current = recognize(name, frame, origin, templates)
        return bool(current and near(context, current[1]) and near(target, current[2]))
    if not _still_visible(frame, origin, context, _patterns(templates, name, "context")):
        return False
    return target is None or _still_visible(
        frame, origin, target, _patterns(templates, name, "target")
    )


def near(a, b):
    if a is None or b is None:
        return a is None and b is None
    return (
        abs(a[0] + a[2] / 2 - b[0] - b[2] / 2) < max(15, a[2] / 3)
        and abs(a[1] + a[3] / 2 - b[1] - b[3] / 2) < max(15, a[3] / 3)
    )


def scan(frame, origin, templates, entering, *, full_search=False, checkpoint=None):
    """Select one foreground action, including a direct start on the entry map."""
    preview = _preview(frame)
    for name in POPUPS:
        if checkpoint:
            checkpoint()
        if (name, "context") not in templates:
            continue
        popup = _popup(name, frame, origin, templates, preview)
        if popup:
            # An active title without a unique, lit button blocks clicks behind it.
            return popup if popup[2] else None

    rows = list(_text_rows(frame))
    if entering:
        actions = ("inside", *ENTRY_ACTIONS)
    else:
        # A map change can complete before we see Sortir. An entry match
        # switches phases even if the previous action was never observed.
        actions = (*EXIT_ACTIONS, *ENTRY_ACTIONS)
    for name in actions:
        if checkpoint:
            checkpoint()
        if name in DIALOGS:
            event = _dialog(name, frame, origin, templates, rows)
            if not event and name == "sortir":
                # The NPC remains visible behind some wide dialogue layouts.
                # Check both original crops before considering that NPC.
                context = locate(frame, templates[name, "context"], preview=preview)
                if context:
                    target = locate(frame, templates[name, "target"], preview=preview)
                    if target:
                        return name, absolute(context, origin), absolute(target, origin)
                    return _recognize_original(name, frame, origin, templates, checkpoint) if full_search else None
        else:
            event = recognize(name, frame, origin, templates, preview=preview, full_search=False)
        if event:
            return event
    # Keep the standalone matcher for difficult frames, off the common path.
    if full_search and not entering:
        for name in EXIT_ACTIONS:
            event = _recognize_original(name, frame, origin, templates, checkpoint)
            if event:
                return event
    return None


class SceneChanged(RuntimeError):
    """Another action took priority between observation and the click."""


def cursor():
    p = W.POINT()
    if not u.GetCursorPos(C.byref(p)): raise RuntimeError("Cursor unavailable")
    return p.x, p.y


def click_match(match, templates, log):
    check()
    name, context, target = match
    foreground = u.GetForegroundWindow() == GAME
    x, y, w, h = target
    tx = random.randint(x + int(w * 0.35), x + int(w * 0.65))
    ty = random.randint(y + int(h * 0.35), y + int(h * 0.65))
    if foreground:
        move_cursor(tx, ty)

    frame, origin = screenshot()
    # Moving the pointer may coincide with a new popup or a map transition.
    # Re-evaluate the whole phase so a stale click cannot reach the next screen.
    final = scan(frame, origin, templates, name in ENTRY_ACTIONS,
                 full_search=name in EXIT_ACTIONS)
    check()
    if not final or final[0] != name or not near(context, final[1]):
        kind = "Dialogue" if name in DIALOGS else "Screen"
        raise SceneChanged(f"{kind} changed: {name}")
    current = final[2]
    if not near(target, current):
        raise SceneChanged("Target changed: " + name)
    x, y, w, h = current
    if not (x <= tx < x + w and y <= ty < y + h):
        raise SceneChanged("Target moved: " + name)

    if foreground:
        require_foreground()
        # Image verification takes time. Correct any drift since the approach.
        if win32gui.GetAncestor(win32gui.WindowFromPoint((tx, ty)), win32con.GA_ROOT) != GAME:
            raise PointerBusy
        if cursor() != (tx, ty):
            move_cursor(tx, ty, correction=True)
        require_foreground()
        if (mouse_down() or win32gui.GetAncestor(win32gui.WindowFromPoint((tx, ty)),
                                                win32con.GA_ROOT) != GAME
                or cursor() != (tx, ty)):
            raise PointerBusy
        require_foreground()
        u.mouse_event(2, 0, 0, 0, 0)
        try:
            time.sleep(CLICK_HOLD)
        finally:
            u.mouse_event(4, 0, 0, 0, 0)
    else:
        click_background(tx, ty)
    log("Clicked: " + name)


def click_background(x, y):
    check()
    cx, cy = win32gui.ScreenToClient(GAME, (x, y))
    left, top, right, bottom = win32gui.GetClientRect(GAME)
    if not (left <= cx < right and top <= cy < bottom):
        raise RuntimeError("Target outside the game client")
    point = (cy << 16) | (cx & 0xFFFF)
    win32gui.PostMessage(GAME, win32con.WM_MOUSEMOVE, 0, point)
    win32gui.PostMessage(GAME, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, point)
    try:
        time.sleep(CLICK_HOLD)
    finally:
        win32gui.PostMessage(GAME, win32con.WM_LBUTTONUP, 0, point)


def mouse_down():
    return any(u.GetAsyncKeyState(key) & 0x8000 for key in
               (win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_MBUTTON))


def move_cursor(tx, ty, *, correction=False):
    require_foreground()
    start = cursor()
    if start == (tx, ty):
        return
    # Keep the Chasse curve, with a shorter duration for the dungeon sequence.
    path = curved_path(start, (tx, ty))
    duration = min(0.10 if correction else 0.30, sum(step[2] for step in path) * 0.55)
    started = time.monotonic()
    for i, (x, y, _) in enumerate(path, 1):
        # End on the target without sleeping between arrival and the click.
        delay = started + duration * i / len(path) - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        require_foreground()
        if mouse_down():
            raise PointerBusy
        if not u.SetCursorPos(x, y):
            raise RuntimeError("Could not move cursor")


u.mouse_event.argtypes = [W.DWORD, W.DWORD, W.DWORD, W.DWORD, C.c_size_t]

def _watch(templates, log, on_frame=None, turn_enabled=None):
    # Long multi-scale dungeon scans can take seconds. Sample fresh game
    # frames between matches on the same thread, never during a mouse action.
    def checkpoint():
        nonlocal next_turn_check
        if turn_enabled.is_set() and time.monotonic() >= next_turn_check:
            screenshot(on_frame)
            next_turn_check = time.monotonic() + 0.12

    poll_turn = checkpoint if turn_enabled is not None and on_frame else None
    entering = False
    previous = last_click = None
    retry_at = next_full_search = 0.0
    capture_blocked = False
    log("Looking for FERMER, Sortir, the exit NPC or the entrance.")
    while True:
        check()
        try:
            enabled = on_frame and (turn_enabled is None or turn_enabled.is_set())
            frame, origin = screenshot(on_frame) if enabled else screenshot()
            if capture_blocked:
                log("Dofus capture restored. Checking the game screen again.")
                capture_blocked = False
            # Require two frames. Reuse the previous coordinates only for
            # verification. Every click is checked against a fresh phase scan.
            if previous and _confirmed(previous, frame, origin, templates):
                event = previous
            else:
                now = time.monotonic()
                full_search = now >= next_full_search
                next_turn_check = now + 0.12
                event = scan(frame, origin, templates, entering, full_search=full_search,
                             checkpoint=poll_turn)
                if full_search:
                    next_full_search = time.monotonic() + 2.0
                previous = event
                if event is None:
                    time.sleep(POLL_INTERVAL)
                continue

            previous = None
            name = event[0]
            if name == "inside":
                entering = False
                last_click = None
                log("Cycle complete. Watching for the next exit.")
                continue
            if (last_click and last_click[0] == name and near(last_click[2], event[2])
                    and (name in ("key", "yes") or time.monotonic() < retry_at)):
                time.sleep(POLL_INTERVAL)
                continue
            click_match(event, templates, log)
            # Only commit a phase change once input was delivered. A new fight
            # result also recovers a missed inside screen on a slow capture.
            if name in ENTRY_ACTIONS and not entering:
                entering = True
                log("Looking for the door, entry NPC, key or confirmation.")
            elif name == "result":
                entering = False
            last_click = event
            retry_at = time.monotonic() + (0.8 if name in POPUPS else 2.0)
        except BackgroundUnavailable:
            if not capture_blocked:
                log("Waiting for a readable Dofus window. Restore it if minimized.")
            capture_blocked = True
            previous = None
            time.sleep(POLL_INTERVAL)
        except (FocusLost, PointerBusy, SceneChanged):
            previous = None
            time.sleep(POLL_INTERVAL)


def run(window, templates, stop, log, *, on_frame=None, turn_enabled=None):
    global GAME, STOP
    if not RUN_LOCK.acquire(blocking=False):
        raise RuntimeError("A cycle is already running on this PC")
    GAME, STOP = window, stop
    try:
        _watch(templates, log, on_frame, turn_enabled)
    finally:
        GAME, STOP = None, None
        RUN_LOCK.release()
