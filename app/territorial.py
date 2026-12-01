"""Agregación, análisis espacial y logística demostrativa sin servicios externos."""

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
from math import asin, ceil, cos, isfinite, pi, radians, sin, sqrt
from pathlib import Path
from time import monotonic

from app.storage import snapshot_sha256
from src.normative_engine import assess_vulnerability

EARTH_KM = 6371.0088
SCOPES = ("community", "facility")
VULNERABILITIES = ("embarazo", "lactancia", "menor_18", "mujer_edad_fertil")
PRIORITIES = ("vulnerabilidad", "demanda")
_MANIFEST = Path(__file__).resolve().parents[1] / "models/manifest.json"


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _integer(value, minimum=0):
    return type(value) is int and value >= minimum


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _coordinate(latitude, longitude):
    return (_number(latitude) and _number(longitude)
            and -90 <= latitude <= 90 and -180 <= longitude <= 180)


def _time(value):
    try:
        result = datetime.fromisoformat(value)
        return result.astimezone(UTC) if result.tzinfo else None
    except (TypeError, ValueError):
        return None


def _key(record):
    return record["case_id"], record.get("case_version", record.get("version"))


def read_current_records(storage):
    """Lee versiones inmutables fijadas por el listado inicial y descarta datos privados."""
    listed = storage.list_cases()
    cases, predictions, geo = [], [], []
    relevant = {"departamento", "municipio", "localidad_comunidad", "establecimiento_salud",
                "edad", "sexo", "embarazo_actual", "lactancia_actual"}
    for head in listed:
        if head["record_status"] != "validated":
            continue
        cid, version = _key(head)
        case = storage.get_case(cid, version, include_private=True)
        cases.append({
            "case_id": cid, "version": version, "record_status": case["record_status"],
            "schema_version": case["schema_version"], "updated_at": case["updated_at"],
            "patient_id": case["patient_id"],
            "values": {k: v for k, v in case["values"].items() if k in relevant},
            "field_representations": {k: v for k, v in case["field_representations"].items() if k == "edad"},
        })
        geo.extend(storage.get_territorial_data(cid, version))
        for row in storage.list_predictions(cid, version):
            if row["panel_id"] is None:
                predictions.append(storage.get_prediction(row["prediction_id"]))
    # La API no expone una transacción de lectura multioperación. Detectar
    # cambios de puntero impide presentar el resultado como la vista vigente.
    if storage.list_cases() != listed:
        raise ValueError("Cambió una ficha durante la lectura. Vuelva a calcular.")
    return cases, predictions, geo


def _current(cases, cutoff):
    heads = {}
    for case in cases:
        cid, version = _key(case)
        if not _text(cid) or not _integer(version, 1):
            raise ValueError("Identidad o versión territorial inválida.")
        instant = _time(case.get("updated_at"))
        if instant and instant > cutoff:
            continue
        old = heads.get(cid)
        if old is None or version > _key(old)[1]:
            heads[cid] = case
        elif version == _key(old)[1] and case != old:
            raise ValueError("La misma versión de ficha tiene datos contradictorios.")
    return [case for _, case in sorted(heads.items()) if case["record_status"] == "validated"]


def _evaluation(predictions, cutoff, manifest_sha256):
    eligible = {}
    for row in predictions:
        instant = _time(row.get("created_at"))
        snapshot = row.get("input_snapshot")
        if (row.get("panel_id") is not None or not instant or instant > cutoff or
                not isinstance(snapshot, dict) or "laboratory" in snapshot or
                row.get("manifest_sha256") != manifest_sha256):
            continue
        try:
            if snapshot_sha256(snapshot) != row.get("input_sha256"):
                continue
        except (TypeError, ValueError):
            continue
        model = row.get("result", {}).get("m1", {})
        alerts = [item.get("alerta_triaje") for item in model.values() if isinstance(item, dict)]
        if not any(type(flag) is bool for flag in alerts):
            continue
        eligible.setdefault(instant, set()).add((row["input_sha256"], any(flag is True for flag in alerts)))
    if not eligible:
        return False, False, False
    latest = eligible[max(eligible)]
    if len(latest) != 1:
        return False, False, True
    return True, next(iter(latest))[1], False


