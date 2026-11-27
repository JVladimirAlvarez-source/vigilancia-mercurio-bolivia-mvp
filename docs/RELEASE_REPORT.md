# Informe de liberación T08 y T09

**Clasificación B · Prototipo experimental completo técnicamente, pendiente de prueba física.** Uso exclusivo con datos ficticios.

Baseline de liberación T07 `8454def4013ee07d8fc767e39408124cf6a072f7`. El manifiesto de distribución identifica el commit final y contiene ruta, tamaño y SHA-256 de cada archivo. `SHA256SUMS` cubre el manifiesto. El checksum externo de la distribución cubre también esa lista. Se preparó para Debian GNU/Linux 13.7, x86_64, glibc 2.41, CPython 3.12.14 y ABI cp312. La prueba usó SQLite 3.53.1, tres CPU visibles y aproximadamente 9,7 GiB de RAM. En Linux se necesita también la biblioteca nativa `libgomp.so.1` de LightGBM.

## Resultados

| Control | Estado | Evidencia |
|---|---|---|
| Baseline T07 | PASS | `python -m pytest -q`, 178 aprobadas, cero fallos y omitidas. `pip check` y 31 huellas del manifiesto. |
| Regresión T09 | PASS | `T05_REQUIRE_ASSETS=1 python -m pytest -q`, 182 aprobadas, cero fallos, errores u omitidas. Se conservan 190 avisos de SHAP para LightGBM binario. |
| Wheelhouse e instalación | PASS | 84 wheels de ejecución en un entorno limpio. `--no-index --find-links --require-hashes --only-binary=:all:`. Filtro seccomp del proceso aplicado a IPv4/IPv6, incluso en hijos. `pip check`, cinco M1, NLP, Vosk, CP-SAT y SQLite reales. |
| Cohorte ficticia | PASS | Seis CSV keyed con huellas del manifiesto v2. Se comprobó la unión por ID y las particiones 1050/225/225. |
| Voz | PASS técnico | WAV local y edición en Chrome. Extracción deshabilitada hasta confirmación explícita. AppTest prueba invalidación por cambio de texto o audio y revisión individual después de extraer. |
| Captura, clínica y laboratorio | PASS técnico | Chrome creó fichas v1 borrador y v2 finalizada. Se comprobó captura manual, NLP textual y voz, panel laboratorial explícito y persistencia de evaluación. El test del paquete cotejó las dos evaluaciones y el historial. |
| Territorio y exportaciones | PASS técnico | Geografía guardada en Chrome. Selección separada del escenario ficticio, DBSCAN, CP-SAT `OPTIMAL`, insumos y 138,975 km aproximados. Se descargaron CSV clínico, JSON clínico y CSV territorial y se inspeccionaron sus contenidos. JSON territorial y la supresión complementaria se comprobaron en pruebas. |
| Reinicio y respaldo | PASS técnico | Se detectó y corrigió el rechazo de puerto en `TIME_WAIT` sin listener. Se verificó cierre y reinicio con el lanzador y recuperación de v2 en AppTest desde la instalación limpia. El intento de reapertura en Chrome durante el reinicio quedó bloqueado al navegar a la página de error del navegador. Se comprobó respaldo y restauración en una base separada. |
| Loopback y conexiones | PASS en servidor | El lanzador confirmó `http://127.0.0.1:8501` y la escucha se verificó con `ss`. El trazado de conexiones del proceso durante la demostración observó loopback y sockets locales. La inspección completa de solicitudes en el navegador de destino queda para M04. |
| Accesibilidad | PASS parcial de observación | Se usaron controles etiquetados, teclado en selectores, avisos, estados y confirmación. Sigue pendiente una evaluación formal. |
| Pruebas físicas M01/M02 y equipo destino | NOT_RUN | Sin acceso a las interfaces de red ni micrófono físico del equipo. Consulte INSTALL.md. |

