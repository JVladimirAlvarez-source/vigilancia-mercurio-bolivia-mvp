# NLP_SPEC — Asistente de captura offline (M3_NLP)
Versión 0.2.0 | Estado: RF03 implementado en T04/T06-B, RF06 verificado por WAV local en T05 | Base backend v2, commit 56408ec57c98006cfc37df4e3fa3d5ce10867927.

## 1. Alcance y dependencias
RF03 (P0): extracción textual en español; RF06 (P1): voz local. No es diagnóstico ni LLM generativo. Fuentes: `app/capture_schema.json`, `docs/DATA_CONTRACT.md`, `docs/MVP_SPEC.md`. La lista positiva actual permite exactamente 34 campos: 30 `clin_35` a `clin_64`, `edad`, `embarazo_actual`, `lactancia_actual`, `consumo_pescado_rio` (30+4). Cualquier ampliación exige cambio explícito y revisado en capture_schema. Ocupación, frecuencia dietética, exposición confirmada, campos operativos, laboratorio, PII y dictamen profesional están deshabilitados en la versión actual. No confundir M3_NLP con M3A/M3B.

Archivos nuevos: `app/nlp_engine.py`, `app/nlp_patterns.json`, `app/voice_engine.py`, `app/voice_ui.py`, `tests/test_nlp.py`, `tests/test_speech.py`. El integrador modifica `app/app.py` y `app/capture.py`. No tocar `src/`, `config/`, artefactos ni manifiesto. Usar spaCy blank('es'), sentencizer, Matcher/PhraseMatcher y regex; sin descargas durante ejecución. Dependencias compatibles con manifiesto, verificadas antes de instalar. Vosk español local opcional; ruta configurable fuera de directorios congelados, por ejemplo `data/local_assets/vosk-es/`.

## 2. Interfaces propuestas
`extract_entities(text: str, schema: dict, source: str) -> list[dict]`: función pura, sin SQLite ni Streamlit. `source` enum nlp_text/nlp_voice. `review_proposals(proposals, decisions, current_record, expected_version) -> patch`: devuelve cambios y conflictos, nunca escribe. `transcribe_audio(wav_bytes: bytes, model_dir: str | Path) -> Transcription` devuelve estado, texto, segmentos, duración, versión del modelo, advertencias y error tipado. El audio se procesa sin escritura a disco. Sin llamadas remotas ni fallbacks cloud.

Cada propuesta incluye `proposal_id` (UUID), `field_id`, `proposed_value` (tipo exacto o null), `evidence`, `span_start`, `span_end` (offsets Unicode en texto original, fin exclusivo), `assertion` (affirmed/negated/uncertain/conflict), `temporality` (current/historical/unknown), `experiencer` (patient/other/unknown), `source`, `review_status` (pending/accepted/rejected), `reason_code`, `rule_id`, `rules_version`. No confianza numérica inventada. Evidencia y texto son sensibles; solo sesión o área restringida, jamás log/CSV/ML.

## 3. Procesamiento determinístico
1. Validar texto no vacío, máximo operativo 4000 caracteres; no truncar silenciosamente. Mantener original y offsets; normalización acentos/case solo para comparar.
2. Cargar aliases de los campos con `nlp_mode=proposal`; patrones adicionales deben apuntar a esos IDs. Comparar tokens completos, resolver coincidencias solapadas con la más específica. Validar el diccionario al iniciar.
3. Delimitar oración y cláusula (puntuación, pero/sin embargo); reglas de negación antes del concepto (niega, no presenta, sin) y coordinación (ni). No extender negación a cláusula afirmativa siguiente. Doble negación o alcance dudoso => uncertain.
4. Marcar incertidumbre (posible, sospecha, podría), pasado (antecedente, tuvo, hace años), sujeto ajeno (madre, hijo, familiar). Si sujeto o temporalidad ambiguos, no convertir a presencia confirmada. No inferir que ausencia de mención es ausencia clínica.
5. Edad: patrón explícito paciente de N años / N años de edad; aceptar solo valor 0–120 años; meses/días a revisión manual, nunca cero por defecto. No tomar edad del familiar. Embarazo/lactancia y consumo de pescado: requerir relación explícita con paciente; mera mención de pescado no basta. Frecuencia semanal permanece sin extracción estructurada. Temblor genérico no equivale necesariamente a temblor distal; cefalea no existe en esquema, conservar nota restringida.
6. Consolidar por field_id: duplicados concordantes se agrupan con evidencia; afirmación y negación incompatibles => conflict y null. Históricos/terceros/inciertos se muestran informativamente sin patch automático.
7. Revisar propuestas antes de aplicarlas. Solo afirmación/negación actuales del paciente o número explícito y válido son aceptables; el resto requiere edición manual independiente. Toda propuesta aceptada debe cumplir tipo/rango del esquema. Si dato observado distinto, exigir decisión explícita de reemplazo y versión vigente. Rechazo no cambia ficha. Confirmación no equivale a dictamen clínico.

