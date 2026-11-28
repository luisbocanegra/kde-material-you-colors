"""Decide between light and dark mode based on the wallpaper brightness."""

import logging
import math
import os

import numpy as np
from PIL import Image

from kde_material_you_colors.utils import color_utils

# The perceptual lightness (CIE L*, from 0 black to 100 white) of the wallpaper
# is compared against two thresholds. Anything in between is a neutral zone where
# the previous mode is kept, so borderline wallpapers don't flip back and forth.
DEFAULT_DARK_THRESHOLD = 45
DEFAULT_LIGHT_THRESHOLD = 55

# Images are scaled down to this size (in pixels, per side) before measuring
SAMPLE_SIZE = 32

# Plugin name set by WallpaperReader when the color comes from the user config
CUSTOM_COLOR_PLUGIN = "Custom color"

# Directory inside package wallpapers that holds the dark variants.
PACKAGE_DARK_DIR = "/contents/images_dark/"

# Last measured image, avoids reading the file again on every main loop run
_cache = {"key": None, "lightness": None}


def _lightness_from_rgb(rgb):
    """Mean perceptual lightness (CIE L*, 0-100) of an array of sRGB pixels (0-255)"""
    srgb = np.asarray(rgb, dtype=np.float64) / 255.0
    linear = np.where(
        srgb <= 0.04045,
        srgb / 12.92,
        ((srgb + 0.055) / 1.055) ** 2.4,
    )
    # relative luminance (Rec. 709 primaries)
    y = linear @ np.array([0.2126, 0.7152, 0.0722])
    # CIE L*
    lstar = np.where(
        y > 216 / 24389,
        116 * np.cbrt(y) - 16,
        (24389 / 27) * y,
    )
    return float(np.mean(lstar))


def image_lightness(path):
    """Measure the brightness of an image file.

    Args:
        path (str): Path to the image

    Returns:
        float: Lightness between 0 (black) and 100 (white), None if the image
        can't be read
    """
    try:
        stat = os.stat(path)
        key = (path, stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = (path, None, None)

    # also remembers failures so they are logged once and not on every run
    if _cache["key"] == key:
        return _cache["lightness"]

    try:
        with Image.open(path) as img:
            # lets JPEG decoders skip most of the work on big images
            img.draft("RGB", (SAMPLE_SIZE * 4, SAMPLE_SIZE * 4))
            img = img.convert("RGB").resize(
                (SAMPLE_SIZE, SAMPLE_SIZE), Image.Resampling.BOX
            )
            lightness = _lightness_from_rgb(img)
    except Exception as e:
        logging.warning(f"Auto mode: could not measure image '{path}': {e}")
        lightness = None
    else:
        logging.debug(f"Auto mode: lightness {lightness:.1f} for '{path}'")

    _cache["key"] = key
    _cache["lightness"] = lightness
    return lightness


def color_lightness(color):
    """Measure the brightness of a solid color.

    Args:
        color (str): Hex color, e.g. #1a2b3c

    Returns:
        float: Lightness between 0 (black) and 100 (white), None if the color
        is not valid
    """
    try:
        hex_color = color_utils.color2hex(color)
        if hex_color is None:
            return None
        hex_color = hex_color.lstrip("#")
        if len(hex_color) == 3:
            hex_color = "".join(c * 2 for c in hex_color)
        rgb = color_utils.hex2rgb(hex_color)
        return _lightness_from_rgb(rgb)
    except Exception as e:
        logging.warning(f"Auto mode: could not measure color '{color}': {e}")
        return None


def normalize_thresholds(dark_threshold, light_threshold):
    """Make sure the thresholds are usable: numbers between 0 and 100, with the
    dark one not above the light one. Invalid values use the defaults.

    Returns:
        tuple: (dark_threshold, light_threshold)
    """
    try:
        dark = float(dark_threshold)
        light = float(light_threshold)
    except (TypeError, ValueError):
        return DEFAULT_DARK_THRESHOLD, DEFAULT_LIGHT_THRESHOLD
    if not (math.isfinite(dark) and math.isfinite(light)):
        return DEFAULT_DARK_THRESHOLD, DEFAULT_LIGHT_THRESHOLD
    dark = min(max(dark, 0), 100)
    light = min(max(light, 0), 100)
    if dark > light:
        dark, light = light, dark
    return dark, light


def decide(lightness, previous, dark_threshold, light_threshold):
    """Choose light or dark from the measured lightness

    Args:
        lightness (float): Value from 0 to 100
        previous (bool): Mode in use right now, kept inside the neutral zone
        dark_threshold (float): Anything darker than this is dark mode
        light_threshold (float): Anything brighter than this is light mode

    Returns:
        bool: True for light, False for dark, None if inside the neutral zone
        and there is no previous mode
    """
    if lightness > light_threshold:
        return True
    if lightness < dark_threshold:
        return False
    return previous


def is_package_with_dark_variant(source):
    """Package wallpapers that ship dark images are chosen based on the current
    mode, so the current mode would decide the result, not the other way around
    """
    return PACKAGE_DARK_DIR in source


def detect_light(
    wallpaper,
    previous,
    dark_threshold=DEFAULT_DARK_THRESHOLD,
    light_threshold=DEFAULT_LIGHT_THRESHOLD,
):
    """Detect if the current wallpaper is bright (light mode) or dark

    Args:
        wallpaper (WallpaperReader): Current wallpaper
        previous (bool): Mode in use right now (True light, False dark, None unknown)
        dark_threshold (float): Anything darker than this is dark mode (0-100)
        light_threshold (float): Anything brighter than this is light mode (0-100)

    Returns:
        bool: True for light, False for dark, None if it can't be determined
        for this wallpaper
    """
    source = wallpaper.source
    if not source:
        return None

    # color set by the user is the base for the theme, not the wallpaper
    if wallpaper.plugin == CUSTOM_COLOR_PLUGIN:
        return None

    if wallpaper.type == "color":
        lightness = color_lightness(source)
    elif wallpaper.type in ("image", "screenshot"):
        if is_package_with_dark_variant(source):
            return None
        lightness = image_lightness(source)
    else:
        return None

    if lightness is None:
        return None

    dark_threshold, light_threshold = normalize_thresholds(
        dark_threshold, light_threshold
    )
    return decide(lightness, previous, dark_threshold, light_threshold)