def _geography(rows, scope, cutoff):
    candidates = [row for row in rows if row.get("scope") == scope and
                  (instant := _time(row.get("recorded_at"))) and instant <= cutoff]
    if not candidates:
        return None, "other_scope" if any(row.get("scope") != scope for row in rows) else "missing_geography"
    projection = ("community_id", "latitude", "longitude", "source", "accuracy_m")
    first = candidates[0]
    if any(any(row.get(k) != first.get(k) for k in projection) for row in candidates[1:]):
        return None, "duplicate_geography_conflict"
    if not _text(first.get("community_id")):
        return None, "missing_community_id"
    if not _text(first.get("source")):
        return first, "missing_source"
    latitude, longitude = first.get("latitude"), first.get("longitude")
    if latitude is None and longitude is None:
        return first, "missing_coordinates"
    accuracy = first.get("accuracy_m")
    if not _coordinate(latitude, longitude) or (accuracy is not None and
                                                 (not _number(accuracy) or accuracy < 0)):
        return first, "invalid_coordinates"
    return first, None


def _vulnerability(case):
    values = dict(case.get("values", {}))
    age = case.get("field_representations", {}).get("edad")
    if age is not None:
        values["edad"] = age.get("canonical_value")
    if not _number(values.get("edad")) or not 0 <= values["edad"] <= 120:
        values.pop("edad", None)
    return assess_vulnerability(values)


def _flag_totals(flags):
    return {"yes": sum(v is True for v in flags), "unknown": sum(v is None for v in flags)}


def aggregate_demand(cases, predictions, geo, *, scope="community", cutoff=None, manifest_sha256=None) -> list[dict]:
    """Agrupa notificaciones vigentes y conserva las exclusiones geográficas."""
    if scope not in SCOPES:
        raise ValueError("Alcance territorial inválido.")
    cutoff = cutoff if cutoff is not None else datetime.now(UTC)
    if cutoff.utcoffset() is None:
        raise ValueError("La fecha de corte debe indicar zona horaria.")
    if manifest_sha256 is None:
        try:
            manifest_sha256 = sha256(_MANIFEST.read_bytes()).hexdigest()
        except OSError:
            pass
    by_prediction, by_geo, groups = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in predictions:
        by_prediction[_key(row)].append(row)
    for row in geo:
        by_geo[_key(row)].append(row)
    for case in _current(cases, cutoff):
        key = _key(case)
        geographic, issue = _geography(by_geo[key], scope, cutoff)
        group = geographic["community_id"].strip() if geographic is not None else None
        evaluation = _evaluation(by_prediction[key], cutoff, manifest_sha256) if manifest_sha256 else (False, False, False)
        groups[group].append((case, geographic, issue, evaluation))

    rows = []
    place_keys = ("departamento", "municipio", "localidad_comunidad")
    if scope == "facility":
        place_keys += ("establecimiento_salud",)
    for community_id, members in sorted(groups.items(), key=lambda group: (group[0] is None, group[0] or "")):
        coords, sources, issues = set(), set(), set()
        known_places = defaultdict(set)
        evaluated = alerts = ambiguous = unknown_accuracy = 0
        patients, flags_by_person = set(), defaultdict(lambda: defaultdict(list))
        for case, geographic, issue, evaluation in members:
            if issue:
                issues.add(issue)
            if geographic:
                if not issue:
                    coords.add((geographic["latitude"], geographic["longitude"]))
                if _text(geographic.get("source")):
                    sources.add(geographic["source"])
                unknown_accuracy += geographic.get("accuracy_m") is None
            for name in place_keys:
                if _text(value := case.get("values", {}).get(name)):
                    known_places[name].add(value.strip().casefold())
            evaluated += evaluation[0]
            alerts += evaluation[1]
            ambiguous += evaluation[2]
            patient = case.get("patient_id")
            if _text(patient):
                patients.add(patient)
            person = ("patient", patient) if _text(patient) else ("case", case["case_id"])
            for name, value in _vulnerability(case).items():
                if name in VULNERABILITIES:
                    flags_by_person[person][name].append(value)
        if len(coords) > 1:
            issues.add("coordinate_conflict")
        if community_id is not None and any(len(values) > 1 for values in known_places.values()):
            issues.add("community_identity_conflict")
        if ambiguous:
            issues.add("evaluation_tie")
        spatial_issues = issues - {"evaluation_tie"}
        latitude, longitude = next(iter(coords)) if coords and not spatial_issues else (None, None)
        flags = {name: [] for name in (*VULNERABILITIES, "any")}
        for person in flags_by_person.values():
            merged = []
            for name in VULNERABILITIES:
                values = person[name]
                flag = True if True in values else (None if None in values else False)
                flags[name].append(flag)
                merged.append(flag)
            flags["any"].append(True if True in merged else (None if None in merged else False))
        count = len(members)
        rows.append({
            "community_id": community_id, "scope": scope, "latitude": latitude, "longitude": longitude,
            "notification_count": count, "estimated_visits": count, "distinct_patients_known": len(patients),
            "notifications_without_patient_id": sum(not _text(case.get("patient_id")) for case, *_ in members),
            "evaluated_count": evaluated, "unevaluated_count": count - evaluated, "experimental_alerts": alerts,
            "georeferenced": latitude is not None, "geographic_sources": sorted(sources),
            "accuracy_unknown_count": unknown_accuracy, "geography_issues": sorted(issues),
            "vulnerability": {name: _flag_totals(values) for name, values in flags.items()},
            "version_min": min(_key(case)[1] for case, *_ in members),
            "version_max": max(_key(case)[1] for case, *_ in members),
        })
    return rows


