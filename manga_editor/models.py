from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor


class TextBlock:
    def __init__(self, rect, text):
        self.rect = QRectF(rect)
        self.text = text
        self.selected = False
        self.angle = 0.0
        self.font_family = "Comic Sans MS"
        self.font_size = 12
        self.vertical_text = False
        self.h_align = "center"  # left | center | right | justify
        self.v_align = "center"  # top | center | bottom
        self.font_bold = False
        self.font_italic = False
        self.font_underline = False
        self.warp_type = "none"  # none | arc
        self.warp_amount = 0
        self.perspective_enabled = False
        self.perspective_corners = [
            [0.0, 0.0],
            [1.0, 0.0],
            [1.0, 1.0],
            [0.0, 1.0],
        ]
        self.background_transparent = True
        self.background_color = QColor(255, 255, 255)
        self.background_opacity = 1.0
        self.shape = "rectangle"
        self.corner_radius = 10  # For rounded rectangles
        self.text_color = QColor(0, 0, 0)
        self.has_outline = True
        self.outline_color = QColor(255, 255, 255)
        self.outline_thickness = 4
        self.has_glow = False
        self.glow_color = QColor(255, 255, 255)
        self.glow_thickness = 10
        self.translations = []
        self.mask_rects = []  # Original tight text bboxes for masking [x,y,w,h]
        self.mask_polygons = []  # Vector mask contours [[[x,y], ...], ...]
        self.mask_fill_color = "#FFFFFF"  # Fill color used when masking source text
        # Render mode for text relative to mask polygons:
        # 0 = always visible (on top)
        # 1 = show text OUTSIDE the mask (mask hides inside area)
        # 2 = show text INSIDE the mask (only text within polygon visible)
        self.text_render_mode = 0
        # Rich text: HTML content per display slot (0=original, 1=trans1, 2=trans2)
        # None means use plain text; non-None means use HTML for rendering
        self.html_text = {}  # {0: "<b>hello</b>", 1: "...", ...}
        
    def to_dict(self):
        return {
            'rect': [self.rect.x(), self.rect.y(), self.rect.width(), self.rect.height()],
            'text': self.text,
            'angle': float(self.angle),
            'font_family': self.font_family,
            'font_size': int(self.font_size),
            'vertical_text': bool(self.vertical_text),
            'h_align': self.h_align,
            'v_align': self.v_align,
            'font_bold': bool(self.font_bold),
            'font_italic': bool(self.font_italic),
            'font_underline': bool(self.font_underline),
            'warp_type': self.warp_type,
            'warp_amount': int(self.warp_amount),
            'perspective_enabled': bool(self.perspective_enabled),
            'perspective_corners': self.perspective_corners,
            'background_transparent': bool(self.background_transparent),
            'background_color': self.background_color.name(),
            'background_opacity': float(self.background_opacity),
            'shape': self.shape,
            'corner_radius': int(self.corner_radius),
            'text_color': self.text_color.name(),
            'has_outline': bool(self.has_outline),
            'outline_color': self.outline_color.name(),
            'outline_thickness': int(self.outline_thickness),
            'has_glow': bool(self.has_glow),
            'glow_color': self.glow_color.name(),
            'glow_thickness': int(self.glow_thickness),
            'translations': self.translations,
            'mask_rects': self.mask_rects,
            'mask_polygons': self.mask_polygons,
            'mask_fill_color': self.mask_fill_color,
            'text_render_mode': int(self.text_render_mode),
            'html_text': self.html_text,
        }

    @classmethod
    def from_dict(cls, data):
        rect = QRectF(*data['rect'])
        block = cls(rect, data.get('text', ''))
        block.angle = float(data.get('angle', 0.0))
        block.font_family = data.get('font_family', "Comic Sans MS")
        block.font_size = int(data.get('font_size', 12))
        block.vertical_text = bool(data.get('vertical_text', False))
        block.h_align = data.get('h_align', "center")
        block.v_align = data.get('v_align', "center")
        block.font_bold = bool(data.get('font_bold', False))
        block.font_italic = bool(data.get('font_italic', False))
        block.font_underline = bool(data.get('font_underline', False))
        block.warp_type = data.get('warp_type', "none")
        block.warp_amount = int(data.get('warp_amount', 0))
        block.perspective_enabled = bool(data.get('perspective_enabled', False))
        raw_corners = data.get('perspective_corners', block.perspective_corners)
        if isinstance(raw_corners, list) and len(raw_corners) == 4:
            normalized = []
            for item in raw_corners:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    normalized.append([float(item[0]), float(item[1])])
            if len(normalized) == 4:
                block.perspective_corners = normalized
        block.background_transparent = bool(data.get('background_transparent', False))
        block.background_color = QColor(data.get('background_color', "#FFFFFF"))
        block.background_opacity = float(data.get('background_opacity', 1.0))
        block.shape = data.get('shape', "rectangle")
        block.corner_radius = int(data.get('corner_radius', 10))
        block.text_color = QColor(data.get('text_color', "#000000"))
        block.has_outline = bool(data.get('has_outline', True))
        block.outline_color = QColor(data.get('outline_color', "#FFFFFF"))
        block.outline_thickness = int(data.get('outline_thickness', 4))
        block.has_glow = bool(data.get('has_glow', False))
        block.glow_color = QColor(data.get('glow_color', "#FFFFFF"))
        block.glow_thickness = int(data.get('glow_thickness', 10))
        block.translations = data.get('translations', []) if isinstance(data.get('translations', []), list) else []
        block.mask_rects = data.get('mask_rects', [])
        raw_polygons = data.get('mask_polygons', [])
        normalized_polygons = []
        if isinstance(raw_polygons, list):
            for poly in raw_polygons:
                if not isinstance(poly, list):
                    continue
                normalized_poly = []
                for point in poly:
                    if isinstance(point, (list, tuple)) and len(point) == 2:
                        normalized_poly.append([float(point[0]), float(point[1])])
                if len(normalized_poly) >= 3:
                    normalized_polygons.append(normalized_poly)
        block.mask_polygons = normalized_polygons
        block.mask_fill_color = str(data.get('mask_fill_color', "#FFFFFF"))
        block.text_render_mode = int(data.get('text_render_mode', 0))
        raw_html = data.get('html_text', {})
        if isinstance(raw_html, dict):
            block.html_text = {int(k): str(v) for k, v in raw_html.items() if v}
        else:
            block.html_text = {}
        return block
