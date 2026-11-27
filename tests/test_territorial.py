"""Contratos espaciales, optimización real, conservación y privacidad en T07."""

import csv
from datetime import UTC, datetime
import io
import json
from pathlib import Path
import socket
import sys

import pytest

from app.exporter import export_territorial
from app.storage import snapshot_sha256
from app.territorial import (
    EARTH_KM, aggregate_demand, cluster_communities, estimate_supplies, haversine_km, optimize_routes, prioritize,
)
from app.territorial_ui import demo_records

FIXTURE = Path(__file__).parent / "fixtures/territorial/demo.json"
DEMO = json.loads(FIXTURE.read_text(encoding="utf-8"))
INSTANT = "2026-04-01T00:00:00+00:00"
CUTOFF = datetime(2026, 4, 2, tzinfo=UTC)
DIGEST = "a" * 64
DEPOT = {"latitude": 0, "longitude": 0}
SERVICE = {"time_limit_seconds": 3.0, "service_minutes_per_patient": 5}


def case(cid, version=1, patient="p1", status="validated", **values):
    return {"case_id": cid, "version": version, "patient_id": patient, "record_status": status,
            "values": values, "updated_at": INSTANT}


def geography(cid, version=1, name="FIC-A", lat=0, lon=0, scope="community"):
    return {"case_id": cid, "case_version": version, "community_id": name, "latitude": lat, "longitude": lon,
            "scope": scope, "source": "FUENTE FICTICIA PRIVADA", "accuracy_m": None, "recorded_at": INSTANT}


def prediction(cid, version=1, alert=True, when=INSTANT, panel=None):
    snapshot = {"model": {"edad": 30}, "normative": {}}
    return {"case_id": cid, "case_version": version, "created_at": when, "panel_id": panel,
            "input_snapshot": snapshot, "input_sha256": snapshot_sha256(snapshot), "manifest_sha256": DIGEST,
            "result": {"m1": {"target": {"alerta_triaje": alert}}}}


def test_current_deduplication_vulnerability_and_versioned_prediction():
    a = case("a", 2, edad=17, embarazo_actual=1)
    b = case("b", edad=21, lactancia_actual=1)
    cases = [case("a"), a, a, b, case("c"), case("c", 2, status="draft"), case("d", status="archived")]
    geo = [geography("a", 1, lat=90), geography("a", 2), geography("b")]
    older = "2026-03-31T00:00:00+00:00"
    pred = [prediction("a", 1), prediction("a", 2, when=older), prediction("a", 2, alert=False),
            prediction("a", 2, alert=False), prediction("a", 2, panel="lab"),
            prediction("b", when="2026-04-03T00:00:00+00:00"),
            prediction("b") | {"input_sha256": "bad"}]
    row, = aggregate_demand(cases, pred, geo, cutoff=CUTOFF, manifest_sha256=DIGEST)
    assert row["estimated_visits"] == row["notification_count"] == 2
    assert row["distinct_patients_known"] == 1 and row["vulnerability"]["any"] == {"yes": 1, "unknown": 0}
    assert row["vulnerability"]["embarazo"]["yes"] == row["vulnerability"]["lactancia"]["yes"] == 1
    assert (row["evaluated_count"], row["unevaluated_count"], row["experimental_alerts"]) == (1, 1, 0)
    assert row["version_min"] == 1 and row["version_max"] == 2
    assert row["latitude"] == 0 and "patient_id" not in row
    tie, = aggregate_demand([a], [prediction("a", 2), prediction("a", 2, alert=False)], geo,
                            cutoff=CUTOFF, manifest_sha256=DIGEST)
    assert tie["evaluated_count"] == 0 and tie["georeferenced"] and "evaluation_tie" in tie["geography_issues"]
    with pytest.raises(ValueError, match="contradictorios"):
        aggregate_demand([a, a | {"patient_id": "different"}], [], [])


