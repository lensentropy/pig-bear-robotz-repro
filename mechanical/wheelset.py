import math

import cadquery as cq

CHARCOAL = "26292b"
DARK = "41494d"
METAL = "bfc6c9"
ORANGE = "ec931f"


def _lathe(points):
    return cq.Workplane("XY").polyline(points).close().revolve(360, (0, 0, 0), (0, 1, 0)).val()


def _ring(r0, r1, y0, y1):
    return _lathe([(r0, y0), (r1, y0), (r1, y1), (r0, y1)])


def _cyl(r, y0, y1, x=0.0, z=0.0):
    return cq.Solid.makeCylinder(r, y1 - y0, cq.Vector(x, y0, z), cq.Vector(0, 1, 0))


def _ring_pts(radius, count, offset=0.0):
    return [
        (
            radius * math.cos(math.radians(offset + i * 360.0 / count)),
            radius * math.sin(math.radians(offset + i * 360.0 / count)),
        )
        for i in range(count)
    ]


def _slot_tool(r, half_straight, radius, y0, y1):
    box = cq.Solid.makeBox(
        2 * radius, y1 - y0, 2 * half_straight,
        cq.Vector(r - radius, y0, -half_straight),
    )
    c0 = _cyl(radius, y0, y1, r, -half_straight)
    c1 = _cyl(radius, y0, y1, r, half_straight)
    return box.fuse(c0, c1).clean()


def _lug(profile, angle):
    return (cq.Workplane("XY").polyline(profile).close().revolve(12, (0,0,0), (0,1,0))
            .val().rotate((0,0,0),(0,1,0),angle-6))

def _key(y):
    return cq.Workplane("XZ").polygon(6,3.45).extrude(1.6).val().translate((0,y+.4,0))


def wheelset():
    axle = _cyl(6.0, -66.0, -12.0)

    motor = _lathe([(0, -12), (29, -12), (29, 2), (33, 2), (33, 5), (0, 5)])
    motor = motor.cut(
        _ring(28.3, 30.0, -7.5, -6.5),
        _ring(28.3, 30.0, -3.5, -2.5),
        *[_cyl(3.0, -12.5, 5.5, x, z) for x, z in _ring_pts(18.0, 6)],
    )
    motor = motor.cut(*[_cyl(2.1, 2.0, 5.5, x, z) for x, z in _ring_pts(30.5, 6)])

    rim = _lathe([(36, -17), (42, -17), (42, 17), (36, 17), (36, 9), (14, 9), (14, 5), (36, 5)])
    motor_holes = _ring_pts(30.5, 6)
    cover_holes = _ring_pts(17.5, 6)
    rim = rim.cut(*[_cyl(2.1, 4.5, 9.5, x, z) for x, z in motor_holes + cover_holes])
    rim = rim.cut(*[_cyl(3.7, 6.4, 9.5, x, z) for x, z in motor_holes])
    slot = _slot_tool(25.7, 2.8, 2.2, 4.5, 9.5)
    rim = rim.cut(*[
        slot.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 1, 0), 30.0 + i * 60.0)
        for i in range(6)
    ])

    cover = _lathe([
        (0, 9), (22, 9), (22, 12), (13, 12), (13, 16),
        (9.5, 16), (9.5, 20.2), (8.6, 21), (0, 21),
    ])
    cover = cover.cut(_cyl(5.3, 19.0, 21.5))
    cover = cover.cut(*[_cyl(2.1, 8.5, 12.5, x, z) for x, z in cover_holes])
    cover = cover.cut(*[_cyl(3.7, 10.2, 12.5, x, z) for x, z in cover_holes])

    motor_bolt_base = _lathe([
        (0, 2.4), (2, 2.4), (2, 6.4), (3.4, 6.4),
        (3.4, 8.4), (3.0, 8.8), (0, 8.8),
    ])
    cover_bolt_base = _lathe([
        (0, 6.2), (2, 6.2), (2, 10.2), (3.4, 10.2),
        (3.4, 11.4), (3.0, 11.8), (0, 11.8),
    ])

    carcass = _lathe([
        (42.0, -18), (50.5, -18), (53, -15.5), (53, 15.5), (50.5, 18), (42.0, 18),
    ])
    carcass = carcass.cut(_ring(45.0, 48.8, 17.2, 18.5), _ring(45.0, 48.8, -18.5, -17.2))
    motor_bolt_base=motor_bolt_base.cut(_key(8.8))
    cover_bolt_base=cover_bolt_base.cut(_key(11.8))
    lugs=[]
    for i in range(20):
        a=i*18
        lugs.append(_lug([(52,-5.5),(59,-5.5),(60,-4.5),(60,4.5),(59,5.5),(52,5.5)],a))
        for sign in (-1,1):
            lugs.append(_lug([(r,sign*y) for r,y in [(52,7),(59,7),(60,8),(60,17),(57,20),(54,20),(52,15)]],a+9))
    tire=carcass.fuse(*lugs).clean()
    assert len(tire.Solids())==1

    parts = [
        ("axle", axle, METAL),
        ("hub_motor", motor, DARK),
        ("rim", rim, METAL),
        ("end_cover", cover, ORANGE),
        ("tire", tire, CHARCOAL),
    ]
    for i, (x, z) in enumerate(motor_holes):
        parts.append((f"motor_bolt_{i}", motor_bolt_base.translate(cq.Vector(x, 0, z)), DARK))
    for i, (x, z) in enumerate(cover_holes):
        parts.append((f"cover_bolt_{i}", cover_bolt_base.translate(cq.Vector(x, 0, z)), DARK))
    return parts


if __name__ == "__main__":
    import re

    parts = wheelset()
    names = set()
    palette = {CHARCOAL, DARK, METAL, ORANGE}
    for name, shape, color in parts:
        assert re.fullmatch(r"[a-z][a-z0-9_]*", name) and name not in names, name
        names.add(name)
        assert color in palette, color
        assert shape.isValid() and shape.Volume() > 0, name
        assert all(s.isValid() and s.Volume() > 0 for s in shape.Solids()), name
    for i, (na, sa, _) in enumerate(parts):
        for nb, sb, _ in parts[i + 1:]:
            ba, bb = sa.BoundingBox(), sb.BoundingBox()
            if all(
                min(getattr(ba, k + "max"), getattr(bb, k + "max"))
                - max(getattr(ba, k + "min"), getattr(bb, k + "min")) > 1e-4
                for k in "xyz"
            ):
                vol = sa.intersect(sb).Volume()
                assert vol < 1e-4, (na, nb, vol)
    bb = {n: s.BoundingBox() for n, s, _ in parts}
    assert abs(bb["tire"].xlen - 120) < 1e-5 and abs(bb["tire"].zlen - 120) < 1e-6
    assert abs(bb["tire"].ymin + 20) < 1e-6 and abs(bb["tire"].ymax - 20) < 1e-6
    assert abs(bb["axle"].xlen - 12) < 1e-6 and abs(bb["axle"].zlen - 12) < 1e-6
    assert abs(bb["axle"].ymin + 66) < 1e-6 and abs(bb["axle"].ymax - bb["hub_motor"].ymin) < 1e-6
    assert all(s.BoundingBox().ymax <= 27 + 1e-6 for n, s, _ in parts)
    assert all(s.BoundingBox().ymin >= -20 - 1e-6 for n, s, _ in parts if n != "axle")
    print(len(parts), "parts valid, no volume interference")