## 4. Voz
El asistente acepta micrófono mediante `st.audio_input(sample_rate=16000)` de Streamlit 1.67.0 o carga WAV. Valida RIFF/WAVE, cabecera y tamaños de bloques, PCM lineal de 16 bits, uno o dos canales, 8–48 kHz y un máximo de 60 s y 5 MiB. En estéreo promedia los canales y para otras frecuencias usa remuestreo polifásico local a 16 kHz. El detector de señal rechaza menos de 16 niveles PCM pico a pico tras la mezcla. Los avisos de conversión son `DOWNMIXED_TO_MONO` y `RESAMPLED_TO_16000`.

Se carga Vosk con una ruta de modelo explícita. Solo se conserva el modelo en caché y cada solicitud usa un reconocedor independiente. La salida `status=ok` incluye el texto y los límites de cada segmento cuando Vosk devuelve tiempos de palabra. La salida `status=error` devuelve texto y segmentos vacíos. Los errores de entrada son `INVALID_AUDIO`, `AUDIO_TOO_LARGE`, `AUDIO_TOO_LONG`, `EMPTY_AUDIO` y `SILENT_AUDIO`. Los errores de reconocimiento son `DEPENDENCY_MISSING`, `MODEL_MISSING`, `MODEL_INVALID`, `NO_SPEECH` y `TRANSCRIPTION_FAILED`. La versión se deriva del nombre del directorio cuando sigue la convención Vosk. La salida omite puntuaciones acústicas.

La transcripción editable se mantiene por sesión, caso y versión. El control de audio se reinicia tras cada intento, incluso si falla. `Extraer propuestas` invoca el mismo motor con `nlp_voice`. Se conserva la revisión individual y `Guardar borrador` o `Finalizar ficha` sigue siendo la única acción que crea una versión. Los 34 campos autorizados siguen vigentes. Con fallo del micrófono se puede cargar un WAV. Con fallo de voz queda disponible Texto, y ante fallo del NLP queda disponible la captura manual.

En cinco WAV generados localmente con eSpeak NG 1.52.0, voz `es` a 145 palabras por minuto, el WER fue 14/26 (53,85 %), con 12 sustituciones, una eliminación y una inserción. Una muestra incorporó ruido blanco a 10 dB SNR. Se perdieron «niega» y menciones clínicas. «Ocho meses» conservó la cantidad y la unidad, con un conector omitido, y «cuatro días» perdió la unidad. Revisar la transcripción antes de extraer es indispensable. El corpus mide un recorrido funcional sintético y no representa acentos bolivianos ni lenguas indígenas. [Preparación y reproducibilidad](DEPLOYMENT.md)

## 5. Casos de aceptación mínimos (fixtures ficticios)
| ID | Texto | Resultado esperado |
|---|---|---|
| N01 | Paciente de 28 años, embarazada. Presenta náuseas. | edad=28, embarazo_actual=1, clin_35_nauseas=1, propuestas pendientes |
| N02 | Niega náuseas y vómito. | clin_35_nauseas=0, clin_36_vomito=0 |
| N03 | Niega náuseas, pero presenta tos. | náuseas=0, clin_64_tos=1 |
| N04 | Posible ataxia. | clin_59_ataxia incierto, sin patch |
| N05 | Su madre presenta temblor distal. | clin_62_temblor_distal tercero, sin patch |
| N06 | Tuvo gingivitis hace años. | clin_38_gingivitis histórico, sin patch |
| N07 | Niega tos. Presenta tos. | conflicto, sin patch |
| N08 | Trabaja en minería. Cefalea. | no inventar campo ni exposición confirmada |
| N09 | Consume pescado de río cuatro días por semana. | consumo_pescado_rio=1; frecuencia no extraída |
| N10 | Paciente de 8 meses. | no normalizar edad sin revisión |
| N11 | Paciente sin náuseas. | propuesta 0 no confundida con null |
| N12 | Madre de 30 años, paciente de 7 años. | edad paciente=7 o revisión si ambigüedad, nunca 30 |
| N13 | texto vacío / modelo ausente | error explícito y captura manual disponible |
| N14 | dato confirmado 1 y propuesta 0 | conflicto; no sobrescribir sin decisión explícita |