def test_spatial_conflicts_missing_invalid_and_scope():
    cases = [case(x, 2 if x == "g" else 1, municipio="Otro" if x == "h" else "Ficticio") for x in "abcdefgh"]
    geo = [geography("a", name="shared"), geography("b", name="shared", lon=0.1),
           geography("c", name="bad", lat=float("nan")), geography("d", name="empty", lat=None, lon=None),
           geography("e", name=None), geography("f", scope="facility"),
           geography("g", 1), geography("h", name="shared")]
    rows = aggregate_demand(cases, [], geo, cutoff=CUTOFF)
    assert sum(r["estimated_visits"] for r in rows) == 8
    assert all(not r["georeferenced"] for r in rows)
    issues = {r["community_id"]: set(r["geography_issues"]) for r in rows}
    assert issues == {
        "bad": {"invalid_coordinates"}, "empty": {"missing_coordinates"},
        "shared": {"coordinate_conflict", "community_identity_conflict"},
        None: {"missing_community_id", "other_scope", "missing_geography"},
    }
    facilities = aggregate_demand(cases, [], geo, scope="facility", cutoff=CUTOFF)
    assert sum(r["estimated_visits"] for r in facilities if r["georeferenced"]) == 1
    duplicated = [geography("a"), geography("a", lon=3)]
    row, = aggregate_demand(cases[:1], [], duplicated, cutoff=CUTOFF)
    assert row["geography_issues"] == ["duplicate_geography_conflict"]
    same, = aggregate_demand(cases[:1], [], [geography("a")] * 2, cutoff=CUTOFF)
    assert same["notification_count"] == 1 and same["georeferenced"]


def demo():
    cases, preds, geo, digest = demo_records(DEMO, "community")
    return aggregate_demand(cases, preds, geo, cutoff=CUTOFF, manifest_sha256=digest)


def test_haversine_dbscan_and_prioritization():
    assert haversine_km((0, 0), (0, 1)) == pytest.approx(111.19508)
    assert haversine_km((0, 179), (0, -179)) == pytest.approx(222.39016)
    rows = demo()
    clustered = cluster_communities(rows)
    assert clustered == cluster_communities(rows[::-1])
    assert clustered["eps_radians"] == 10 / EARTH_KM
    assert (clustered["clusters"], clustered["isolated"]) == (2, 1)
    assert clustered["demand_by_cluster"] == {-1: 6, 0: 7, 1: 5}
    assert (clustered["georeferenced_demand"], clustered["unlocated_demand"]) == (18, 2)
    assert cluster_communities([])["communities"] == []
    assert prioritize(rows, "demanda")[0]["community_id"] == "FIC-E"
    assert sorted(r["community_id"] for r in prioritize(rows)) == sorted(r["community_id"] for r in rows)
    with pytest.raises(ValueError):
        cluster_communities(rows, eps_km=0)
    with pytest.raises(ValueError):
        cluster_communities([rows[0], rows[0]])


def test_real_ortools_demo_no_network_and_verified_cost(monkeypatch):
    def denied(*args, **kwargs):
        pytest.fail("No se requiere red para optimizar.")
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    rows = demo()
    plan = optimize_routes(rows, DEMO["depot"], DEMO["fleet"], None, DEMO["service"])
    assert plan["status"] == "partial" and plan["solver_status"] == "OPTIMAL"
    assert plan["planning_demand"] == plan["assigned"] + plan["unassigned"] == 18
    assert plan["assigned"] == 9 and plan["excluded_unlocated"] == 2
    assert {r["community_id"]: r["reason"] for r in plan["unassigned_nodes"]}["FIC-E"] == "above_vehicle_capacity"
    loc = {row["community_id"]: (row["latitude"], row["longitude"]) for row in rows}
    base = tuple(DEMO["depot"].values())
    for route in plan["routes"]:
        sequence = [base, *(loc[cid] for cid in route["communities"]), base]
        expected = sum(round(1000 * haversine_km(i, j)) for i, j in zip(sequence, sequence[1:]))
        assert route["distance_m"] == expected
        assert route["served"] <= route["capacity_patients"] and route["assumed_minutes"] <= 360
    assert plan["distance_m"] == sum(r["distance_m"] for r in plan["routes"])


def node(cid, demand):
    return {"community_id": cid, "estimated_visits": demand, "latitude": 0, "longitude": 0, "georeferenced": True}


