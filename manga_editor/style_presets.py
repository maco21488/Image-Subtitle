"""Saved text styles: storage, applying a style to a text box, hotkeys and a readable summary."""

from .i18n import tr
from PyQt6.QtGui import QColor

from .builtin_fonts import DEFAULT_FONT_FAMILY

STYLES_KEY = "saved_styles"
APPLY_SIZE_KEY = "apply_font_size"  # a style without it leaves the font size to the auto-fit
HOTKEY_KEY = "hotkey"  # digit 0-9: Ctrl+Shift+digit applies the style
HOTKEY_DIGITS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 0)  # Ctrl+digit applies the style

_H_ALIGN = {"left": tr("Trái"), "center": tr("Giữa"), "right": tr("Phải"), "justify": tr("Đều hai bên")}
_V_ALIGN = {"top": tr("Trên"), "center": tr("Giữa"), "bottom": tr("Dưới")}


def load_styles(settings):
    return dict(settings.value(STYLES_KEY, {}, type=dict) or {})


def save_styles(settings, styles):
    settings.setValue(STYLES_KEY, styles)


def applies_font_size(preset):
    """Styles saved before the option existed set the size, as they always did."""
    return bool(preset.get(APPLY_SIZE_KEY, True))


def hotkey_of(preset):
    value = preset.get(HOTKEY_KEY)
    try:
        digit = int(value)
    except (TypeError, ValueError):
        return None
    return digit if digit in HOTKEY_DIGITS else None


def hotkey_text(digit):
    return f"Ctrl+{digit}"


def ordered_names(styles):
    """Styles with a hotkey first (1..9, 0), then the rest by name."""
    def key(name):
        digit = hotkey_of(styles[name])
        return (0, HOTKEY_DIGITS.index(digit), "") if digit is not None else (1, 0, name.casefold())

    return sorted(styles, key=key)


def style_for_hotkey(styles, digit):
    return next((name for name, preset in styles.items() if hotkey_of(preset) == digit), None)


def hotkey_owners(styles):
    """{digit: style name} for every hotkey that is assigned."""
    return {hotkey_of(preset): name for name, preset in styles.items() if hotkey_of(preset) is not None}


def assign_hotkey(styles, name, digit):
    """Give `name` the hotkey; whichever style had it loses it. None clears the hotkey of `name`."""
    for other, preset in styles.items():
        if other != name and digit is not None and hotkey_of(preset) == digit:
            preset.pop(HOTKEY_KEY, None)
    preset = styles[name]
    if digit is None:
        preset.pop(HOTKEY_KEY, None)
    else:
        preset[HOTKEY_KEY] = digit


def block_style_data(block, lang_index):
    return {
        "font_family": block.font_family,
        "font_size": int(block.get_font_size(lang_index)),
        "vertical_text": bool(block.get_vertical_text(lang_index)),
        "h_align": getattr(block, "h_align", "center"),
        "v_align": getattr(block, "v_align", "center"),
        "font_bold": bool(getattr(block, "font_bold", False)),
        "font_italic": bool(getattr(block, "font_italic", False)),
        "font_underline": bool(getattr(block, "font_underline", False)),
        "warp_type": getattr(block, "warp_type", "none"),
        "warp_amount": int(getattr(block, "warp_amount", 0)),
        "text_color": QColor(block.text_color).name(),
        "bg_transparent": bool(block.background_transparent),
        "background_color": QColor(block.background_color).name(),
        "background_opacity": float(block.background_opacity),
        "shape": block.shape,
        "corner_radius": int(block.corner_radius),
        "has_outline": bool(block.has_outline),
        "outline_color": QColor(block.outline_color).name(),
        "outline_thickness": int(block.outline_thickness),
        "has_glow": bool(block.has_glow),
        "glow_color": QColor(block.glow_color).name(),
        "glow_thickness": int(block.glow_thickness),
    }


def normalized_style(preset):
    """The preset with every missing field filled in, colours as #rrggbb."""
    return {
        "font_family": preset.get("font_family", DEFAULT_FONT_FAMILY),
        "font_size": int(preset.get("font_size", 12)),
        "vertical_text": bool(preset.get("vertical_text", False)),
        "h_align": preset.get("h_align", "center"),
        "v_align": preset.get("v_align", "center"),
        "font_bold": bool(preset.get("font_bold", False)),
        "font_italic": bool(preset.get("font_italic", False)),
        "font_underline": bool(preset.get("font_underline", False)),
        "warp_type": preset.get("warp_type", "none"),
        "warp_amount": int(preset.get("warp_amount", 0)),
        "text_color": QColor(preset.get("text_color", "#000000")).name(),
        "bg_transparent": bool(preset.get("bg_transparent", True)),
        "background_color": QColor(preset.get("background_color", "#ffffff")).name(),
        "background_opacity": float(preset.get("background_opacity", 1.0)),
        "shape": preset.get("shape", "rectangle"),
        "corner_radius": int(preset.get("corner_radius", 10)),
        "has_outline": bool(preset.get("has_outline", True)),
        "outline_color": QColor(preset.get("outline_color", "#ffffff")).name(),
        "outline_thickness": int(preset.get("outline_thickness", 4)),
        "has_glow": bool(preset.get("has_glow", False)),
        "glow_color": QColor(preset.get("glow_color", "#ffffff")).name(),
        "glow_thickness": int(preset.get("glow_thickness", 10)),
    }


