"""Presentación local y captura explícita de geografía por versión."""

from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from app.exporter import export_territorial
from app.storage import StorageError, snapshot_sha256
from app.territorial import (
    PRIORITIES, VULNERABILITIES, aggregate_demand, cluster_communities, estimate_supplies,
    optimize_routes, prioritize, read_current_records,
)

TERRITORIAL_VIEW = "Territorio y brigadas"
_SCOPE = {"community": "Comunitario", "facility": "Institucional"}
_ORIGIN = {"scenario": "Escenario ficticio", "local": "Fichas persistidas"}
_NOTICE = "Datos y rutas demostrativos, no operativos. Solo ubicaciones ficticias y ninguna coordenada domiciliaria."
_DEMO = Path(__file__).resolve().parents[1] / "tests/fixtures/territorial/demo.json"
_GEO_ISSUES = {
    "missing_geography": "Sin geografía vigente", "missing_coordinates": "Sin coordenadas",
    "invalid_coordinates": "Coordenadas o precisión inválidas", "other_scope": "Alcance diferente",
    "coordinate_conflict": "Coordenadas contradictorias", "duplicate_geography_conflict": "Registros incompatibles",
    "missing_community_id": "Sin identificador comunitario", "missing_source": "Sin procedencia",
    "community_identity_conflict": "Identificador compartido por lugares distintos",
    "evaluation_tie": "Evaluaciones simultáneas incompatibles",
}
_STATES = {
    "success": "Cobertura completa", "partial": "Cobertura parcial", "no_demand": "Sin demanda georreferenciada",
    "infeasible": "Inviabilidad demostrada", "no_solution_found": "Sin solución dentro del límite",
    "dependency_missing": "OR-Tools no está disponible", "invalid_input": "Configuración inválida",
    "invalid_solution": "La verificación independiente rechazó la solución",
}


def render_geography(storage, case_id, version, *, allow_copy):
    with st.expander("Geografía de la versión"):
        st.caption(_NOTICE)
        try:
            rows = storage.get_territorial_data(case_id, version)
            st.caption(f"Caso {case_id} · versión {version}. Cada nueva versión requiere un registro geográfico propio.")
            if rows:
                st.dataframe([{
                    "Identificador": r["community_id"], "Alcance": _SCOPE[r["scope"]], "Latitud": r["latitude"],
                    "Longitud": r["longitude"], "Fuente": r["source"], "Precisión (m)": r["accuracy_m"],
                    "Registro UTC": r["recorded_at"],
                } for r in rows], hide_index=True)
            else:
                st.info("Sin geografía en esta versión.")
            remaining = [scope for scope in _SCOPE if scope not in {row["scope"] for row in rows}]
            if rows:
                st.caption("Una nueva versión conserva la ficha y su estado. Registre de nuevo la geografía de cada alcance aplicable.")
                if st.button("Crear nueva versión para corregir geografía", disabled=not allow_copy):
                    return True
            if not remaining:
                return False
            with st.form(f"geo:{case_id}:{version}"):
                community = st.text_input("Identificador comunitario o institucional")
                scope = st.selectbox("Alcance del registro", remaining, format_func=_SCOPE.__getitem__)
                source = st.text_input("Fuente geográfica ficticia")
                a, b, c = st.columns(3)
                latitude = a.number_input("Latitud WGS84", min_value=-90.0, max_value=90.0, value=None, format="%.6f")
                longitude = b.number_input("Longitud WGS84", min_value=-180.0, max_value=180.0, value=None, format="%.6f")
                accuracy = c.number_input("Precisión (m)", min_value=0.0, value=None)
                submitted = st.form_submit_button("Guardar geografía")
            if submitted:
                if storage.get_case(case_id)["version"] != version:
                    st.warning("La versión cambió. Abra la versión vigente para registrar geografía.")
                    return
                storage.save_territorial_data(case_id, version, community_id=community.strip(), scope=scope,
                                              source=source.strip(), latitude=latitude, longitude=longitude,
                                              accuracy_m=accuracy)
                st.rerun()
        except StorageError as exc:
            st.error(f"Operación geográfica sin confirmar ({exc.code}).")
    return False


