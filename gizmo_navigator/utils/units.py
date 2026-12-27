# SPDX-License-Identifier: GPL-3.0-or-later
import math


def speed_text(units, speed):
    # Store Blender units per second. Unit Scale affects presentation only.
    suffix = ""
    if units.system != 'NONE':
        speed *= units.scale_length
        if units.system == 'IMPERIAL':
            speed /= 0.3048
            suffix = " ft/s"
        else:
            suffix = " m/s"
    # Keep very slow nonzero steps distinguishable, even at tiny Unit Scales.
    value = f"{speed:.2g}" if 0 < speed < 0.01 else f"{speed:.2f}".rstrip('0').rstrip('.')
    return value + suffix


def lens_text(units, lens):
    return f"{lens:.3f}" + ("" if units.system == 'NONE' else " mm")


def angle_text(units, angle):
    if units.system_rotation == 'RADIANS':
        return f"{angle:.4f} rad"
    return f"{math.degrees(angle):.2f}°"

_LENGTHS = {
    'KILOMETERS': (1000, 'km'), 'METERS': (1, 'm'), 'CENTIMETERS': (0.01, 'cm'),
    'MILLIMETERS': (0.001, 'mm'), 'MICROMETERS': (0.000001, 'µm'),
    'MILES': (1609.344, 'mi'), 'FEET': (0.3048, 'ft'), 'INCHES': (0.0254, 'in'),
    'THOU': (0.0000254, 'thou'),
}


def height_text(units, height):
    if units.system == 'NONE':
        return f"{height:.2f}".rstrip("0").rstrip(".")
    value = height * units.scale_length
    if units.system == 'METRIC':
        value = round(value, 2)
    fixed = _LENGTHS.get(units.length_unit)
    if fixed and not units.use_separate:
        scale, suffix = fixed
        number = f"{value / scale:.10g}" if units.system == 'METRIC' else f"{value / scale:.4g}"
        return f"{number} {suffix}"
    import bpy
    return bpy.utils.units.to_string(units.system, 'LENGTH', value, precision=8 if units.system == 'METRIC' else 4,
                                     split_unit=units.use_separate).strip()
