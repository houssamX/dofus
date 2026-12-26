"""Capture one non-minimized Dofus window without including covering apps."""
import ctypes
from ctypes import wintypes

import cv2
import numpy as np
import win32gui
import win32ui

_print_window = ctypes.windll.user32.PrintWindow
_print_window.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_print_window.restype = wintypes.BOOL


class BackgroundUnavailable(Exception):
    """Windows could not supply a readable image of the game."""


def capture_background(hwnd, width, height):
    try:
        return _capture(hwnd, width, height)
    except (win32ui.error, win32gui.error) as error:
        raise BackgroundUnavailable from error


def _capture(hwnd, width, height):
    if win32gui.IsIconic(hwnd):
        raise BackgroundUnavailable
    window_dc = win32gui.GetWindowDC(hwnd)
    if not window_dc:
        raise BackgroundUnavailable
    source = memory = bitmap = old_bitmap = None
    try:
        source = win32ui.CreateDCFromHandle(window_dc)
        memory = source.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(source, width, height)
        old_bitmap = memory.SelectObject(bitmap)
        if not _print_window(hwnd, memory.GetSafeHdc(), 2):
            raise BackgroundUnavailable
        pixels = np.frombuffer(bitmap.GetBitmapBits(True), dtype=np.uint8)
        if pixels.size != width * height * 4:
            raise BackgroundUnavailable
        frame = cv2.cvtColor(pixels.reshape(height, width, 4), cv2.COLOR_BGRA2RGB)
        if frame.max() - frame.min() < 5:
            raise BackgroundUnavailable
        return frame
    finally:
        if memory is not None:
            if old_bitmap is not None:
                memory.SelectObject(old_bitmap)
            memory.DeleteDC()
        if bitmap is not None and bitmap.GetHandle():
            win32gui.DeleteObject(bitmap.GetHandle())
        win32gui.ReleaseDC(hwnd, window_dc)