def demo_records(scenario, scope):
    cases, predictions, geography = [], [], []
    timestamp = "2000-01-01T00:00:00+00:00"
    digest = sha256(b"fixture-territorial").hexdigest()
    for place in scenario["places"]:
        for i in range(place["count"]):
            cid = f'{place["id"]}-{i}'
            cases.append({
                "case_id": cid, "patient_id": f'{place["id"]}-P{i // 2}', "version": 1,
                "updated_at": timestamp, "schema_version": "0.2.0", "record_status": "validated",
                "values": {"edad": 16 if i % 3 == 0 else 35, "embarazo_actual": 0 if i % 2 else None},
            })
            if scope == "community":
                geography.append({
                    "case_id": cid, "case_version": 1, "community_id": place["id"], "scope": scope,
                    "latitude": place["latitude"], "longitude": place["longitude"],
                    "source": "escenario_ficticio", "accuracy_m": None, "recorded_at": timestamp,
                })
            if i % 2 == 0:
                snapshot = {"model": {"edad": cases[-1]["values"]["edad"]}, "normative": {}}
                predictions.append({
                    "case_id": cid, "case_version": 1, "input_snapshot": snapshot,
                    "input_sha256": snapshot_sha256(snapshot), "manifest_sha256": digest, "created_at": timestamp,
                    "result": {"m1": {"indicador_ficticio": {"alerta_triaje": i == 0}}},
                })
    return cases, predictions, geography, digest


def _plan_parameters(scenario):
    with st.expander("Depósito, brigadas e insumos", expanded=True):
        a, b, c = st.columns(3)
        depot = {
            "latitude": a.number_input("Latitud del depósito", -90.0, 90.0, scenario["depot"]["latitude"]),
            "longitude": b.number_input("Longitud del depósito", -180.0, 180.0, scenario["depot"]["longitude"]),
        }
        count = c.number_input("Número de brigadas", 1, 12, len(scenario["fleet"]))
        fleet = []
        for index in range(count):
            template = scenario["fleet"][index % len(scenario["fleet"])]
            a, b, c, d = st.columns(4)
            fleet.append({
                "vehicle_id": f"Brigada {index + 1}",
                "capacity_patients": a.number_input(f"Capacidad {index + 1}", 1, value=template["capacity_patients"]),
                "max_distance_km": b.number_input(f"Distancia máxima {index + 1} (km)", 0, value=template["max_distance_km"]),
                "shift_minutes": c.number_input(f"Jornada máxima {index + 1} (min)", 1, value=template["shift_minutes"]),
                "speed_kmh": d.number_input(f"Velocidad supuesta {index + 1} (km/h)", 1, value=template["speed_kmh"]),
            })
        a, b, c = st.columns(3)
        config = {
            "service_minutes_per_patient": a.number_input("Servicio por consulta (min)", 1, value=scenario["service"]["service_minutes_per_patient"]),
            "time_limit_seconds": b.number_input("Límite del solver (s)", 0.1, 60.0, float(scenario["service"]["time_limit_seconds"])),
            "require_all": c.checkbox("Exigir cobertura completa"),
        }
        st.caption("Velocidades y coeficientes ficticios. Los tiempos incluyen desplazamiento aproximado y servicio.")
        reserve = st.slider("Reserva logística", 0.0, 1.0, scenario["reserve"])
        coefficients = {name: row | {"coefficient": st.number_input(f"{name} por consulta", min_value=0.0,
                                                                   value=float(row["coefficient"]))}
                        for name, row in scenario["supplies"].items()}
    return depot, fleet, config, coefficients, reserve


