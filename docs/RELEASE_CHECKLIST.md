# Acta de liberación técnica — versión 0.2.0

Resultado de referencia del 27 de noviembre de 2026. Baseline T07 `8454def4013ee07d8fc767e39408124cf6a072f7`. Debian 13.7, Linux x86_64, CPython 3.12.14. Manifiesto científico SHA-256 `20a3bdbcb261ac1f024eaf635d77b8ed60d18fcd19f3a5261e7d913c8d0f209c`. El manifiesto de distribución identifica el commit final.

| Gate | Evidencia exigida | Estado | Ruta/observación |
|---|---|---|---|
| G0 | carga real, hashes, baseline y cohorte keyed verificada | PASS | 178 pruebas de entrada, 31 huellas y 1500 filas con particiones verificadas. |
| G1 | contrato estructural y circuito de captura, evaluación y exportación | PASS funcional | Contrato, AppTest, evaluación y exportación T06. Flujo NLP con revisión efectiva en navegador local. |
| G2 | captura manual, NLP, SQLite, recuperación, exportación segura | PASS técnico | Revisión individual, reemplazo explícito, aplicación temporal, guardado SQLite y recuperación. Prueba real en navegador y AppTest con privacidad y conflictos. |
| G3 | M1/SHAP/M3A/M3B reales, paridad y no fuga | PASS técnico | Evaluación versionada y pruebas I01–I07 sobre datos ficticios. Regresión T04/T06-B sobre los modelos reales y SHA-256 del manifiesto. Prueba física offline pendiente en G5. |
| G4 voz | Vosk real offline, transcripción editable, fallback | PASS técnico | T05 con WAV real, edición y recuperación. Micrófono y desconexión física pendientes. |
| G4 territorio | DBSCAN y rutas verificadas, demanda no asignada | PASS técnico | T07 con Store SQLite, DBSCAN, CP-SAT real, AppTest y Chrome local. Desconexión física pendiente. |
| G5 | regresión, instalación limpia, prueba física, privacidad y backup | DEFERRED | Subconjunto técnico PASS. 182 pruebas, instalación limpia con bloqueo IP, respaldo y restauración. Pruebas físicas y M04 en destino NOT_RUN. |

## Comprobaciones finales
- [x] git diff/status sin modificación de backend ni datos sensibles; hashes verificados.
- [x] pip check y pytest baseline/final con XML; registrar passed/failed/skipped/error.
- [ ] M01: desconexión física, captura, reinicio, recuperación, edición y exportación.
- [ ] M02: grabación/transcripción local real si P1 disponible.
- [ ] M03: inferencia real, laboratorio, territorio/rutas si disponibles.
- [ ] M04: inspección de solicitudes y conexiones externas, localhost únicamente.
- [x] PII, notas, firma, targets y latentes ausentes de payload analítico y exportación.
- [x] Verificar respaldo SQLite y restauración en copia, integridad/FK.
- [x] Bundle por SO/arquitectura, dependencias y recursos locales, arranque documentado.
- [x] Demo ficticia, aviso experimental, no notificación oficial ni publicación.
- [ ] Reportar requisitos RF01–RF09 con evidencia, bloqueos y acciones pendientes.

## Clasificación
Completo: G0–G3/G5 PASS y P1 aprobados. Parcial demostrable: P0 PASS y P1 pendientes explícitos. Incompleto/no aceptado: cualquier P0 no superado. Sin prueba física: offline no verificado. Todos los estados son no aptos para uso clínico real. Sin autorización, no push, merge, alojamiento remoto ni cambio de visibilidad.

## Acta de pruebas
Por cada ID de TEST_PLAN: commit, entorno, fixture, esperado, observado, estado, evidencia, incidencia. Registrar duración real; no inventar SLA ni métricas. Si pruebas manuales fuera del entorno Codex, responsable humano completa acta. Documentar rollback de código y restauración de datos sin borrar registros existentes.

Acta técnica y comandos en [RELEASE_REPORT.md](RELEASE_REPORT.md).