Pruebas por cada alias canónico de 30 síntomas, offsets con acentos, entradas fuera de rango, reglas de ámbito y allowlist. Reportar TP/FP/FN, precision/recall/F1 micro y por campo (sin soporte => no evaluable); medir por separado errores de contexto. Fixtures de desarrollo y evaluación separados; cero modificaciones prohibidas y 100% de casos críticos anteriores como puerta P0; no extrapolar a clínica. Voz: WER=(S+D+I)/N en clips con referencia manual; reportar errores en términos clínicos y negaciones. Prueba real sin Internet para afirmar voz offline. Si falta Vosk, etiquetar RF06 no completado.


## 6. Implementación textual T04 y T06-B

`app/nlp_engine.py` parte de la lista positiva de `capture_schema.json`. `app/nlp_patterns.json` versiona aliases adicionales y marcadores. Se crea un tokenizador español y un vocabulario transitorio por extracción. Los tokens plegados por acento y mayúsculas mantienen su correspondencia con el original. Los offsets usan índices de caracteres de Python y fin exclusivo. El caché se limita a la configuración y expresiones sin información del caso. Los UUID de propuesta son locales al lote y se derivan de la posición, el campo, la fuente y la versión de reglas. No sirven como claves de caso ni se persisten.

Una mención inequívoca devuelve un candidato 0/1 o una edad en años. Históricos, terceros, hipótesis y contradicciones quedan informativos. La interfaz muestra la cláusula y las coincidencias concordantes durante la sesión. La edad en meses o días devuelve `proposed_value=null` y una representación con cantidad, unidad y canónico para revisión explícita mediante **Corregir**. La interfaz propone la cantidad y unidad literales para esa revisión. La conversión de días sigue siendo aproximada. Se descartan intervalos, edades compuestas y edades fuera del dominio. Se reconocen los 30 aliases clínicos canónicos y los cuatro campos adicionales autorizados.

La API añade estos detalles a las firmas del contrato:

- `extract_entities` devuelve propuestas pendientes. `reason_code` distingue `explicit_mention`, `uncertain`, `noncurrent`, `other_experiencer`, `age_unit_requires_review` y `contradictory_mentions`. `clause`, `additional_evidence` y `representation` son datos de revisión en memoria. Errores sanitizados posibles: `EMPTY_TEXT`, `INPUT_TOO_LONG`, `INVALID_SOURCE`, `SCHEMA_MISMATCH`, `PATTERNS_INVALID` y `MODEL_MISSING` ante fallo de inicialización.
- `review_proposals` recibe `current_record` con `case_id`, `version`, `values`, `field_status` y opcionalmente `representations` de tipo `OriginalRepresentation`. `decisions` asigna a cada UUID una acción `pending`, `accept`, `reject` o `correct`. La corrección requiere `value`, y para edad también `unit`. `replace=true` confirma el reemplazo explícito cuando cambia una observación. Devuelve `expected_version`, `values`, `field_status`, `field_provenance`, `representations`, `review_status` y `conflicts`. Ante un conflicto el lote produce cero cambios.
- Streamlit asocia el lote al caso y versión de la sesión y verifica la versión vigente de SQLite al aplicar. Contrasta el valor propuesto con la versión persistida y con las ediciones manuales aún temporales. Los cambios se reflejan en el próximo rerun sin escritura. **Guardar borrador** o **Finalizar ficha** ejecuta la validación y usa el control optimista de Storage. Solo se persisten datos estructurados aprobados y la procedencia de campo permitida por el contrato. El texto, las cláusulas, los fragmentos y los offsets quedan en la sesión, y el cambio de ficha o el guardado descarta la sesión de revisión.

Las reglas se limitan al español y al vocabulario registrado. No resuelven de manera general correferencias, variantes regionales, antecedentes complejos, errores de transcripción, abreviaciones ni sinónimos no declarados. Requieren revisar el fragmento y el contexto antes de aplicar. El corpus funcional de 14 notas ficticias, separado de los casos de desarrollo N01–N17 y sin independencia del diseño, contabiliza 19 TP, 0 FP y 1 FN con coincidencia exacta de campo, valor, aserción, temporalidad y sujeto. Precisión 19/19, recall 19/20 y F1 38/39. La expresión «dificultad para respirar» quedó fuera del léxico y generó el FN. No se observaron discrepancias de contexto en ese conjunto. Los campos sin ejemplos en este corpus no son evaluables por esas métricas. El resultado no acredita rendimiento clínico.
