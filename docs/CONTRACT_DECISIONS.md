# Decisiones de T01-R

La copia aislada parte de `b55fb0bcc0e6a68ee798e22f1628e6e15363f15d`. El backend v2, sus contratos, manifiesto, modelos y reportes permanecen congelados. T00/G0 y B01–B03 conservan la aceptación comprobada de la auditoría anterior. Las pruebas de esta revisión y sus XML quedan en `data/local/qa/`.

| Control | Decisión y evidencia | Estado |
|---|---|---|
| C02 | Registro clínico exacto de 30 campos. `consumer-coverage.log` documenta 29 widgets originales y la ausencia de `clin_60_polineuropatia_periferica`. | PASS estructural. FAIL conocido en la interfaz original. Nuevo editor NOT_RUN hasta T03. |
| C03 | Grupo original de vía/tipo conservado en captura. Siete indicadores explícitos. Se conservan los siete estados y la distinción de no aplicabilidad en derive, verificada con transformadores reales. | PASS contractual. Guardado y recuperación NOT_RUN. |
| C04 | Conversión exclusiva de dieta crónica 1/0/null a True/False/None, probada con recommend_biomarker. Los valores fuera de tipo se rechazan. | PASS contractual. Integración T06 NOT_RUN. |
| C05 | Meses/12 y días/365.25 preservan edades fraccionales. La conversión desde días es una aproximación técnica. Las fechas mensuales mantienen su precisión. Duraciones sin evidencia y quema sin periodo se conservan y excluyen con motivo. | PASS del manejo contractual, DEFERRED para comparabilidad de duraciones y periodo de quema sin fuente. |
| C06 | Diez tablas lógicas, panel explícito con resultados inmutables, cero separado de null. v2 acepta cordón en campo explícito y no lo considera elegible para M3B. Las dos escalas urinarias permanecen separadas. | PASS contractual. FK, atomicidad, selección del panel en UI e integración NOT_RUN. |
| C07 | Cargo del notificador reclasificado como privado. Pruebas contra cinco vocabularios entrenados y con marcadores privados en la proyección. Captura conserva códigos y originales por separado. | PASS contractual. Exportador NOT_RUN. Catálogo institucional DEFERRED. |

`sexo` reconoce `F/M`. Ambos campos de ocupación reconocen `Agricultura/Comercio/Estudiante/Hogar/Mineria/Otros/Pesca`. `lugar_probable_exposicion` reconoce `Alimentacion/Mineria/No identificado`, y `tipo_parentesco` reconoce `Madre/Otro/Padre/Pareja`. «Minería» en texto libre se conserva en origen y se excluye de la proyección. La etiqueta «Consulta externa» y el código de cohorte «Consulta Externa» tienen correspondencia verificable para presentación y captura de demostración. El contrato oficial de exportación sigue pendiente. [Esquema de captura](../app/capture_schema.json)

Las referencias temporales y de procedencia pertenecen a la versión desde la cual se deriva la instantánea. Para laboratorio, el diseño eligió cinco FK de selección explícita en `lab_panels`. Una muestra elegida aporta el par de fechas a M3B y el resultado capilar elegido identifica el segmento. En territorio se conserva una fila por alcance y versión, y la demanda usa el estado de la versión vigente. Estas decisiones requieren pruebas de integración en T02, T06 y T07. [Contrato lógico](DATA_CONTRACT.md)

## Hallazgos científicos de la auditoría anterior

- El SHA-256 histórico del generador que figura en `mercurio_mvp_v4/metadata.json` es `58d927d7e39e7137ada834b10cd802b4e1f133bdd940970ff123be8082899177` y coincide con el ZIP original. El generador versionado tiene `5af6e7c07118452a2e7cdae28a9c0f87a33c274fd5205c4e9655426da1a69675`. La discrepancia precede a esta revisión. La cohorte keyed sí coincidió con el manifiesto v2. Evidencia en `legacy-sha256.log` y `keyed-sha256.log`.
- El simulador registra `noise_threshold_0_05_pass=false`, máximo absoluto Pearson de **0.0731029953** y validación empírica **NOT ESTABLISHED**. Evidencia en `generate.log`.
- SHAP advierte sobre el formato de salida de LightGBM binario. T01-R compara M1, incluidas sus explicaciones, al variar solo laboratorio y PII. Verificar forma y semántica de las explicaciones en la integración T06. La inferencia sigue siendo experimental sobre datos sintéticos.

**G1 estructural PASS.** La aceptación funcional de G1 queda pendiente. T02 puede tomar el contrato lógico como entrada una vez entregada esta revisión. T03 verifica los 30 síntomas y T06 acredita la exclusión de privados en exportación, la selección versionada de paneles y la conservación de explicaciones.
