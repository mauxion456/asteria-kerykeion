from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timedelta
from kerykeion import AstrologicalSubject, KerykeionChartSVG
import tempfile
import glob
import os

try:
    import swisseph as swe
    HAS_SWE = True
except Exception:
    HAS_SWE = False

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class BirthData(BaseModel):
    name: str = "Oseba"
    year: int
    month: int
    day: int
    hour: int
    minute: int
    city: str
    nation: str = "SI"

class PersonData(BaseModel):
    name: str = "Oseba"
    year: int
    month: int
    day: int
    hour: int
    minute: int
    city: str
    nation: str = "SI"

class AdvancedChartRequest(BaseModel):
    chart_type: str = "Natal"  # Natal, Progression, SolarArc, Transit, SolarReturn, LunarReturn, Synastry, Composite
    person1: PersonData
    person2: Optional[PersonData] = None
    houses_system: str = "P"
    zodiac_type: str = "Tropic"
    sidereal_mode: str = "LAHIRI"
    harmonic: int = 1
    include_minor_aspects: bool = True
    orb_scale: float = 1.0
    theme: str = "classic"

SIGNS = ["Ari", "Tau", "Gem", "Can", "Leo", "Vir", "Lib", "Sco", "Sag", "Cap", "Aqu", "Pis"]