def test_coverage_dominates_cost_then_minimizes_distance():
    rows = [node("uno", 1), node("dos", 2), node("dos_lejos", 2)]
    fleet = [{"vehicle_id": "auto", "capacity_patients": 2}]
    matrix = [[0, 1, 50, 300], [1, 0, 30, 200], [50, 30, 0, 150], [300, 200, 150, 0]]
    plan = optimize_routes(rows, DEPOT, fleet, matrix, SERVICE | {"distance_source": "matriz ficticia"})
    assert plan["assigned"] == 2 and plan["distance_m"] == 100 and plan["unassigned"] == 3
    assert plan["routes"][0]["communities"] == ["dos"]


def test_feasible_insufficient_infeasible_and_limits(monkeypatch):
    fleet = [{"vehicle_id": "auto", "capacity_patients": 2, "speed_kmh": 30, "shift_minutes": 10}]
    enough = optimize_routes([node("A", 2)], DEPOT, fleet, None, SERVICE)
    assert enough["status"] == "success" and enough["routes"][0]["assumed_minutes"] == 10
    too_big = optimize_routes([node("A", 3)], DEPOT, fleet, None, SERVICE)
    assert too_big["status"] == "partial" and too_big["unassigned"] == 3 and not too_big["routes"]
    hard = optimize_routes([node("A", 3)], DEPOT, fleet, None, SERVICE | {"require_all": True})
    assert hard["status"] == "infeasible" and hard["solver_status"] == "INFEASIBLE" and hard["distance_m"] is None
    time_infeasible = optimize_routes([node("A", 2)], DEPOT, [fleet[0] | {"shift_minutes": 9}], None,
                                      SERVICE | {"require_all": True})
    assert time_infeasible["status"] == "infeasible"
    empty = optimize_routes([node(None, 3) | {"georeferenced": False}], DEPOT, fleet, None, SERVICE)
    assert empty["status"] == "no_demand" and empty["excluded_unlocated"] == 3
    timed = optimize_routes([node(str(i), 1) for i in range(12)], DEPOT, fleet, None,
                            SERVICE | {"time_limit_seconds": 0.000001})
    assert timed["status"] == "no_solution_found" and timed["solver_status"] == "UNKNOWN" and not timed["routes"]
    invalid = optimize_routes([node("A", 2)], DEPOT, fleet, [[0, -1], [0, 0]], SERVICE | {"distance_source": "demo"})
    assert invalid["status"] == "invalid_input"
    monkeypatch.setitem(sys.modules, "ortools.sat.python.cp_model", None)
    # La importación del paquete puede retener el atributo si ya se cargó.
    from ortools.sat import python
    monkeypatch.delattr(python, "cp_model", raising=False)
    missing = optimize_routes([node("A", 1)], DEPOT, fleet, None, SERVICE)
    assert missing["status"] == "dependency_missing" and missing["unassigned"] == 1


def test_supply_and_public_export_suppression():
    assert [r["quantity"] for r in estimate_supplies(9, DEMO["supplies"], 0.1)] == [10, 5]
    with pytest.raises(ValueError):
        estimate_supplies(9, {"sobres": {"coefficient": 2}}, 0.1)
    cluster = cluster_communities(demo())
    plan = optimize_routes(cluster["communities"], DEMO["depot"], DEMO["fleet"], None, DEMO["service"])
    report = {"origin": "scenario", "scope": "community", "cutoff_date": "2026-04-02",
              "clustering": cluster, "plan": plan, "fleet": DEMO["fleet"], "service": DEMO["service"],
              "patient_id": "NO_EXPORTAR", "notes": "NO_EXPORTAR"}
    for fmt in ("csv", "json"):
        document = export_territorial(report, format=fmt)
        data = document.content.decode()
        assert all(token not in data for token in ("FIC-", "latitude", "NO_EXPORTAR", "-65."))
        row = (json.loads(data)["territorio"] if fmt == "json" else next(csv.DictReader(io.StringIO(data))))
        assert int(row["notificaciones"]) == 20
        assert all(row[k] is None if fmt == "json" else row[k] == "" for k in (
            "demanda_georreferenciada", "demanda_no_georreferenciada", "distancia_geodesica_m",
            "demanda_asignada", "demanda_no_asignada",
        ))
    tiny = cluster | {"georeferenced_demand": 2, "unlocated_demand": 0}
    with pytest.raises(ValueError, match="cinco"):
        export_territorial(report | {"clustering": tiny}, format="json")
