"""
Houdini の SOP から、RefEarth 用の線画（wire.json）を書き出す

Houdini の Python Shell で:
    exec(open(r"C:/path/to/houdini_export_wire.py", encoding="utf-8").read())
    export_wire("/obj/eiffel/OUT", r"C:/refs/eiffel/wire.json", lat=48.85826, lon=2.29450)

  - ポリゴンとポリラインの辺を、重複を除いて書き出す（Y上・メートル単位のシーンを想定）
  - プリミティブの文字列アトリビュート（既定 "name"）があれば、それを部位名として使う。
    ビューアの「どこが」の選択肢になる
  - 重い（数十万辺以上）と、ビューアの操作がもたつく。窓などの細部は消してから書き出す
"""
import json

import hou


def export_wire(sop_path, path, lat=None, lon=None, rot=0.0, part_attrib="name", max_lines=200_000):
    node = hou.node(sop_path)
    if node is None:
        raise ValueError(f"node not found: {sop_path}")
    geo = node.geometry()
    attr = geo.findPrimAttrib(part_attrib)
    use_attr = attr is not None and attr.dataType() == hou.attribData.String
    parts, pidx, lines, seen = [], {}, [], set()
    ymax = 0.0
    for prim in geo.prims():
        if prim.type() not in (hou.primType.Polygon,):
            continue
        part = (prim.attribValue(part_attrib) if use_attr else "") or node.name()
        if part not in pidx:
            pidx[part] = len(parts)
            parts.append(part)
        pts = [tuple(round(c, 2) for c in v.point().position()) for v in prim.vertices()]
        n = len(pts)
        pairs = range(n if prim.isClosed() else n - 1)
        for i in pairs:
            a, b = pts[i], pts[(i + 1) % n]
            key = (min(a, b), max(a, b))
            if a == b or key in seen:
                continue
            seen.add(key)
            lines.append(list(a) + list(b) + [pidx[part]])
            ymax = max(ymax, a[1], b[1])
            if len(lines) >= max_lines:
                raise ValueError(f"more than {max_lines} edges: simplify the geometry (remove windows etc.)")
    data = {"version": 1, "rot": float(rot), "parts": parts, "objects": parts, "height": ymax, "lines": lines}
    if lat is not None and lon is not None:
        data["origin"] = {"lat": float(lat), "lon": float(lon)}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    return f"ok {path} {len(lines)} lines, {len(parts)} parts, height {ymax:.0f}m"
