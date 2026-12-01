#!/usr/bin/env python3
"""Draws the rocket of the Ship tab as a custom SF Symbol: ios/Coconut/Symbols.xcassets/rocket.fill.symbolset.

SF Symbols has no rocket, so the app carries its own. The rocket is drawn upright (y up): a pointed nose, a body that
narrows a little to its base, a round window cut out of it and two swept fins apart from the body. It is then turned
45 degrees to the right, as rocket icons point, and written in the template of the SF Symbols app (writer 138) with
one Regular glyph for each scale. Xcode needs Regular-M and uses the glyph of a scale for every weight. The ink of the
medium glyph is 114 points at 100 points, about as much as hammer.fill, the symbol of the tab before; small and large
follow the ratios of circle.fill (79, 99.5 and 127).

Usage: python3 scripts/rocket-symbol.py [--preview <png>]
"""
import math
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'ios/Coconut/Symbols.xcassets/rocket.fill.symbolset/rocket.fill.svg'
K = 0.5522847498  # the handle of a cubic that draws a quarter circle
MEDIUM = 114.0
GAP = 3.6  # between the body and each fin


def circle(cx, cy, r):
    """A circle against the direction of the outlines, so it cuts a hole with either fill rule."""
    pts = [(cx + r, cy), (cx, cy + r), (cx - r, cy), (cx, cy - r), (cx + r, cy)]
    segs: list[tuple] = [('M', pts[0])]
    for p0, p1 in zip(pts, pts[1:]):
        d0 = (-(p0[1] - cy), p0[0] - cx)
        d1 = (-(p1[1] - cy), p1[0] - cx)
        segs.append(('C', (p0[0] + d0[0] * K, p0[1] + d0[1] * K), (p1[0] - d1[0] * K, p1[1] - d1[1] * K), p1))
    segs.append(('Z',))
    return segs


def mirror(segs):
    """The contour mirrored across the axis of the rocket, drawn backwards so it keeps its direction."""
    pieces, cur, start = [], None, None
    for s in segs:
        if s[0] == 'M':
            cur = start = s[1]
        elif s[0] == 'L':
            pieces.append(('L', cur, s[1]))
            cur = s[1]
        elif s[0] == 'C':
            pieces.append(('C', cur, s[1], s[2], s[3]))
            cur = s[3]
        elif cur != start:
            pieces.append(('L', cur, start))
    m = lambda p: (-p[0], p[1])
    out = []
    for p in reversed(pieces):
        if not out:
            out.append(('M', m(p[-1])))
        out.append(('L', m(p[1])) if p[0] == 'L' else ('C', m(p[3]), m(p[2]), m(p[1])))
    out.append(('Z',))
    return out


def rocket():
    w, wb = 12.5, 9.5  # half the width of the body at the shoulders and at the base
    tip, shoulder, base, r = 49.0, 21.0, -19.0, 3.5
    side = lambda y: w + (wb - w) * (shoulder - y) / (shoulder - base)
    slope = (wb - w) / (shoulder - base)
    body = [('M', (0, tip)),
            ('C', (6.2, tip - 3.4), (w, tip - 13.0), (w, shoulder)),
            ('L', (side(base + r), base + r)),
            ('C', (side(base + r - r * K), base + r - r * K), (wb - r + r * K, base), (wb - r, base)),
            ('L', (-wb + r, base)),
            ('C', (-wb + r - r * K, base), (-side(base + r - r * K), base + r - r * K), (-side(base + r), base + r)),
            ('L', (-w, shoulder)),
            ('C', (-w, tip - 13.0), (-6.2, tip - 3.4), (0, tip)),
            ('Z',)]
    window = circle(0, 14.0, 6.0)
    inner = lambda y: side(y) + GAP * math.sqrt(1 + slope * slope)
    top, low, inner_low = 5.0, -27.0, -20.5
    outer = w + GAP + 11.5
    fin = [('M', (inner(top), top)),
           ('C', (inner(top) + 6.5, top - 3.0), (outer, top - 10.5), (outer, top - 20.0)),
           ('L', (outer, low + 2.4)),
           ('C', (outer, low + 0.4), (outer - 1.8, low - 0.6), (outer - 3.4, low + 0.5)),
           ('L', (inner(inner_low), inner_low)),
           ('Z',)]
    return [body, window, fin, mirror(fin)]


def turned(contours, scale, dx, dy):
    """Turns the rocket 45 degrees to the right, scales it and moves it, with y down as in SVG."""
    c = math.cos(math.radians(45))
    t = lambda p: ((p[0] * c + p[1] * c) * scale + dx, -(-p[0] * c + p[1] * c) * scale + dy)
    return [[s if s[0] == 'Z' else (s[0],) + tuple(t(p) for p in s[1:]) for s in contour] for contour in contours]