def prioritize(communities, policy="vulnerabilidad"):
    if policy not in PRIORITIES:
        raise ValueError("Prioridad descriptiva desconocida.")
    def sort_key(row):
        visits = row["estimated_visits"]
        vulnerable = row["vulnerability"]["any"]["yes"]
        indicators = (-vulnerable, -row["experimental_alerts"], -visits) if policy == "vulnerabilidad" else (-visits,)
        return (*indicators, row["community_id"] is None, row["community_id"] or "")
    return sorted(communities, key=sort_key)


def haversine_km(a, b):
    if not _coordinate(*a) or not _coordinate(*b):
        raise ValueError("Coordenadas WGS84 inválidas.")
    la, lo = map(radians, a)
    lb, lp = map(radians, b)
    angular = sin((lb - la) / 2) ** 2 + cos(la) * cos(lb) * sin((lp - lo) / 2) ** 2
    return 2 * EARTH_KM * asin(sqrt(min(1, angular)))


def cluster_communities(communities, eps_km=10.0, min_samples=2) -> dict:
    from sklearn.cluster import DBSCAN

    if not _number(eps_km) or not 0 < eps_km <= EARTH_KM * pi or not _integer(min_samples, 1):
        raise ValueError("Parámetros DBSCAN inválidos.")
    rows = sorted(communities, key=lambda row: (row["community_id"] is None, row["community_id"] or ""))
    points = [row for row in rows if row["georeferenced"]]
    ids = [row["community_id"] for row in points]
    coords = [(row["latitude"], row["longitude"]) for row in points]
    if len(ids) != len(set(ids)) or any(not _text(cid) for cid in ids) or any(not _coordinate(*p) for p in coords):
        raise ValueError("Los puntos georreferenciados deben ser válidos y únicos por comunidad.")
    epsilon = eps_km / EARTH_KM
    labels = DBSCAN(eps=epsilon, min_samples=min_samples, metric="haversine", algorithm="ball_tree").fit_predict(
        [(radians(lat), radians(lon)) for lat, lon in coords]
    ).tolist() if points else []
    groups = dict(zip(ids, labels, strict=True))
    return {
        "communities": [row | {"cluster": groups.get(row["community_id"]) if row["georeferenced"] else None}
                        for row in rows],
        "eps_km": eps_km, "eps_radians": epsilon, "min_samples": min_samples,
        "clusters": len(set(labels) - {-1}), "isolated": labels.count(-1),
        "demand_by_cluster": {
            label: sum(row["estimated_visits"] for row, tag in zip(points, labels, strict=True) if tag == label)
            for label in sorted(set(labels))
        },
        "georeferenced_demand": sum(row["estimated_visits"] for row in points),
        "unlocated_demand": sum(row["estimated_visits"] for row in rows if not row["georeferenced"]),
    }