La instalación y la evaluación usan componentes reales. Las pruebas de degradación distinguen simulaciones e inyecciones de fallo de los casos con componentes reales. Los controles incluyen artefacto ML alterado o ausente, NLP y Vosk indisponibles, OR-Tools ausente, SQLite bloqueado o con fallo de escritura, conflicto de versión, respaldo corrupto, puerto ocupado y coordenadas inválidas o ausentes.

## Modelo científico y rutas

Se verificaron las 31 huellas SHA-256 del manifiesto v2 original. La paridad del adaptador con el backend, los cinco M1 y la invariancia frente a PII y laboratorio tardío se comprueban en `tests/test_integration.py`. En el recorrido del paquete, las cinco explicaciones SHAP quedaron verificadas para clase positiva 1 y escala log-odds, con residuo máximo de aditividad de `1,3322676295501878e-15`. M3A devolvió `-1` para la ficha de cobertura insuficiente. M3B pasó de no elegible a elegible con el panel y obtuvo `0,3542110970316812`. La evaluación normativa fue Sospechoso. La probabilidad publicada puede incorporar ajuste posterior al modelo independiente que explica SHAP.

Los límites inclusivos sintéticos de cabello son ≥3 y ≥5 µg/g en el generador. El target adicional EPA usa cabello **observado** ≥1 µg/g durante la preparación M1. Los objetivos urinarios sintéticos del generador incluyen ≥20 y ≥50 µg/g en la matriz simulada, con el tratamiento de faltantes del entrenamiento congelado. La confirmación operativa del motor normativo usa sangre **>20 µg/L** y orina **>50 µg/g**, ambas validadas conforme a sus propias reglas. Se conserva la separación de orina por masa y por creatinina. Fuentes: generador versionado, `src/train_models.py`, `src/normative_engine.py` y pruebas normativas.

El escenario territorial conserva **20 = 9 asignadas + 9 georreferenciadas sin asignar + 2 sin geografía**. La auditoría verifica unicidad de los nodos, ida y vuelta al depósito, ausencia de ciclos desconectados, restricciones de jornada y capacidad, suma de distancias, límite entero de CP-SAT y prioridad de cobertura mediante W. Los insumos se calculan sobre la demanda asignada.

## Seguridad y archivos

Las pruebas con marcadores ficticios comprobaron la exclusión de datos privados en listados, instantáneas, auditoría y archivos exportados, y la neutralización de fórmulas CSV. El recorrido instalado verificó la ausencia de audio, transcripción y evidencia en las salidas operativas, SQLite y los mensajes ordinarios del servidor. El TAR.GZ contiene exclusivamente código, recursos verificables y datos de demostración. Las bases, respaldos, trazas, exportaciones de QA y entornos quedan fuera del manifiesto. Los WAV incluidos se generaron por síntesis local a partir de notas ficticias, sin voz personal. Los datos operativos se crean en el destino.

El inventario se generó desde las versiones instaladas de la clausura de producción y se cotejó con las wheels. Se excluyeron pytest y dependencias de desarrollo. Para `srt==3.5.3` se verificó el sdist con SHA-256 `4884315043a4f0740fd1f878ed6caa376ac06d70e135f306a6dc44632eed0cc0`. Se construyó con setuptools 84.2.1, wheel 0.47.0, pip 25.0.1 y `SOURCE_DATE_EPOCH=1767225600`, sin índice ni acceso IP. La wheel quedó en `requirements-lock.txt` con su huella. El modelo Vosk conserva atribución y licencia Apache 2.0. El ZIP original se verificó y los 14 archivos extraídos se compararon byte a byte antes de empaquetar.

G0–G3 y G4 territorial pasan técnicamente. G4 voz pasa con WAV y queda pendiente el micrófono físico. G5 pasa en su subconjunto técnico y queda **DEFERRED** para aceptación física. T08 **PASS técnico**. T09 **PASS técnico**, aceptación física **DEFERRED**. [Comprobaciones y estados](RELEASE_CHECKLIST.md) · [Limitaciones](../LIMITATIONS.md)
