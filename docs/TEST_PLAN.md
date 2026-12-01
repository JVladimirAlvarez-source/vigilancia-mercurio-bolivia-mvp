# TEST_PLAN — Calidad, regresión y aceptación offline
Versión 0.1.0 | Especificación candidata, no informe de ejecución | Base: contrato v2, commit 56408ec57c98006cfc37df4e3fa3d5ce10867927.

## 1. Alcance y fuentes
Aplicar MVP_SPEC, DATA_CONTRACT, capture_schema.json, NLP_SPEC, TERRITORIAL_SPEC y UI_SPEC. Solo datos ficticios. Las pruebas verifican funcionamiento técnico, no eficacia clínica ni certificación normativa. P0 obligatorio; P1 objetivo de demo, fallo explícito y degradación; P2 fuera del alcance. No alterar src/, config/, models/ ni manifiesto para hacer pasar pruebas. No entrenar en interfaz. Si la rama cambió, comparar contra la base y documentar discrepancias antes de editar. Guardar evidencia local sin PII en data/local/qa/.

## 2. Puertas de calidad
| Puerta | Requisito | Evidencia | Si falla |
|---|---|---|---|
| G0 baseline | Python 3.12, dependencias, hashes y pruebas previas | commit, pip freeze, salida pytest y carga | preservar diagnóstico; no ocultar fallos ni alterar hashes |
| G1 contrato | C01–C07 con aceptación estructural de T01-R y aceptación funcional en T03/T06 | tests/test_contract.py, tests/test_capture.py, AppTest y pruebas de integración | bloquear integración de campo discrepante |
| G2 captura | SQLite, versionado, revisión NLP y exportación | test_storage, test_nlp, test_capture | P0 no liberable |
| G3 inferencia | M1/M3A/M3B intactos, separación temporal | regresión y pruebas de integración | captura autónoma; RF04 no completado |
| G4 módulos P1 | voz, territorio, rutas | resultados reales y limitaciones | declarar no completado sin bloquear P0 |
| G5 release | operación física offline, recuperación, ausencia de exposición externa | acta de prueba manual | no declarar offline verificado ni release completo |

## 3. Matriz de pruebas ejecutables
Los nombres de archivos nuevos son propuestas; conservar las pruebas originales. Cada fila requiere al menos un caso automatizado, salvo M (manual). Pruebas con tmp_path y fixtures ficticios; ninguna escribe sobre data/ de trabajo ni sobre modelos originales. Utilizar pytest, Streamlit AppTest y monkeypatch únicamente para simular fallos; una prueba con mocks no acredita inferencia ni voz reales.