def pos_to_sign(abs_pos: float):
    p = abs_pos % 360.0
    return SIGNS[int(p // 30)], round(p % 30, 2)

# 1. Obstoječi endpoint za n8n (POPOLNOMA NESPREMENJEN)
@app.post("/natalna-karta")
def get_chart(data: BirthData):
    subject = AstrologicalSubject(
        name=data.name,
        year=data.year, month=data.month, day=data.day,
        hour=data.hour, minute=data.minute,
        city=data.city, nation=data.nation
    )
    return {
        "name": subject.name,
        "sun": f"{subject.sun.sign} {round(subject.sun.position, 2)}° (Hiša {subject.sun.house})",
        "moon": f"{subject.moon.sign} {round(subject.moon.position, 2)}° (Hiša {subject.moon.house})",
        "ascendant": f"{subject.first_house.sign} {round(subject.first_house.position, 2)}°",
        "mercury": f"{subject.mercury.sign} {round(subject.mercury.position, 2)}°",
        "venus": f"{subject.venus.sign} {round(subject.venus.position, 2)}°",
        "mars": f"{subject.mars.sign} {round(subject.mars.position, 2)}°",
        "jupiter": f"{subject.jupiter.sign} {round(subject.jupiter.position, 2)}°",
        "saturn": f"{subject.saturn.sign} {round(subject.saturn.position, 2)}°",
    }

def build_subject(p: PersonData, req: AdvancedChartRequest, custom_name: Optional[str] = None):
    kwargs = dict(
        name=custom_name or p.name,
        year=p.year, month=p.month, day=p.day,
        hour=p.hour, minute=p.minute,
        city=p.city, nation=p.nation,
        houses_system_identifier=req.houses_system,
        zodiac_type=req.zodiac_type
    )
    if req.zodiac_type == "Sidereal":
        kwargs["sidereal_mode"] = req.sidereal_mode
    try:
        return AstrologicalSubject(**kwargs)
    except TypeError:
        kwargs.pop("sidereal_mode", None)
        return AstrologicalSubject(**kwargs)

def extract_points(subj, harmonic: int = 1):
    names = [
        "sun", "moon", "mercury", "venus", "mars",
        "jupiter", "saturn", "uranus", "neptune", "pluto",
        "chiron", "mean_lilith", "true_node", "mean_node",
        "true_south_node", "pars_fortunae", "vertex"
    ]
    out = []
    for n in names:
        obj = getattr(subj, n, None)
        if obj and hasattr(obj, "abs_pos"):
            raw_pos = float(getattr(obj, "abs_pos", 0.0))
            h_pos = (raw_pos * harmonic) % 360.0 if harmonic > 1 else raw_pos
            sign, deg = pos_to_sign(h_pos)
            out.append({
                "name": getattr(obj, "name", n),
                "sign": sign if harmonic > 1 else getattr(obj, "sign", sign),
                "pos": deg,
                "abs_pos": round(h_pos, 4),
                "speed": round(float(getattr(obj, "speed", 0.0) or 0.0), 4),
                "house": getattr(obj, "house", "") if harmonic == 1 else "",
                "retrograde": bool(getattr(obj, "retrograde", False)),
                "element": getattr(obj, "element", ""),
                "quality": getattr(obj, "quality", "")
            })
    return out

def extract_asteroids_swe(dt: datetime, zodiac_type: str = "Tropic", harmonic: int = 1):
    if not HAS_SWE:
        return []
    try:
        ut = dt.hour + dt.minute / 60.0
        jd = swe.julday(dt.year, dt.month, dt.day, ut)
        flags = swe.FLG_SWIEPH | swe.FLG_SPEED
        if zodiac_type == "Sidereal":
            flags |= swe.FLG_SIDEREAL
        bodies = [
            ("Ceres", getattr(swe, "CERES", 17)),
            ("Pallas", getattr(swe, "PALLAS", 18)),
            ("Juno", getattr(swe, "JUNO", 19)),
            ("Vesta", getattr(swe, "VESTA", 20)),
        ]
        out = []
        for bname, bid in bodies:
            try:
                res, _ = swe.calc_ut(jd, bid, flags)
                abs_pos = (res[0] * harmonic) % 360.0 if harmonic > 1 else res[0]
                sign, deg = pos_to_sign(abs_pos)
                out.append({
                    "name": bname,
                    "sign": sign,
                    "pos": deg,
                    "abs_pos": round(abs_pos, 4),
                    "speed": round(float(res[3]), 4),
                    "house": "",
                    "retrograde": res[3] < 0,
                    "element": "",
                    "quality": ""
                })
            except Exception:
                continue
        return out
    except Exception:
        return []

def extract_houses(subj):
    h_names = [
        "first_house", "second_house", "third_house", "fourth_house",
        "fifth_house", "sixth_house", "seventh_house", "eighth_house",
        "ninth_house", "tenth_house", "eleventh_house", "twelfth_house"
    ]
    out = []
    for i, h in enumerate(h_names, 1):
        obj = getattr(subj, h, None)
        if obj and hasattr(obj, "sign"):
            out.append({
                "house": i,
                "sign": getattr(obj, "sign", ""),
                "pos": round(getattr(obj, "position", 0), 2),
                "abs_pos": round(float(getattr(obj, "abs_pos", 0.0)), 4)
            })
    return out

def calc_elements_qualities(points):
    elements = {"Fire": 0, "Earth": 0, "Air": 0, "Water": 0}
    qualities = {"Cardinal": 0, "Fixed": 0, "Mutable": 0}
    core = {"Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto"}
    for p in points:
        if p["name"] in core:
            if p.get("element") in elements:
                elements[p["element"]] += 1
            if p.get("quality") in qualities:
                qualities[p["quality"]] += 1
    return {"elements": elements, "qualities": qualities}

def calc_midpoints(points):
    core = ["Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto"]
    pmap = {p["name"]: p for p in points if p["name"] in core}
    keys = list(pmap.keys())
    mids = []
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = pmap[keys[i]], pmap[keys[j]]
            d = (b["abs_pos"] - a["abs_pos"]) % 360.0
            mid = (a["abs_pos"] + d / 2.0) % 360.0 if d <= 180 else (a["abs_pos"] + (d - 360.0) / 2.0) % 360.0
            s, deg = pos_to_sign(mid)
            mids.append({"pair": f"{a['name']}/{b['name']}", "sign": s, "pos": deg, "abs_pos": round(mid, 4)})
    return mids

def calc_aspects(points1, points2=None, include_minor=True, orb_scale=1.0):
    aspects_def = [
        ("Conjunction", 0, 8.0 * orb_scale),
        ("Sextile", 60, 5.0 * orb_scale),
        ("Square", 90, 6.0 * orb_scale),
        ("Trine", 120, 6.0 * orb_scale),
        ("Opposition", 180, 8.0 * orb_scale),
        ("Quincunx", 150, 2.5 * orb_scale),
    ]
    if include_minor:
        aspects_def.extend([
            ("Semi-Sextile", 30, 1.5 * orb_scale),
            ("Semi-Square", 45, 2.0 * orb_scale),
            ("Quintile", 72, 1.5 * orb_scale),
            ("Sesquiquadrate", 135, 2.0 * orb_scale),
            ("Biquintile", 144, 1.5 * orb_scale),
        ])

    def check_pair(p1, p2):
        diff = abs(p1["abs_pos"] - p2["abs_pos"]) % 360.0
        if diff > 180.0:
            diff = 360.0 - diff
        for name, angle, max_orb in aspects_def:
            o = abs(diff - angle)
            if o <= max_orb:
                # Aplikativni vs. Separativni glede na premik v 1 uri
                p1_next = (p1["abs_pos"] + p1.get("speed", 0.0) / 24.0) % 360.0
                p2_next = (p2["abs_pos"] + p2.get("speed", 0.0) / 24.0) % 360.0
                diff_next = abs(p1_next - p2_next) % 360.0
                if diff_next > 180.0:
                    diff_next = 360.0 - diff_next
                status = "Applying" if abs(diff_next - angle) < o else "Separating"
                return {
                    "p1": p1["name"],
                    "p2": p2["name"],
                    "aspect": name,
                    "orb": round(o, 2),
                    "motion": status
                }
        return None

    res = []
    if points2 is None:
        for i in range(len(points1)):
            for j in range(i + 1, len(points1)):
                hit = check_pair(points1[i], points1[j])
                if hit:
                    res.append(hit)
    else:
        for p1 in points1:
            for p2 in points2:
                hit = check_pair(p1, p2)
                if hit:
                    res.append(hit)
    return sorted(res, key=lambda x: x["orb"])

@app.post("/napredna-karta")
def advanced_chart(req: AdvancedChartRequest):
    p1 = req.person1
    s1 = build_subject(p1, req)
    dt1 = datetime(p1.year, p1.month, p1.day, p1.hour, p1.minute)

    s2 = None
    dt2 = None
    extra_info = {}
    svg_chart_type = "Natal"
    solar_arc_deg = None

    if req.chart_type in ["Synastry", "Transit"] and req.person2 is not None:
        p2 = req.person2
        s2 = build_subject(p2, req)
        dt2 = datetime(p2.year, p2.month, p2.day, p2.hour, p2.minute)
        svg_chart_type = req.chart_type

    elif req.chart_type in ["Progression", "SolarArc"]:
        target_dt = datetime(req.person2.year, req.person2.month, req.person2.day, req.person2.hour, req.person2.minute) if req.person2 else datetime.now()
        age_years = (target_dt - dt1).total_seconds() / (365.2425 * 86400.0)
        prog_dt = dt1 + timedelta(days=age_years)
        p_prog = PersonData(
            name=f"{req.chart_type} ({target_dt.strftime('%Y-%m-%d')})",
            year=prog_dt.year, month=prog_dt.month, day=prog_dt.day,
            hour=prog_dt.hour, minute=prog_dt.minute, city=p1.city, nation=p1.nation
        )
        s2 = build_subject(p_prog, req)
        dt2 = prog_dt
        extra_info["age_years"] = round(age_years, 2)
        extra_info["progressed_date_used"] = prog_dt.strftime("%Y-%m-%d %H:%M")
        if req.chart_type == "SolarArc":
            solar_arc_deg = (s2.sun.abs_pos - s1.sun.abs_pos) % 360.0
            extra_info["solar_arc_degrees"] = round(solar_arc_deg, 2)
        svg_chart_type = "Transit"

    elif req.chart_type == "SolarReturn":
        ty = req.person2.year if req.person2 else datetime.now().year
        natal_sun = s1.sun.abs_pos
        best_dt = datetime(ty, p1.month, p1.day, p1.hour, p1.minute)
        city_sr = req.person2.city if req.person2 else p1.city
        nation_sr = req.person2.nation if req.person2 else p1.nation
        for _ in range(12):
            p_t = PersonData(name="SR", year=best_dt.year, month=best_dt.month, day=best_dt.day, hour=best_dt.hour, minute=best_dt.minute, city=city_sr, nation=nation_sr)
            test_s = build_subject(p_t, req)
            diff = (natal_sun - test_s.sun.abs_pos + 180) % 360 - 180
            if abs(diff) < 0.001:
                break
            best_dt = best_dt + timedelta(hours=diff * 24.35)
        p_sr = PersonData(name=f"Solarni povrat {ty}", year=best_dt.year, month=best_dt.month, day=best_dt.day, hour=best_dt.hour, minute=best_dt.minute, city=city_sr, nation=nation_sr)
        s2 = build_subject(p_sr, req)
        dt2 = best_dt
        extra_info["solar_return_exact"] = best_dt.strftime("%Y-%m-%d %H:%M")
        svg_chart_type = "Transit"

    elif req.chart_type == "LunarReturn":
        target_dt = datetime(req.person2.year, req.person2.month, req.person2.day, req.person2.hour, req.person2.minute) if req.person2 else datetime.now()
        natal_moon = s1.moon.abs_pos
        best_dt = target_dt
        city_lr = req.person2.city if req.person2 else p1.city
        nation_lr = req.person2.nation if req.person2 else p1.nation
        for _ in range(16):
            p_t = PersonData(name="LR", year=best_dt.year, month=best_dt.month, day=best_dt.day, hour=best_dt.hour, minute=best_dt.minute, city=city_lr, nation=nation_lr)
            test_s = build_subject(p_t, req)
            diff = (natal_moon - test_s.moon.abs_pos + 180) % 360 - 180
            if abs(diff) < 0.005:
                break
            best_dt = best_dt + timedelta(hours=diff * (27.32166 * 24.0 / 360.0))
        p_lr = PersonData(name=f"Lunarni povrat ({best_dt.strftime('%Y-%m-%d')})", year=best_dt.year, month=best_dt.month, day=best_dt.day, hour=best_dt.hour, minute=best_dt.minute, city=city_lr, nation=nation_lr)
        s2 = build_subject(p_lr, req)
        dt2 = best_dt
        extra_info["lunar_return_exact"] = best_dt.strftime("%Y-%m-%d %H:%M")
        svg_chart_type = "Transit"

    elif req.chart_type == "Composite" and req.person2 is not None:
        s2 = build_subject(req.person2, req)
        dt2 = datetime(req.person2.year, req.person2.month, req.person2.day, req.person2.hour, req.person2.minute)
        svg_chart_type = "Synastry"

    pts1 = extract_points(s1, req.harmonic) + extract_asteroids_swe(dt1, req.zodiac_type, req.harmonic)
    h1 = extract_houses(s1)
    pts2 = (extract_points(s2, req.harmonic) + extract_asteroids_swe(dt2, req.zodiac_type, req.harmonic)) if s2 else None
    h2 = extract_houses(s2) if s2 else None

    if req.chart_type == "SolarArc" and solar_arc_deg is not None:
        pts2 = []
        for p in pts1:
            sa_pos = (p["abs_pos"] + solar_arc_deg) % 360.0
            s, deg = pos_to_sign(sa_pos)
            pts2.append({**p, "sign": s, "pos": deg, "abs_pos": round(sa_pos, 4), "house": ""})

    if req.chart_type == "Composite" and pts2:
        comp_pts = []
        for a, b in zip(pts1, pts2):
            if a["name"] == b["name"]:
                d = (b["abs_pos"] - a["abs_pos"]) % 360.0
                mid = (a["abs_pos"] + d / 2.0) % 360.0 if d <= 180 else (a["abs_pos"] + (d - 360.0) / 2.0) % 360.0
                s, deg = pos_to_sign(mid)
                comp_pts.append({"name": a["name"], "sign": s, "pos": deg, "abs_pos": round(mid, 4), "speed": 0.0, "house": "", "retrograde": False})
        aspects = calc_aspects(comp_pts, None, req.include_minor_aspects, req.orb_scale)
        extra_info["composite_points"] = comp_pts
    else:
        aspects = calc_aspects(pts1, pts2, req.include_minor_aspects, req.orb_scale)

    midpoints = calc_midpoints(pts1)

    svg_content = ""
    with tempfile.TemporaryDirectory() as tmpdir:
        if req.chart_type == "Natal" or s2 is None:
            chart = KerykeionChartSVG(s1, chart_type="Natal", new_output_directory=tmpdir, theme=req.theme)
        else:
            chart = KerykeionChartSVG(s1, chart_type=svg_chart_type, second_obj=s2, new_output_directory=tmpdir, theme=req.theme)
        chart.makeSVG()
        svg_files = glob.glob(os.path.join(tmpdir, "*.svg"))
        if svg_files:
            with open(svg_files[0], "r", encoding="utf-8") as f:
                svg_content = f.read()

    return JSONResponse({
        "chart_type": req.chart_type,
        "harmonic": req.harmonic,
        "svg": svg_content,
        "extra_info": extra_info,
        "aspects": aspects,
        "midpoints": midpoints,
        "balance": calc_elements_qualities(pts1),
        "person1": {"name": s1.name, "points": pts1, "houses": h1},
        "person2": {"name": s2.name, "points": pts2, "houses": h2} if s2 else None
    })


# 3. Astrokartografija (ACG) endpoint
@app.post("/astrokartografija")
def astrokartografija(p: PersonData):
    import math
    s = AstrologicalSubject(
        name=p.name, year=p.year, month=p.month, day=p.day,
        hour=p.hour, minute=p.minute, city=p.city, nation=p.nation
    )
    # Pretvori lokalni čas v UTC prek julijanskega dneva (iz Kerykeion/swisseph)
    tz_offset = 0.0
    try:
        from zoneinfo import ZoneInfo
        local_dt = datetime(p.year, p.month, p.day, p.hour, p.minute, tzinfo=ZoneInfo(s.tz_str))
        utc_dt = local_dt.astimezone(ZoneInfo("UTC"))
    except Exception:
        utc_dt = datetime(p.year, p.month, p.day, p.hour, p.minute)

    ut = utc_dt.hour + utc_dt.minute / 60.0 + utc_dt.second / 3600.0
    if not HAS_SWE:
        return JSONResponse({"error": "swisseph ni na voljo v kontejnerju."}, status_code=500)

    jd = swe.julday(utc_dt.year, utc_dt.month, utc_dt.day, ut)
    gmst = swe.sidtime(jd)  # ure (0..24)
    gmst_deg = (gmst * 15.0) % 360.0

    # Naklon ekliptike
    eps_deg = swe.calc_ut(jd, swe.ECL_NUT, 0)[0][0]
    eps = math.radians(eps_deg)

    planets = [
        ("Sun", swe.SUN), ("Moon", swe.MOON), ("Mercury", swe.MERCURY),
        ("Venus", swe.VENUS), ("Mars", swe.MARS), ("Jupiter", swe.JUPITER),
        ("Saturn", swe.SATURN), ("Uranus", swe.URANUS), ("Neptune", swe.NEPTUNE),
        ("Pluto", swe.PLUTO), ("Chiron", getattr(swe, "CHIRON", 15))
    ]

    lines = []
    sample_lats = [-50, -35, -20, 0, 20, 35, 46, 55]  # 46° = približno Slovenija/Evropa

    for pname, pid in planets:
        try:
            res, _ = swe.calc_ut(jd, pid, swe.FLG_SWIEPH | swe.FLG_EQUATORIAL)
            ra_deg = res[0] % 360.0
            dec_deg = res[1]
            dec = math.radians(dec_deg)

            # MC: LST = RA -> lon = RA - GMST
            mc_lon = ((ra_deg - gmst_deg + 180.0) % 360.0) - 180.0
            # IC: nasprotna stran Zemlje
            ic_lon = ((mc_lon + 180.0 + 180.0) % 360.0) - 180.0

            asc_points = []
            dsc_points = []
            for lat_deg in sample_lats:
                lat = math.radians(lat_deg)
                # cos(H0) = -tan(lat) * tan(dec)
                val = -math.tan(lat) * math.tan(dec)
                if -1.0 <= val <= 1.0:
                    ha_deg = math.degrees(math.acos(val))
                    # Vzhajanje (ASC): LST = RA - HA
                    asc_lon = ((ra_deg - ha_deg - gmst_deg + 180.0) % 360.0) - 180.0
                    # Zahajanje (DSC): LST = RA + HA
                    dsc_lon = ((ra_deg + ha_deg - gmst_deg + 180.0) % 360.0) - 180.0
                    asc_points.append({"lat": lat_deg, "lon": round(asc_lon, 2)})
                    dsc_points.append({"lat": lat_deg, "lon": round(dsc_lon, 2)})

            lines.append({
                "planet": pname,
                "mc_lon": round(mc_lon, 2),
                "ic_lon": round(ic_lon, 2),
                "asc_points": asc_points,
                "dsc_points": dsc_points
            })
        except Exception:
            continue

    return JSONResponse({
        "name": p.name,
        "utc_used": utc_dt.strftime("%Y-%m-%d %H:%M UTC"),
        "lines": lines
    })
