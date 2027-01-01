"""Convert reviewed records to the public catalog format."""
import re
from uuid import uuid4

from hvkurs_public.contracts import Course, Session, Syllabus, nest_dates, validate
from scripts.publication.site import public_catalog
from scripts.catalog.common import course_codes, normalize_code
from scripts.catalog.models import Course as SourceCourse, Session as SourceSession
from scripts.catalog.validation import require_valid
from scripts.catalog.dates import period_hint


def new_id(prefix):
    return prefix + "_" + uuid4().hex


def has_description(c):
    return (any(c.get(field) for field in Syllabus.model_fields if field not in {
        "typ", "omfattning", "forkunskaper"}) or c.get("urval_raw")
        or any(c["omfattning"].values()) or c["forkunskaper"]["kurser"] or c["forkunskaper"]["ovriga_krav"])


def assign_ids(public, registry):
    """Reuse identities through code promotion, grouping only explicit audience siblings."""
    result = {}
    for c in public:
        code = c["canonical_kurskod"]
        previous = {tuple(registry[k]) for k in [code, *c["alternativa_kurskoder"]] if k in registry}
        if len(previous) > 1:
            raise ValueError(f"Conflicting prior identities for {code}")
        pair = next(iter(previous), None)
        related = c.get("malgruppsalternativ", {})
        owners = {store[k][0] for k in related for store in (registry, result) if k in store}
        if pair:
            owners.add(pair[0])
        if len(owners) > 1:
            raise ValueError(f"Check audience links for {code}")
        result[code] = (next(iter(owners), None) or new_id("c"), pair[1] if pair else new_id("v"))
    for c in public:
        for key in [c["canonical_kurskod"], *c["alternativa_kurskoder"]]:
            registry[key] = result[c["canonical_kurskod"]]
    return result


def project(snapshot, registry, basis=None):
    """The caller supplies a persistent ID registry. Never derive IDs from mutable fields."""
    courses = [SourceCourse.model_validate(c) for c in snapshot["courses"]]
    sessions = [SourceSession.model_validate(s) for s in snapshot["sessions"]]
    require_valid(courses, sessions)
    view = public_catalog(courses, sessions)
    ids = assign_ids(view["courses"], registry)
    active = {k:ids[c["canonical_kurskod"]] for c in view["courses"]
              for k in [c["canonical_kurskod"], *c["alternativa_kurskoder"]]}
    raw = {s.session_id:s for s in sessions}
    shared = snapshot.get("shared", {})
    grouped, names = {}, {}

    def reference(ref):
        code = ref["canonical_kurskod"]
        value = ({"variant_id": active[code][1]} if code in active
                 else {"kursbenamning": ref.get("kursbenamning") or code})
        if ref.get("villkor"):
            value["villkor"] = ref["villkor"]
        return value

    for c in view["courses"]:
        key, name = c["canonical_kurskod"], c["kursbenamning"]
        cid, vid = ids[key]
        imported = shared.get("variants", {}).get(vid, {})
        audience = c.get("malgrupp") or imported.get("audience")
        group = grouped.setdefault(cid, dict(id=cid, kursbenamning=name, kursgrupp=c["kursgrupp"],
                                            varianter=[], befattningstaggar=[], komponenter=[]))
        if group["kursbenamning"] != name:
            raise ValueError(f"Confirm the name of the shared course {key}")
        group["befattningstaggar"] += [t for t in c["befattningstaggar"]
                                       if t not in group["befattningstaggar"] and t != audience]
        if "|" in key:
            group["komponenter"] = [active[k][0] for k in course_codes(key) if k in active]
        elif imported.get("components"):
            group["komponenter"] = imported["components"]
        coded = imported["coded"] if imported.get("key")==key else normalize_code(name) != key
        group["varianter"].append(dict(id=vid, kurskod=key if "|" not in key and coded else None,
                                        alternativa_kurskoder=c["alternativa_kurskoder"],
                                        malgrupp=audience))
        names[vid] = (name, audience)
        if c["har_kursplan"] or has_description(c):
            content = {field:c[field] for field in Syllabus.model_fields if field in c}
            content["typ"] = "kursplan" if c["har_kursplan"] else "beskrivning"
            content["urval"] = c.get("urval_raw")
            req = c["forkunskaper"]
            content["forkunskaper"] = dict(ovriga_krav=req["ovriga_krav"], kurser=[
                dict(typ=g["typ"], alternativ=[reference(r) for r in g["alternativ"]]) for g in req["kurser"]])
            content["ger_behorighet_till"] = [reference(r) for r in c["ger_behorighet_till"]]
            if group.setdefault("kursplan", content) != content:
                raise ValueError(f"Review differing syllabi before combining variants of {name}")
    imported_variants = shared.get("variants", {})
    for group in grouped.values():
        group["varianter"].sort(key=lambda v: imported_variants.get(v["id"], {}).get("position",len(ids)))
    public_sessions = []
    for s in view["sessions"]:
        row = raw[s["session_id"]]
        keys = s["canonical_kurskoder"]
        if not keys and s.get("kombinerad_kurskod"):
            keys = [s["kombinerad_kurskod"]]
        variants = [active[k][1] for k in keys]
        title, audience = names[variants[0]] if len(variants) == 1 else (None, None)
        registration = {}
        for printed in re.split(r"[\n|,;]+", normalize_code(row.raw_kurskod or "")):
            k = normalize_code(printed)
            if k in active and active[k][1] in variants and k not in keys:
                registration[active[k][1]] = k
        parts = []
        prior_parts = shared.get("parts", {}).get(row.session_id, [])
        for n, p in enumerate(row.delar or [row]):
            label = getattr(p, "benamning", row.del_av_kurs)
            days = getattr(p, "dagar", None)
            mode = "distans" if re.search(r"distans|självstudier", label or "", re.I) else (
                "plats" if s.get("ort") else "okänd")
            part = dict(benamning=label, form=mode, dagar=days, startdatum=p.startdatum, slutdatum=p.slutdatum)
            if not (p.startdatum or p.slutdatum) and not (days and mode == "distans"):
                part["period"] = period_hint(p.datum_raw, row.ar)
            prior = prior_parts[n] if n < len(prior_parts) else {}
            if prior and all(prior.get(k)==part.get(k) for k in ("benamning","dagar","startdatum","slutdatum")):
                part["form"] = prior["form"]
                part["period"] = prior.get("period")
            for field in ("startdatum", "slutdatum"):
                origin = (basis or {}).get((row.session_id, n, field))
                if origin and origin[0] == part[field] and part[field]:
                    part[field + "_kalla"] = origin[1]
                elif part[field] and prior.get(field)==part[field]:
                    part[field + "_kalla"] = prior.get(field + "_kalla")
            parts.append(nest_dates(part))
        public_sessions.append(Session(
            id=row.session_id, variant_ids=variants, registreringskoder=registration,
            kursbenamning=row.kursbenamning if row.kursbenamning != title else None,
            malgrupp=row.malgrupp if row.malgrupp != audience else None, region=row.region, ort=row.ort,
            ansvarig_enhet=row.ansvarig_enhet, installd=row.installd, delar=parts,
            sista_ansokningsdag=row.sista_ansokningsdag))
    result = ([Course.model_validate(grouped[k]) for k in sorted(grouped)],
              sorted(public_sessions, key=lambda s: s.id))
    validate(*result)
    return result