def bounds(contours):
    pts = []
    for contour in contours:
        cur: tuple = (0.0, 0.0)
        for s in contour:
            if s[0] in 'ML':
                cur = s[1]
                pts.append(cur)
            elif s[0] == 'C':
                p0, c1, c2, p3 = cur, s[1], s[2], s[3]
                for i in range(1, 33):
                    u = i / 32
                    v = 1 - u
                    pts.append(tuple(v**3 * p0[k] + 3 * v * v * u * c1[k] + 3 * v * u * u * c2[k] + u**3 * p3[k] for k in (0, 1)))
                cur = p3
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def placed(ink):
    """The rocket with an ink box of this size, its margins on both sides, centered on the middle of the cap height."""
    contours = rocket()
    x0, y0, x1, y1 = bounds(turned(contours, 1, 0, 0))
    scale = ink / max(x1 - x0, y1 - y0)
    x0, y0, x1, y1 = bounds(turned(contours, scale, 0, 0))
    margin = 0.09 * ink
    glyph = turned(contours, scale, margin - x0, -35.2295 - (y0 + y1) / 2)
    return glyph, ink + 2 * margin


def path(contours):
    f = lambda v: ('%.3f' % v).rstrip('0').rstrip('.')
    return ''.join('Z' if s[0] == 'Z' else s[0] + ' '.join(f(p[0]) + ' ' + f(p[1]) for p in s[1:])
                   for contour in contours for s in contour)


def template():
    guide = 'fill:none;stroke:#27AAE1;opacity:1;stroke-width:0.5;'
    margin = 'fill:none;stroke:#00AEEF;stroke-width:0.5;opacity:1.0;'
    href = ('M0.993654 0L3.63775 0L29.3281-67.1323L30.0303-67.1323L30.0303-70.459L28.1226-70.459Z'
            'M11.6885-24.4799L46.9815-24.4799L46.2315-26.7285L12.4385-26.7285Z'
            'M55.1196 0L57.7637 0L30.6382-70.459L29.4326-70.459L29.4326-67.1323Z')
    left = 1391.3
    rows = {'S': (696, 600.785, 720.121, MEDIUM * 79 / 99.5), 'M': (1126, 1030.79, 1150.12, MEDIUM),
            'L': (1556, 1460.79, 1580.12, MEDIUM * 127 / 99.5)}
    guides, symbols = [], []
    for scale, (base, y1, y2, ink) in rows.items():
        capline = base - 70.459
        guides.append(f'  <g id="H-reference" style="fill:#27AAE1;stroke:none;" transform="matrix(1 0 0 1 339 {base})">\n'
                      f'   <path d="{href}"/>\n  </g>')
        guides.append(f'  <line id="Baseline-{scale}" style="{guide}" x1="263" x2="3036" y1="{base}" y2="{base}"/>')
        guides.append(f'  <line id="Capline-{scale}" style="{guide}" x1="263" x2="3036" y1="{capline:.3f}" y2="{capline:.3f}"/>')
    for scale, (base, y1, y2, ink) in rows.items():
        glyph, width = placed(ink)
        guides.append(f'  <line id="right-margin-Regular-{scale}" style="{margin}" x1="{left + width:.3f}" x2="{left + width:.3f}" y1="{y1}" y2="{y2}"/>')
        guides.append(f'  <line id="left-margin-Regular-{scale}" style="{margin}" x1="{left}" x2="{left}" y1="{y1}" y2="{y2}"/>')
        symbols.append(f'  <g id="Regular-{scale}" transform="matrix(1 0 0 1 {left} {base})">\n   <path d="{path(glyph)}"/>\n  </g>')
    newline = '\n'
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE svg
PUBLIC "-//W3C//DTD SVG 1.1//EN"
       "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">
<svg version="1.1" xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="3300" height="2200">
 <!--glyph: "", point size: 100.0, font version: "", template writer version: "138.0.0"-->
 <!--The rocket of the Ship tab, written by scripts/rocket-symbol.py, because SF Symbols has no rocket.-->
 <g id="Notes">
  <rect height="2200" id="artboard" style="fill:white;opacity:1" width="3300" x="0" y="0"/>
 </g>
 <g id="Guides">
{newline.join(guides)}
 </g>
 <g id="Symbols">
{newline.join(symbols)}
 </g>
</svg>
'''


def main():
    OUT.write_text(template())
    print(OUT)
    if '--preview' in sys.argv:
        png = sys.argv[sys.argv.index('--preview') + 1]
        glyph, _ = placed(MEDIUM)
        x0, y0, x1, y1 = bounds(glyph)
        pad = 8
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0 - pad} {y0 - pad} {x1 - x0 + 2 * pad} {y1 - y0 + 2 * pad}">'
               f'<rect x="{x0 - pad}" y="{y0 - pad}" width="{x1 - x0 + 2 * pad}" height="{y1 - y0 + 2 * pad}" fill="white"/>'
               f'<path d="{path(glyph)}"/></svg>')
        subprocess.run(['rsvg-convert', '-w', '512', '-h', '512', '-o', png], input=svg.encode(), check=True)
        print(png)


if __name__ == '__main__':
    main()