def _distance_matrix(nodes, depot, supplied, config):
    coordinates = [(depot["latitude"], depot["longitude"])] + [(r["latitude"], r["longitude"]) for r in nodes]
    if supplied is None:
        return [[round(1000 * haversine_km(a, b)) for b in coordinates] for a in coordinates], "haversine"
    count = len(coordinates)
    if (not _text(config.get("distance_source")) or len(supplied) != count
            or any(len(line) != count for line in supplied)
            or any(not _integer(d) or (i == j and d != 0)
                   for i, line in enumerate(supplied) for j, d in enumerate(line))):
        raise ValueError("La matriz requiere metros enteros, orden depósito/nodos y fuente explícita.")
    return [list(row) for row in supplied], "provided"


def _problem(communities, depot, fleet, distance_matrix, config):
    if not _coordinate(depot.get("latitude"), depot.get("longitude")):
        raise ValueError("Depósito WGS84 inválido.")
    if any(not _integer(row.get("estimated_visits")) for row in communities):
        raise ValueError("Demanda inválida.")
    nodes = [r for r in communities if r["georeferenced"] and r["estimated_visits"]]
    ids = [r["community_id"] for r in nodes]
    if len(ids) != len(set(ids)) or any(not _text(cid) for cid in ids):
        raise ValueError("Los nodos deben tener identificadores únicos.")
    if any(not _coordinate(r.get("latitude"), r.get("longitude")) for r in nodes):
        raise ValueError("Nodo geográfico inválido.")
    if distance_matrix is None:
        nodes.sort(key=lambda row: row["community_id"])
    vehicle_ids = [v.get("vehicle_id") for v in fleet]
    if any(not _text(v) for v in vehicle_ids) or len(set(vehicle_ids)) != len(vehicle_ids) or not fleet:
        raise ValueError("Ingrese una flota con identificadores únicos.")
    limit = config.get("time_limit_seconds", 3.0)
    service = config.get("service_minutes_per_patient")
    require_all = config.get("require_all", False)
    if (not _number(limit) or not 0 < limit <= 60 or type(require_all) is not bool
            or not _number(service) or service <= 0):
        raise ValueError("Configure tiempo de servicio positivo y límite de búsqueda de hasta 60 s.")
    for vehicle in fleet:
        capacity = vehicle.get("capacity_patients")
        maximum = vehicle.get("max_distance_km")
        shift = vehicle.get("shift_minutes")
        speed = vehicle.get("speed_kmh")
        if (not _integer(capacity, 1) or (maximum is not None and (not _number(maximum) or maximum < 0))
                or (shift is not None and not _integer(shift, 1))
                or (speed is not None and (not _number(speed) or speed <= 0))
                or (shift is not None and speed is None)):
            raise ValueError("Capacidad, distancia, jornada o velocidad inválidas.")
    matrix, distance_kind = _distance_matrix(nodes, depot, distance_matrix, config)
    return nodes, matrix, distance_kind


def _route_cost(sequence, matrix, demand, service, speed):
    edges = list(zip(sequence, sequence[1:]))
    distance = sum(matrix[i][j] for i, j in edges)
    visits = sum(demand[node] for node in sequence)
    minutes = None if speed is None else (
        sum(ceil(matrix[i][j] * 0.06 / speed) for i, j in edges)
        + sum(ceil(demand[node] * service) for node in sequence)
    )
    return visits, distance, minutes


