# TASKS — Backlog ejecutable y dependencias

Las tareas sin evidencia ejecutada se registran como NOT_RUN. T00/G0 y B01–B03 cuentan con evidencia previa; T01-R consolida el contrato estructural. Presupuesto de seis horas, no garantía. P0 obligatorio; P1 objetivos de demo con degradación explícita; P2 fuera de alcance. Cada tarea entrega diff, tests y evidencia en data/local/qa/ (ignorado). No cambiar backend congelado. Rutas nuevas son propuestas de implementación.

| ID | Prioridad | Dependencias | Responsable | Archivos propios | Entrega y aceptación |
|---|---|---|---|---|---|
| T00 | P0 | — | Integrador | ninguno de backend; evidencia QA local | HEAD, versiones, hashes, baseline pytest, carga real; regenerar keyed solo en destino limpio y comprobar manifiesto. G0/B01–B03. |
| T01 | P0 | T00 | Integrador | app/capture_schema.json, app/capture_contract.py, tests/test_contract.py | Verificar 82/11/30/63 y 20 adicionales; resolver discrepancias sin inventar; 34 NLP autorizados. G1/C01–C07. |
| T01-R | P0 | T01 | Integrador | app/capture_schema.json, app/capture_contract.py, tests/test_contract.py, docs/CONTRACT_DECISIONS.md, docs de contrato | Resolución de C02–C07 y contrato estructural v0.2.0. La aceptación funcional queda en T03/T06. |
| T02 | P0 | T01-R estructural | A | app/storage.py, app/storage_schema.sql, tests/test_storage.py | Diez tablas de DATA_CONTRACT v0.2.0, versiones, paneles explícitos, transacciones, privacidad, respaldo y restauración. T02 PASS en API SQLite; integración de UI y prueba manual M01 pendientes. |
| T03 | P0 | T01-R estructural,T02 | A | app/capture.py, app/app.py, tests/test_capture.py, tests/test_app.py | Editor, laboratorio manual y recuperación versionada. C02 verificado en AppTest. Aceptación de inferencia y exportación en T06. |
| T04 | P0 | T01-R estructural | B | app/nlp_engine.py, app/nlp_patterns.json, tests/test_nlp.py | extract_entities/review_proposals según NLP_SPEC, N01–N17 PASS. 34 campos autorizados, revisión en memoria y evaluación funcional ficticia. |
| T05 | P1 | T04 | B | app/voice_engine.py, app/voice_ui.py, tests/test_speech.py, tests/test_speech_integration.py | PASS técnico con Vosk real, WAV y revisión en Chrome, fallback y privacidad verificados. Micrófono físico y desconexión física pendientes en el equipo destino. |
| T06 | P0 | T02,T03,T04 | Integrador | app/inference_adapter.py, app/exporter.py, app/app.py, tests/test_integration.py, tests/test_exporter.py, tests/test_app.py | T06-A evaluación persistida. T06-C CSV/JSON locales. T06-B PASS técnico. Revisión humana en navegador, guardado explícito y recuperación; aceptación funcional G1/G2 en prueba local. Instalación y desconexión física pendientes en T08/T09. |
| T07 | P1 | T01-R estructural,T02 | C | app/territorial.py, app/territorial_ui.py, tests/test_territorial.py, tests/test_territorial_integration.py | PASS técnico con SQLite versionado, DBSCAN, OR-Tools real, conservación de demanda, AppTest y CSV en Chrome. Prueba física diferida a T09. |
| T08 | P0 | T06; T05/T07 si disponibles | Integrador | app/app.py (integración final), requirements-offline.txt, scripts/setup_offline.py, scripts/start_offline.py, .streamlit/config.toml, .gitignore, app/README.md | PASS técnico en Debian 13 x86_64. Wheelhouse de 84 dependencias, instalación limpia con bloqueo IP, localhost y recuperación. |
| T09 | P0 | T08 | QA/integrador | docs/RELEASE_CHECKLIST.md (solo resultado si autorizado), evidencia QA local | PASS técnico con 182 pruebas y clasificación B. Micrófono y aceptación física en destino NOT_RUN. |

## Interfaces fijadas en T01-R
T02, T03, T04, T06 y T07 consumen las firmas, tipos, errores e invariantes de DATA_CONTRACT v0.2.0. T03 genera el editor desde el registro con una sola instancia por field_id y prueba cobertura de los 30 síntomas. La aceptación funcional de G1 se completa en las tareas de integración. La persistencia debe seguir disponible ante un fallo de load_artifacts.

## Bloqueos conocidos
- T00 verificó las huellas keyed y el manifiesto v2. La discrepancia histórica del generador se conserva en CONTRACT_DECISIONS.
- El periodo de quema y las duraciones sin base de equivalencia siguen pendientes. Capturar originales y excluir entradas incompatibles de la proyección.
- Correspondencia normativa por ítem pendiente; no certificar. NLP ocupacional pendiente de aprobación de allowlist; registrar texto como observación restringida, no inferir exposición.
- Coordenadas y logística reales ausentes: fixtures ficticios únicamente. Equipo destino y disponibilidad de wheels/voz pendientes.

## Definition of Done por tarea
Implementación + pruebas nuevas + regresión pertinente + evidencia reproducible + diff limitado + reporte de bloqueos. Si un requisito P0 queda bloqueado, no etiquetar release aceptado. No hacer commit/push/merge salvo autorización. Si no hay agentes paralelos, ejecutar T00→T01→T01-R→T02→T03→T04→T06→T05→T07→T08→T09, priorizando pruebas P0.
