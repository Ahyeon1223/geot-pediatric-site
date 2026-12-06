"""화면 지도용 시군구 경계 파일을 만듭니다. (data/reference/sigungu_boundaries.geojson)

실행 (한 번만 하면 됨, 결과 파일은 GitHub에 올림):
    pip install shapely          # 이 스크립트에만 필요, 화면 실행에는 필요 없음
    python src/build_boundaries.py HangJeongDong_ver20250401.geojson

경계 파일:
    build_adjacency.py 와 같은 공개본(github.com/vuski/admdongkor, ver20250401)을 씁니다.
    행정동을 시군구 코드(sgg)로 묶어 하나의 시군구 경계로 합치고,
    화면에서 빨리 그리도록 선을 단순하게(약 50m 오차) 줄이고 좌표를 소수 4자리로 자릅니다.

화면(app.py)은 이 파일을 읽어 지도를 그립니다.
    - 상세 화면: 선택한 시군구 경계 + 맞닿은 시군구 + 의원 점
    - 메인 화면: 시도 안 시군구를 1만 명당 의원 수로 색칠
배경 지도(인터넷)가 막혀도 경계선은 이 파일에서 그려지므로 지도 모양이 보입니다.
2026년에 새로 생긴 구(인천 제물포·영종·검단, 화성 4구)는 경계 파일에 없어 점만 보입니다.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from shapely.geometry import mapping, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "reference" / "sigungu_boundaries.geojson"
TOLERANCE = 0.0005  # 도(degree) 단위, 약 50m
DIGITS = 4


def round_coords(value):
    if isinstance(value, (list, tuple)):
        if value and isinstance(value[0], (int, float)):
            return [round(value[0], DIGITS), round(value[1], DIGITS)]
        return [round_coords(item) for item in value]
    return value


def build(path):
    with open(path, encoding="utf-8") as stream:
        features = json.load(stream)["features"]

    parts = defaultdict(list)
    names = {}
    for feature in features:
        props = feature["properties"]
        code = str(props["sgg"])
        names[code] = (props["sidonm"], props["sggnm"])
        parts[code].append(shape(feature["geometry"]).buffer(0))

    output = []
    for code in sorted(parts):
        merged = unary_union(parts[code]).simplify(TOLERANCE, preserve_topology=True)
        geometry = mapping(merged)
        output.append({
            "type": "Feature",
            "properties": {"code": code, "sido": names[code][0], "sigungu": names[code][1]},
            "geometry": {"type": geometry["type"], "coordinates": round_coords(geometry["coordinates"])},
        })
    return {"type": "FeatureCollection", "features": output}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("geojson", type=Path)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = build(args.geojson)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, separators=(",", ":"))
    size = args.output.stat().st_size / 1024
    print(f"완료: 시군구 {len(result['features']):,}개 → {args.output} ({size:,.0f} KB)")