def _read_routes(solver, arcs, fleet, matrix, demand, service, nodes):
    routes, used_nodes = [], set()
    for vehicle, edges in zip(fleet, arcs, strict=True):
        selected = {i: j for (i, j), choice in edges.items() if i != j and solver.boolean_value(choice)}
        if not selected:
            continue
        sequence, node = [0], selected[0]
        while node != 0:
            if node in used_nodes or node not in selected:
                raise ValueError("La verificación independiente detectó un ciclo o nodo repetido.")
            used_nodes.add(node)
            sequence.append(node)
            node = selected[node]
        sequence.append(0)
        if len(selected) != len(sequence) - 1:
            raise ValueError("La ruta incluye arcos desconectados del depósito.")
        visits, distance, duration = _route_cost(sequence, matrix, demand, service, vehicle.get("speed_kmh"))
        maximum, shift = vehicle.get("max_distance_km"), vehicle.get("shift_minutes")
        if (visits > vehicle["capacity_patients"] or (maximum is not None and distance > maximum * 1000)
                or (shift is not None and (duration is None or duration > shift))):
            raise ValueError("La verificación independiente detectó una restricción incumplida.")
        routes.append({
            "vehicle_id": vehicle["vehicle_id"], "capacity_patients": vehicle["capacity_patients"],
            "communities": [nodes[i - 1]["community_id"] for i in sequence[1:-1]],
            "served": visits, "distance_m": distance, "assumed_minutes": duration,
        })
    return routes, used_nodes