| ID / requisito | Escenario y resultado esperado | Archivo propuesto |
|---|---|---|
| B01 RF04 | load_artifacts real y contrato 2; rechaza copia de artefacto alterada | tests/test_app.py existente |
| B02 RF04 | comparar hashes de src/*.py, config/*.json y artefactos; no aceptar cambios | tests/test_inference.py / test_release.py nuevo |
| B03 RF04 | cohorte keyed regenerada en directorio limpio; verificar manifiesto y particiones 1050/225/225, row_id único y unión 1:1; no asignar por posición | test_release.py |
| C01 RF01 | igualdad ordenada, 82 originales, 11 EXT_, 30 síntomas, 20 operativos, 63 prelab y 34 NLP | test_contract.py |
| C02 RF01 | los 30 síntomas incluyen polineuropatía periférica. El editor generado desde el registro representa cada campo una vez o documenta su derivación | test_contract.py / T03 AppTest |
| C03 RF01 | 0/1/null y siete estados, literal no aplica para derive, grupos originales reservados a captura e indicadores parciales sin respaldo a cero. Ningún widget inicia en No | test_contract.py / T03 |
| C04 RF01 | 0/1/null de dieta crónica llega a recommend_biomarker como False/True/None. Entradas fuera de tipo se rechazan | test_contract.py / T06 |
| C05 RF01 | edad en meses o días sin redondeo, rango en unidad canónica, fecha mensual preservada, frecuencia o duración no comparable excluida con razón | test_contract.py / T03 |
| C06 RF01 | panel explícito, duplicados y unidades incompatibles rechazados, cero/null, cordón explícito. Frecuencia piscívora superior al total y fecha inválida impiden finalizar. Borrador recuperable | test_contract.py / T02–T03/T06 |
| C07 RF01 | cinco vocabularios y valores desconocidos; CI/teléfono con ceros; fecha de notificación operativa. Cargo y otros privados fuera de inferencia y de exportación | test_contract.py / T03/T06 |
| D01 RF02 | crear, cerrar conexión y proceso, reabrir; igualdad de payload, estados, identidad y versión | test_storage.py + M01 |
| D02 RF02 | editar crea nueva versión; snapshot anterior no cambia; no duplicar caso en rerun | test_storage.py |
| D03 RF02 | rollback de identidad, versión, PII y auditoría ante fallo inyectado | test_storage.py |
| D04 RF02 | FK activas por conexión; fallo de versión obsoleta no sobrescribe; parametrización ante comillas y texto SQL | test_storage.py |
| D05 RF02 | JSON estricto sin NaN/Infinity, UTC con zona y fechas clínicas locales; logs sin valores personales | test_storage.py |
| D06 RF02 | fallo de escritura o disco: no afirmar guardado; preservar buffer | test_capture.py |
| N01–N14 RF03 | ejecutar literalmente todos los escenarios de NLP_SPEC, incluida negación coordinada, contraste, pasado, tercero, incertidumbre, conflicto, edad, cefalea y minería | test_nlp.py |
| N15 RF03 | cada alias canónico clínico; offsets Unicode fin exclusivo; coincidencia token completo y solapamientos | test_nlp.py |
| N16 RF03 | allowlist exacta de 34; no PII, ocupación ni dictamen; texto >4000 caracteres sin truncar | test_nlp.py |
| N17 RF03 | aceptar/rechazar individualmente; dato no mencionado intacto; conflicto exige decisión y versión; no escribir desde extractor | test_nlp.py |
| V01 RF06 | WAV local conocido, referencia manual, Vosk real sin red; transcripción editable antes de extraer | test_speech.py + M02 |
| V02 RF06 | modelo ausente, audio inválido, permiso denegado o límite 60 s/5 MiB; texto/manual disponible; no persistir audio | test_speech.py + M02 |
| I01 RF04 | adaptador positivo incluye contexto legítimo de derive, excluye PII, targets, latentes, row_id y laboratorios en snapshot prelab | test_integration.py |
| I02 RF04 | modelo real: salida cinco targets, SHAP de modelos independientes, M3A y aviso experimental; comparar con llamada directa al backend para mismo input | test_integration.py |
| I03 RF04 | añadir/alterar solo laboratorio o PII no cambia vector/predicción M1 para snapshot fijo; no sobreescribir resultado previo | test_integration.py |
| I04 RF04 | categoría inédita se conserva en captura y se proyecta como faltante según transformador congelado; sin fit | test_integration.py |
| I05 RF04 | probable, sospechoso y confirmado según motor existente; confirmación requiere ambos dosajes validados y unidades correctas; aviso de notificación no equivale a envío | tests/test_normative.py + test_integration.py |
| I06 RF04 | sin medición elegible M3B sin puntaje; cero medido no es ausencia; distinguir orina ug/g y ug/g Cr; conflictos de muestras requieren selección | test_integration.py |
| I07 RF04 | motor/artefacto ausente o corrupto: captura y guardado funcionan, inferencia bloqueada; no st.stop global | test_app.py / test_capture.py |
| E01 RF05 | CSV/JSON exportación positiva sin PII, observaciones, firma, targets, latentes ni geografía fina; nulos y metadatos de versión | test_exporter.py |
| E02 RF05 | casos locales separados de cohorte sintética; caracteres Unicode y CSV seguro frente a fórmulas en hojas de cálculo | test_exporter.py |
| T01 RF07 | deduplicar versiones, homónimos separados, coordenadas finitas/rangos/fuente/alcance; faltantes no se convierten en 0,0 | test_territorial.py |
| T02 RF07 | Haversine conocido con tolerancia documentada; DBSCAN dos grupos y ruido, vacío y punto único; determinismo salvo renumeración | test_territorial.py |
| T03 RF07 | conteos vulnerabilidad con desconocidos y OR sin duplicar; demanda sin evaluación o geografía reportada | test_territorial.py |
| T04 RF08 | matriz válida, depósito inicio/fin, capacidad, distancia y tiempo supuesto; verificador independiente de restricciones | test_territorial.py |
| T05 RF08 | capacidad insuficiente, nodo sobredimensionado, solver sin solución, dependencia ausente; no inventar ruta; demanda asignada + no asignada = elegible | test_territorial.py |
| T06 RF08 | estimación ceil con coeficientes explícitos; sin datos no estimar; etiqueta geodésica y ficticia | test_territorial.py |
| U01–U16 | ejecutar todos los criterios UI_SPEC; AppTest para estado, cambio de caso, revisión, guardado, navegación y regresión; manual donde corresponda | test_app.py / test_capture.py + M01–M04 |

## 4. Seguridad y privacidad (solo ficción)
Usar marcadores ficticios únicos para nombre, CI, teléfono, observación y firma; comprobar ausencia en exportación, snapshot de inferencia, log y listado. Verificar que archivos DB, WAL, SHM, backup, audio y QA no se versionen mediante git status y git check-ignore. Sin PII real en fixtures, capturas ni consola. Verificar localhost 127.0.0.1, sin túnel, sin recursos CDN, sin telemetría de Streamlit. SQLite sin cifrado ni autenticación no es apto para datos reales. No confundir pseudonimización y anonimización.

## 5. Ejecución y evidencia
Desde raíz y entorno verificado según DEPLOYMENT.md:
```bash
python -m pip check
python -m pytest -v --junitxml=data/local/qa/pytest.xml
```
Crear carpeta QA previamente. Ejecutar baseline antes de cambios y regresión después; guardar XML separados. Si se modifica navegación, justificar actualización de tests/test_app.py; no eliminar assertions clínicas ni de integridad. Reportar tests passed/failed/skipped/error y motivos; skip de P0 no equivale a aprobado. No imponer cobertura porcentual arbitraria: cobertura de todos los RF P0 y escenarios críticos obligatoria.

M01: desconectar Wi-Fi/Ethernet (mantener loopback), iniciar desde proceso nuevo; crear ficha ficticia, guardar, cerrar servidor, reiniciar, recuperar, editar y exportar. M02: grabar frase de prueba y transcribir con Vosk real; probar negación, edición y fallo de modelo; no conservar voz personal. M03: ejecutar inferencia real, laboratorio y territorio/rutas con datos ficticios; comprobar aviso experimental y restricciones. M04: inspeccionar solicitudes del navegador y conexiones del proceso (herramientas locales del SO); ninguna dependencia externa ni intento de conexión externa de la app durante el flujo. Registrar SO, Python, commit, hash manifiesto, fecha, duración, método y resultado. Desconexión física acredita disponibilidad offline, no por sí sola ausencia de intentos de red.

## 6. Métricas y release
NLP: TP/FP/FN y precision/recall/F1 micro y por campo sobre evaluación separada de desarrollo; sin soporte, no evaluable. Todos los casos críticos N01–N14 deben pasar; cero mutaciones prohibidas. Voz WER y errores clínicos/negaciones; sin umbral clínico inventado. M1 conservar métricas congeladas y paridad de inferencia; no recalibrar en test. Territorio cobertura, ruido, demanda asignada/no asignada, restricciones, distancia geodésica y tiempo cálculo. Medir latencia de arranque, guardado, NLP e inferencia en equipo de demo; reportar observaciones sin SLA no validado.

Acta por prueba: ID, RF, commit, entorno, fixture, esperado, observado, estado PASS/FAIL/SKIP/NOT_RUN, evidencia, incidencia. Release completo solo si G0–G3 y G5 pasan y P1 completados; release parcial demo si P0 pasa y P1 explícitamente faltante; si P0 falla, solo prototipo parcial no aceptado. No certificar normativa ni clínica. Reservar 70 min de ventana propuesta para QA/empaquetado y 20 min reserva/demo; detener ampliaciones si peligra P0.


## 7. Controles de distribución T08 y T09

`tests/test_deployment.py` conserva la regresión previa y agrega controles de integridad y archivos ejecutables ajenos, puerto ocupado, reinicio tras conexiones cerradas y confirmación de voz invalidada por cambios de texto o audio. Los casos con mocks se usan para provocar errores. La instalación limpia, Vosk, modelos clínicos, SHAP y CP-SAT tienen ejecuciones con componentes reales. Para resultados, pendientes físicos y evidencia del recorrido consulte [RELEASE_REPORT.md](RELEASE_REPORT.md).