def style_matches_block(preset, block, lang_index):
    """True when the block already looks like the style (the font size only counts when the style sets it)."""
    wanted = normalized_style(preset)
    current = block_style_data(block, lang_index)
    if not applies_font_size(preset):
        wanted["font_size"] = current["font_size"]
    return wanted == current


def apply_style_to_block(block, preset, lang_index):
    """Give the block the style's look; its font size only when the style says so."""
    block.font_family = preset.get("font_family", block.font_family)
    if applies_font_size(preset) and "font_size" in preset:
        block.set_font_size(lang_index, preset["font_size"])
    block.set_vertical_text(lang_index, bool(preset.get("vertical_text", getattr(block, "vertical_text", False))))
    block.h_align = preset.get("h_align", getattr(block, "h_align", "center"))
    block.v_align = preset.get("v_align", getattr(block, "v_align", "center"))
    block.font_bold = bool(preset.get("font_bold", getattr(block, "font_bold", False)))
    block.font_italic = bool(preset.get("font_italic", getattr(block, "font_italic", False)))
    block.font_underline = bool(preset.get("font_underline", getattr(block, "font_underline", False)))
    block.warp_type = preset.get("warp_type", getattr(block, "warp_type", "none"))
    block.warp_amount = int(preset.get("warp_amount", getattr(block, "warp_amount", 0)))
    block.text_color = QColor(preset.get("text_color", block.text_color.name()))
    block.has_outline = preset.get("has_outline", block.has_outline)
    block.outline_color = QColor(preset.get("outline_color", block.outline_color.name()))
    block.outline_thickness = preset.get("outline_thickness", block.outline_thickness)
    block.has_glow = preset.get("has_glow", block.has_glow)
    block.glow_color = QColor(preset.get("glow_color", block.glow_color.name()))
    block.glow_thickness = preset.get("glow_thickness", block.glow_thickness)
    block.background_transparent = preset.get("bg_transparent", block.background_transparent)
    block.background_color = QColor(preset.get("background_color", block.background_color.name()))
    block.background_opacity = preset.get("background_opacity", block.background_opacity)
    block.shape = preset.get("shape", block.shape)
    block.corner_radius = preset.get("corner_radius", block.corner_radius)


def updated_from_block(preset, block, lang_index):
    """The preset re-read from a text box (Word's "Update style to match selection"), keeping its options."""
    fresh = block_style_data(block, lang_index)
    if not applies_font_size(preset):
        fresh["font_size"] = preset.get("font_size", fresh["font_size"])
    result = dict(preset)
    result.update(fresh)
    return result


def describe_style(name, preset):
    """Lines that tell what a style sets, for tooltips and the gallery."""
    data = normalized_style(preset)
    font = data["font_family"]
    flags = [label for key, label in (("font_bold", tr("đậm")), ("font_italic", tr("nghiêng")), ("font_underline", tr("gạch chân"))) if data[key]]
    lines = [name, f"Font: {font}" + (f" ({', '.join(flags)})" if flags else "")]
    lines.append(tr("Cỡ chữ: {0} pt").format(data['font_size']) if applies_font_size(preset) else tr("Cỡ chữ: tự động theo mask"))
    lines.append(tr("Màu chữ: {0}").format(data['text_color'].upper()))
    lines.append(
        tr("Viền: {0}, {1} px").format(data['outline_color'].upper(), data['outline_thickness']) if data["has_outline"] else tr("Viền: tắt")
    )
    lines.append(
        f"Glow: {data['glow_color'].upper()}, {data['glow_thickness']} px" if data["has_glow"] else tr("Glow: tắt")
    )
    if data["bg_transparent"]:
        lines.append(tr("Nền: trong suốt"))
    else:
        lines.append(tr("Nền: {0}, {1}%").format(data['background_color'].upper(), round(data['background_opacity'] * 100)))
    lines.append(
        tr("Căn: {0} / {1}").format(_H_ALIGN.get(data['h_align'], data['h_align']), _V_ALIGN.get(data['v_align'], data['v_align']))
        + (tr(", chữ dọc") if data["vertical_text"] else "")
    )
    digit = hotkey_of(preset)
    lines.append(tr("Phím tắt: {0}").format(hotkey_text(digit)) if digit is not None else tr("Phím tắt: chưa gán"))
    return lines
