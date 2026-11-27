# Acta de liberación — plantilla (sin ejecución)

Fecha: pendiente. Commit base/final: pendiente. SO/arquitectura/Python: pendiente. Huella manifiesto: pendiente. Responsable: pendiente. Todos los estados iniciales NOT_RUN. Usar PASS/FAIL/SKIP/NOT_RUN/DEFERRED con evidencia y motivo. No marcar PASS sin ejecución real.

| Gate | Evidencia exigida | Estado | Ruta/observación |
|---|---|---|---|
| G0 | carga real, hashes, baseline y cohorte keyed verificada | NOT_RUN | — |
| G1 | contrato estructural y circuito de captura, evaluación y exportación | PASS funcional | Contrato, AppTest, evaluación y exportación T06. Flujo NLP con revisión efectiva en navegador local. |
| G2 | captura manual, NLP, SQLite, recuperación, exportación segura | PASS técnico | Revisión individual, reemplazo explícito, aplicación temporal, guardado SQLite y recuperación. Prueba real en navegador y AppTest con privacidad y conflictos. |
| G3 | M1/SHAP/M3A/M3B reales, paridad y no fuga | PASS técnico | Evaluación versionada y pruebas I01–I07 sobre datos ficticios. Regresión T04/T06-B sobre los modelos reales y SHA-256 del manifiesto. Prueba física offline pendiente en G5. |
| G4 voz | Vosk real offline, transcripción editable, fallback | PASS técnico | T05 con WAV real, edición y recuperación. Micrófono y desconexión física pendientes. |
| G4 territorio | DBSCAN y rutas verificadas, demanda no asignada | PASS técnico | T07 con Store SQLite, DBSCAN, CP-SAT real, AppTest y Chrome local. Desconexión física pendiente. |
| G5 | regresión, instalación limpia, prueba física, privacidad y backup | NOT_RUN | — |

## Comprobaciones finales
- [ ] git diff/status sin modificación de backend ni datos sensibles; hashes verificados.
- [ ] pip check y pytest baseline/final con XML; registrar passed/failed/skipped/error.
- [ ] M01: desconexión física, captura, reinicio, recuperación, edición y exportación.
- [ ] M02: grabación/transcripción local real si P1 disponible.
- [ ] M03: inferencia real, laboratorio, territorio/rutas si disponibles.
- [ ] M04: inspección de solicitudes y conexiones externas, localhost únicamente.
- [ ] PII, notas, firma, targets y latentes ausentes de payload analítico y exportación.
- [ ] Verificar respaldo SQLite y restauración en copia, integridad/FK.
- [ ] Bundle por SO/arquitectura, dependencias y recursos locales, arranque documentado.
- [ ] Demo ficticia, aviso experimental, no notificación oficial ni publicación.
- [ ] Reportar requisitos RF01–RF09 con evidencia, bloqueos y acciones pendientes.

## Clasificación
Completo: G0–G3/G5 PASS y P1 aprobados. Parcial demostrable: P0 PASS y P1 pendientes explícitos. Incompleto/no aceptado: cualquier P0 no superado. Sin prueba física: offline no verificado. Todos los estados son no aptos para uso clínico real. Sin autorización, no push, merge, alojamiento remoto ni cambio de visibilidad.

## Acta de pruebas
Por cada ID de TEST_PLAN: commit, entorno, fixture, esperado, observado, estado, evidencia, incidencia. Registrar duración real; no inventar SLA ni métricas. Si pruebas manuales fuera del entorno Codex, responsable humano completa acta. Documentar rollback de código y restauración de datos sin borrar registros existentes.