def optimize_routes(communities, depot, fleet, distance_matrix, service_config) -> dict:
    """Optimiza cobertura indivisible y distancia mediante OR-Tools CP-SAT."""
    started = monotonic()
    result = {"status": "invalid_input", "solver_status": None, "optimal": False, "routes": [],
              "assigned": 0, "unassigned": 0, "excluded_unlocated": 0, "planning_demand": 0,
              "distance_m": None, "distance_kind": None, "unassigned_nodes": []}

    def finish(status):
        return result | {"status": status, "elapsed_seconds": monotonic() - started}

    try:
        nodes, matrix, distance_kind = _problem(communities, depot, fleet, distance_matrix, service_config)
        demand = [0, *(r["estimated_visits"] for r in nodes)]
        result.update(planning_demand=sum(demand), unassigned=sum(demand), distance_kind=distance_kind,
                      excluded_unlocated=sum(r["estimated_visits"] for r in communities if not r["georeferenced"]))
        max_capacity = max(v["capacity_patients"] for v in fleet)
        result["unassigned_nodes"] = [
            {"community_id": r["community_id"], "demand": r["estimated_visits"],
             "reason": "above_vehicle_capacity" if r["estimated_visits"] > max_capacity else "unassigned"}
            for r in nodes
        ]
        if not nodes:
            return finish("no_demand")
        n = len(nodes)
        weight = (n + len(fleet)) * max(map(max, matrix)) + 1
        # CP-SAT comprueba los coeficientes incluso para combinaciones no factibles.
        service = service_config["service_minutes_per_patient"]
        maximum_leg = max(map(max, matrix))
        if (weight * sum(demand) + len(fleet) * sum(map(sum, matrix)) >= 2**61
                or service * sum(demand) >= 2**61
                or any(v["capacity_patients"] >= 2**61
                       or v.get("shift_minutes", 0) and v["shift_minutes"] >= 2**61 // (n + 1)**2
                       or v.get("speed_kmh") and maximum_leg * 0.06 / v["speed_kmh"] >= 2**61
                       for v in fleet)):
            raise ValueError("Magnitudes logísticas fuera del dominio entero del solver.")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        return finish("invalid_input") | {"message": str(exc)}
    try:
        from ortools.sat.python import cp_model
    except (ImportError, OSError):
        return finish("dependency_missing")

    model = cp_model.CpModel()
    circuits, all_distance, visit_by_vehicle = [], [], []
    service = service_config["service_minutes_per_patient"]
    for vehicle in fleet:
        arcs = {(i, j): model.new_bool_var(f"x_{len(circuits)}_{i}_{j}")
                for i in range(n + 1) for j in range(n + 1)}
        circuits.append(arcs)
        model.add_circuit([(i, j, choice) for (i, j), choice in arcs.items()])
        visits = [1 - arcs[i, i] for i in range(1, n + 1)]
        visit_by_vehicle.append(visits)
        model.add(sum(visits) <= n * (1 - arcs[0, 0]))
        model.add(sum(visits) >= 1 - arcs[0, 0])
        model.add(sum(demand[i] * visit for i, visit in enumerate(visits, 1))
                  <= min(vehicle["capacity_patients"], sum(demand)))
        distance = sum(matrix[i][j] * choice for (i, j), choice in arcs.items() if i != j)
        all_distance.append(distance)
        maximum, shift = vehicle.get("max_distance_km"), vehicle.get("shift_minutes")
        if maximum is not None:
            model.add(distance <= int(min(maximum * 1000, weight)))
        if shift is not None:
            speed = vehicle["speed_kmh"]
            travel = sum(min(ceil(matrix[i][j] * 0.06 / speed), shift + 1) * choice
                         for (i, j), choice in arcs.items() if i != j)
            servicing = sum(min(ceil(demand[i] * service), shift + 1) * v for i, v in enumerate(visits, 1))
            model.add(travel + servicing <= shift)
    served = []
    for index in range(n):
        visits = sum(vehicle[index] for vehicle in visit_by_vehicle)
        model.add(visits == 1 if service_config.get("require_all", False) else visits <= 1)
        served.append(demand[index + 1] * visits)
    model.maximize(weight * sum(served) - sum(all_distance))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = service_config.get("time_limit_seconds", 3.0)
    solver.parameters.num_search_workers = 1
    status = solver.solve(model)
    result["solver_status"] = solver.status_name(status)
    if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
        return finish({cp_model.INFEASIBLE: "infeasible", cp_model.MODEL_INVALID: "invalid_input"}
                      .get(status, "no_solution_found"))
    try:
        routes, visited = _read_routes(solver, circuits, fleet, matrix, demand, service, nodes)
        assigned = sum(route["served"] for route in routes)
        distance = sum(route["distance_m"] for route in routes)
        if ((service_config.get("require_all") and len(visited) != n)
                or assigned != sum(demand[i] for i in visited)
                or assigned + sum(demand[i] for i in range(1, n + 1) if i not in visited) != sum(demand)):
            raise ValueError("La verificación independiente detectó demanda inconsistente.")
    except (KeyError, ValueError) as exc:
        return finish("invalid_solution") | {"message": str(exc)}
    result.update(routes=routes, assigned=assigned, unassigned=sum(demand) - assigned, distance_m=distance,
                  optimal=status == cp_model.OPTIMAL, objective_weight=weight,
                  unassigned_nodes=[row for i, row in enumerate(result["unassigned_nodes"], 1) if i not in visited])
    return finish("success" if assigned == sum(demand) else "partial")


def estimate_supplies(served_patients, units_per_visit, buffer_fraction):
    """Calcula cantidades de insumos demostrativos desde coeficientes explícitos."""
    if (not _integer(served_patients) or not _number(buffer_fraction) or not 0 <= buffer_fraction <= 1
            or not isinstance(units_per_visit, dict)):
        raise ValueError("Demanda, coeficientes o reserva inválidos.")
    rows = []
    for name, entry in units_per_visit.items():
        coefficient = entry.get("coefficient")
        if (not _text(name) or not _number(coefficient) or coefficient < 0
                or not _text(entry.get("unit")) or not _text(entry.get("source"))):
            raise ValueError("Cada insumo exige coeficiente, unidad y procedencia.")
        quantity = (Decimal(served_patients) * Decimal(str(coefficient))
                    * (1 + Decimal(str(buffer_fraction)))).to_integral_value(rounding=ROUND_CEILING)
        rows.append({"item": name, "quantity": int(quantity), "unit": entry["unit"],
                     "source": entry["source"], "coefficient": coefficient, "reserve": buffer_fraction})
    return rows