def _plot(rows, depot, plan):
    points = [r for r in rows if r["georeferenced"]]
    figure = go.Figure()
    for label in sorted({r["cluster"] for r in points}):
        group = [r for r in points if r["cluster"] == label]
        figure.add_scatter(x=[r["longitude"] for r in group], y=[r["latitude"] for r in group],
                           mode="markers", name="Aisladas" if label == -1 else f"Grupo {label + 1}",
                           marker={"size": 12}, text=[r["community_id"] for r in group])
    locations = {r["community_id"]: (r["longitude"], r["latitude"]) for r in points}
    base = depot["longitude"], depot["latitude"]
    figure.add_scatter(x=[base[0]], y=[base[1]], mode="markers", marker={"symbol": "diamond", "size": 12},
                       name="Depósito")
    for route in plan["routes"] if plan else ():
        sequence = [base, *(locations[cid] for cid in route["communities"]), base]
        x, y = zip(*sequence, strict=True)
        figure.add_scatter(x=x, y=y, mode="lines", line={"dash": "dot"}, name=route["vehicle_id"])
    figure.update_layout(xaxis_title="Longitud WGS84", yaxis_title="Latitud WGS84", height=420)
    st.caption("Plano de coordenadas ficticias. Las líneas muestran secuencias geodésicas aproximadas.")
    st.plotly_chart(figure, width="stretch")


def _table(rows, policy):
    st.dataframe([{
        "Comunidad": row["community_id"] or "Sin comunidad resoluble",
        "Notificaciones": row["notification_count"], "Consultas estimadas": row["estimated_visits"],
        "Pacientes distintos conocidos": row["distinct_patients_known"],
        "Sin ID de paciente": row["notifications_without_patient_id"],
        "Vulnerables conocidos": row["vulnerability"]["any"]["yes"],
        "Vulnerabilidad desconocida": row["vulnerability"]["any"]["unknown"],
        **{f"{key} (+ / ?)": f'{row["vulnerability"][key]["yes"]} / {row["vulnerability"][key]["unknown"]}'
           for key in VULNERABILITIES},
        "Evaluadas": row["evaluated_count"], "Sin evaluación": row["unevaluated_count"],
        "Alertas experimentales": row["experimental_alerts"], "Georreferenciada": row["georeferenced"],
        "Fuente": ", ".join(row["geographic_sources"]), "Sin precisión declarada": row["accuracy_unknown_count"],
        "Avisos": ", ".join(_GEO_ISSUES[issue] for issue in row["geography_issues"]),
    } for row in prioritize(rows, policy)], hide_index=True)


def _summary(rows):
    cols = st.columns(4)
    cols[0].metric("Notificaciones", sum(row["notification_count"] for row in rows))
    cols[1].metric("Consultas estimadas georreferenciadas", sum(row["estimated_visits"] for row in rows if row["georeferenced"]))
    cols[2].metric("Consultas estimadas sin georreferenciar", sum(row["estimated_visits"] for row in rows if not row["georeferenced"]))
    cols[3].metric("Comunidades o instituciones identificadas", sum(row["community_id"] is not None for row in rows))


def render_territory(storage):
    st.subheader(TERRITORIAL_VIEW)
    st.warning(_NOTICE)
    origin = st.radio("Fuente territorial", tuple(_ORIGIN), format_func=_ORIGIN.__getitem__, horizontal=True)
    scope = st.radio("Alcance territorial", tuple(_SCOPE), format_func=_SCOPE.__getitem__, horizontal=True)
    try:
        scenario = json.loads(_DEMO.read_text(encoding="utf-8"))
        cutoff = datetime.now(UTC)
        if origin == "scenario":
            cases, predictions, geo, digest = demo_records(scenario, scope)
        else:
            storage.initialize_database()
            cases, predictions, geo = read_current_records(storage)
            digest = None
        rows = aggregate_demand(cases, predictions, geo, scope=scope, cutoff=cutoff, manifest_sha256=digest)
    except (StorageError, OSError, ValueError):
        st.error("No se pudo cargar el alcance territorial. Revise la base local o el escenario y vuelva a abrir la vista.")
        return
    st.caption("Demanda estimada de una consulta por notificación vigente validada. Los pacientes se deduplican dentro de cada grupo.")
    if origin == "scenario":
        st.caption("Las evaluaciones y alertas del escenario son simuladas. Las fichas locales usan evaluaciones guardadas.")
    _summary(rows)
    left, middle, right = st.columns(3)
    eps = left.number_input("Radio DBSCAN (km)", 0.01, 20000.0, 10.0)
    minimum = middle.number_input("Mínimo de comunidades", 1, value=2)
    policy = right.selectbox("Orden descriptivo", PRIORITIES)
    cluster_key = snapshot_sha256({"origin": origin, "scope": scope, "rows": rows, "eps": eps, "minimum": minimum,
                                   "versions": sorted((case["case_id"], case["version"]) for case in cases)})
    if st.session_state.get("territory_cluster_key") != cluster_key:
        st.session_state.pop("territory_cluster", None)
        st.session_state.pop("territory_plan", None)
    if st.button("Calcular agrupaciones"):
        st.session_state["territory_cluster_key"] = cluster_key
        st.session_state["territory_cluster"] = cluster_communities(rows, eps, minimum), cutoff.date().isoformat()
        st.session_state.pop("territory_plan", None)
    snapshot = st.session_state.get("territory_cluster")
    _table(rows, policy)
    if snapshot is None:
        return
    cluster, cutoff_date = snapshot
    a, b = st.columns(2)
    a.metric("Agrupaciones", cluster["clusters"])
    b.metric("Puntos aislados", cluster["isolated"])
    depot, fleet, service, coefficients, reserve = _plan_parameters(scenario)
    plan_key = snapshot_sha256({"cluster": cluster_key, "depot": depot, "fleet": fleet, "service": service})
    if st.session_state.get("territory_plan_key") != plan_key:
        st.session_state.pop("territory_plan", None)
    if st.button("Optimizar brigadas"):
        st.session_state["territory_plan_key"] = plan_key
        with st.spinner("Calculando rutas locales…"):
            st.session_state["territory_plan"] = optimize_routes(cluster["communities"], depot, fleet, None, service)
    plan = st.session_state.get("territory_plan")
    _plot(cluster["communities"], depot, plan)
    if plan is None:
        return
    st.subheader("Plan logístico")
    status = _STATES[plan["status"]]
    if plan["solver_status"]:
        status += f' · {plan["solver_status"]}'
    st.write(status)
    a, b, c = st.columns(3)
    a.metric("Demanda asignada", plan["assigned"])
    b.metric("Demanda no asignada con ubicación", plan["unassigned"])
    c.metric("Distancia geodésica total", (f'{plan["distance_m"] / 1000:.3f} km' if plan["distance_m"] is not None else "—"))
    st.caption(f'Fuera del problema por falta de ubicación: {plan["excluded_unlocated"]}.')
    if plan["routes"]:
        st.dataframe([{"Brigada": route["vehicle_id"],
                       "Secuencia": " → ".join(["Depósito", *route["communities"], "Depósito"]),
                       "Demanda": route["served"], "Capacidad": route["capacity_patients"],
                       "Distancia (km)": route["distance_m"] / 1000, "Minutos supuestos": route["assumed_minutes"]}
                      for route in plan["routes"]], hide_index=True)
    if plan["unassigned_nodes"]:
        st.dataframe([{"Nodo sin asignar": row["community_id"], "Demanda": row["demand"],
                       "Motivo": "Supera toda capacidad individual" if row["reason"] == "above_vehicle_capacity"
                       else "Sin cobertura en el resultado"} for row in plan["unassigned_nodes"]], hide_index=True)
    st.subheader("Insumos para consultas asignadas")
    st.dataframe(estimate_supplies(plan["assigned"], coefficients, reserve), hide_index=True)
    st.caption("Exportación por alcance con supresión de grupos pequeños. La combinación con otras fuentes puede permitir reidentificación.")
    fmt = st.radio("Formato territorial", ("CSV", "JSON"), horizontal=True)
    report = {"origin": origin, "scope": scope, "cutoff_date": cutoff_date, "clustering": cluster,
              "plan": plan, "fleet": fleet, "service": service}
    try:
        document = export_territorial(report, format=fmt.lower())
    except ValueError as exc:
        st.info(str(exc))
    else:
        st.download_button("Descargar agregado territorial", document.content, document.filename, document.media_type)
