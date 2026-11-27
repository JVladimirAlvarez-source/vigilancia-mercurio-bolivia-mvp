# Operación de la interfaz Streamlit

La interfaz usa el backend experimental congelado en `87f02da`. Trabaja desde la raíz del repositorio, con Python 3.12 y una copia de confianza de los artefactos versionados.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python mercurio_mvp_v4/generate_synthetic_bolivia.py --keyed --out data
streamlit run app/app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

Ejecuta el generador en un directorio `data/` vacío al preparar la cohorte por primera vez. El panel comprueba sus huellas contra el manifiesto. Si falta la cohorte, siguen disponibles el ingreso manual y las métricas congeladas. La barra lateral muestra el estado de integridad, la huella del manifiesto, la versión del contrato y métricas de prueba. El cargador prepara el motor una vez por proceso de Streamlit mediante `st.cache_resource`.

## Flujo de Análisis clínico

1. **Triaje prelaboratorio.** Elige una ficha manual o uno de los cuatro casos sintéticos de prueba. Los campos precargados se pueden editar. `Sin dato` conserva el faltante y `No` registra un cero explícito. Indica la compatibilidad clínica únicamente después de evaluarla. Al pulsar **Evaluar ficha**, la aplicación muestra el estado normativo, los datos pendientes, las prioridades, la EDI, el triaje experimental, las contribuciones SHAP y la orientación de matriz y fenotipo.
2. **Auditoría preanalítica.** Usa la ficha evaluada en Triaje o selecciona un ID con medición en `test`. La ficha de demostración precarga las mediciones simuladas, con sus casillas de validación inicialmente desmarcadas. Registra sangre en µg/L y distingue orina en µg/g para la regla normativa de orina en µg/g de creatinina para M3B. La fecha de toma y la demora se traducen a fecha de envío. **Evaluar laboratorio** muestra por separado los errores determinísticos, la clasificación y el resultado estadístico. Cuando el modelo puede puntuar un registro válido, la tabla indica las cuatro señales que recibe el bosque.
3. **Vigilancia poblacional.** Consulta disponibilidad de biomarcadores, prioridades registradas, clasificación obtenida al aplicar las reglas a la ficha, perfiles por partición y métricas de los modelos. La tasa de alertas preanalíticas de 19,8 % corresponde al subconjunto elegible de prueba (35/177).

## Salvaguardas y comprobación

Usa fichas sintéticas durante la demostración. Análisis clínico conserva su formulario experimental en la sesión. Captura y registros guarda versiones en SQLite local para la demostración. La separación del acceso privado es estructural y SQLite almacena los datos en claro. La cohorte no estima prevalencias de Bolivia. Las probabilidades de M1 son estimaciones experimentales y la alerta de M3B requiere revisión técnica. La confirmación normativa depende de la evaluación profesional y de ambos dosajes validados.

```bash
pytest -v
```

Las pruebas de interfaz usan el motor congelado y verifican los estados Sospechoso, Probable y Confirmado, el manejo de unidades, la ausencia de puntuación sin laboratorio y el caso sintético con discordancia. También comprueban que un artefacto alterado en una copia temporal sea rechazado.

[Contrato del backend](../src/README.md) · [Arquitectura](../docs/ARCHITECTURE.md)

## Captura y registros offline

Desde la raíz del repositorio y con las dependencias ya instaladas:

```bash
python -m streamlit run app/app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
```

**Captura y registros** abre la ficha manual v0.2.0 y guarda en `data/local/vigilancia.db`. Para una demostración aislada, defina `VIGILANCIA_DB` con la ruta de una SQLite local distinta. Los listados muestran IDs, fechas y versiones. **Abrir edición** lee los datos privados del caso seleccionado. Use exclusivamente datos ficticios.

- **Guardar borrador** admite campos ausentes. **Validar ficha** informa errores y advertencias. **Finalizar ficha** exige una fecha de notificación válida y aplica la validación del contrato.
- Los cambios viven en la sesión hasta confirmar el guardado. Para cambiar de ficha con cambios pendientes, guárdelos o confirme descartarlos. Ante un conflicto, el editor conserva la versión esperada y los datos introducidos. Revise el historial y abra la versión vigente mediante una decisión explícita.
- Después de guardar la ficha, registre muestras y resultados manuales en la versión abierta. Seleccione cada resultado de un panel por ID. Las correcciones enlazan filas nuevas a las anteriores. La sección de datos originales de laboratorio conserva la representación del formulario.
- **Análisis clínico** mantiene las tres pestañas existentes y verifica los artefactos al abrirse. **Usar vocabularios verificados** es opcional para captura y presenta un error si la verificación falla. Las entradas originales siguen disponibles.

Para una comprobación física, desconecte la red del equipo y mantenga localhost. Abra la ficha, guarde un caso ficticio, cierre el proceso, reinicie y recupere el registro. Compruebe también navegación por teclado y el panel de laboratorio. Registre por separado esa comprobación y los resultados de AppTest.

## T06 · Evaluación y exportación de casos locales

Abra un caso guardado y elija **Evaluación de la ficha guardada y exportación**. Seleccione una versión explícita. Para una evaluación con dosajes, seleccione un panel guardado de esa misma versión. Pulse **Evaluar versión guardada** para comprobar los artefactos, validar la entrada y ejecutar la inferencia congelada. Puede consultar evaluaciones previas sin volver a cargar modelos. Los resultados locales y las pestañas de demostración usan fuentes distintas.

La instantánea prelaboratorial solo incluye la lista positiva y el contexto aprobado. La fecha de corte UTC acredita la disponibilidad en el registro. La falta de un panel en la instantánea no acredita que el triaje ocurriera antes de la toma de muestras. Una evaluación posterior con un panel crea otra fila inmutable y conserva la anterior. La API graba SHA-256 de la entrada y del manifiesto y rechaza versiones, hechos con marca de procedencia o paneles posteriores al corte. Una selección de otro caso o versión requiere una nueva evaluación de la ficha pertinente. La concentración medida en pescado requiere fuente y fecha documentadas.

El historial necesitó una ampliación compatible de Storage. `list_predictions(case_id, case_version)` consulta solo metadatos mediante SQL parametrizado dentro de Storage. `get_prediction()` recupera la fila seleccionada. El esquema y las operaciones previas de Storage conservan su interfaz.

La clasificación usa el motor normativo congelado. El aviso para un caso probable recuerda la notificación inmediata de la Guía 537, p. 38. Los cinco M1 estiman desenlaces experimentales. El corte de cabello de 5 µg/g usa ≥ según el generador. La alerta urinaria Guía 537 de M1 usa ≥50 µg/g Cr como proxy. La clasificación normativa exige los dos dosajes validados que establece el backend, con orina >50 µg/g de muestra. M3A puede devolver perfil indeterminado y M3B requiere al menos una medición en una escala admisible.

SHAP muestra las contribuciones del modelo independiente para la clase positiva, en log-odds, tras cotejar dimensiones, características, grupos, signo y aditividad contra su puntuación bruta. Se oculta la explicación si esa comprobación falla. La probabilidad experimental publicada puede ajustarse por las restricciones de orden del backend.

### Columnas de exportación `t06-v1`

| Exportación | Columnas y tipos |
|---|---|
| Ambas | `politica_exportacion`, `origen`, `tipo_exportacion`, `contrato_captura` como texto controlado y `version_ficha` como entero. |
| Epidemiológica | `estado_registro` como código. `antecedente_exposicion_hg` y `consumo_pescado_rio` como entero 0/1 o nulo y sus columnas `_estado` como códigos de faltante. |
| Experimental | `manifiesto_sha256` como texto. Para `cabello_epa`, `cabello_bolivia`, `cabello_5`, `orina_hbm2` y `orina_proxy_537`, columnas `_probabilidad_experimental` y `_umbral_decision` numéricas y `_alerta` booleana. `m3a_perfil`, `m3a_distancia`, `m3b_puntaje` numéricos y `m3b_elegible`, `m3b_revision` booleanas. Salidas no disponibles como nulo. |

Los archivos consultan una versión local explícita. La exportación experimental comprueba también la pertenencia de la evaluación. JSON conserva tipos y nulos; CSV representa nulos como celdas vacías y neutraliza prefijos de fórmulas en celdas de texto. Se excluyen IDs, fechas, geografía, edad exacta, texto libre, dosajes individuales, evidencia NLP, targets y latentes. La selección reduce la capacidad de enlace, pero incluso los indicadores permitidos pueden identificar un registro por cruce y tamaño reducido del grupo. El flujo está limitado a datos ficticios y descarga local.

La exportación territorial agregada queda diferida al contrato ejecutable territorial. Las descargas locales no forman parte de un flujo de notificación institucional.


## Asistente de texto local (T04 y T06-B)

En **Captura y registros**, escriba una nota ficticia y pulse **Extraer propuestas**. Revise cada fragmento y seleccione **Aceptar**, **Rechazar** o **Corregir** según corresponda. **Aplicar revisión al formulario** deja los valores en la edición. Revise la ficha y guárdela explícitamente para crear una versión SQLite. Si el asistente falla, continúe con los controles manuales.

En Linux x86_64 con Python 3.12.14 se verificó spaCy 3.8.18 junto con Streamlit 1.67.0 y las ocho versiones del manifiesto v2. Dependencias NLP resueltas: Thinc 8.3.14, Blis 1.3.4, srsly 2.5.6 y Pydantic 2.14.4. Para reproducir la preparación en un entorno aislado con el backend ya verificado:

```bash
mkdir -p data/local/qa
python -m pip freeze > data/local/qa/backend-constraints.txt
python -m pip install -c data/local/qa/backend-constraints.txt 'spacy==3.8.18'
python -m pip check
T04_METRICS_PATH=data/local/qa/t04-nlp-metrics.json python -m pytest -q tests/test_nlp.py tests/test_nlp_integration.py
```

`spacy.blank("es")` no descarga modelos en ejecución. La instalación desde wheels locales y la prueba con desconexión física requieren la etapa T08. [Contrato de propuestas y alcance de reglas](../docs/NLP_SPEC.md)


## Voz local (T05)

En el asistente de **Captura y registros**, seleccione **Voz** y elija **Micrófono** o **Archivo WAV**. Pulse **Transcribir audio**, corrija la transcripción y pulse **Extraer propuestas**. Revise negaciones, cantidades, unidades y síntomas. Apruebe cada valor antes de aplicarlo y guarde la ficha explícitamente. Si la voz no está disponible, seleccione **Texto** o use los campos manuales. Solo se guardan los valores estructurados que se aprobaron, con procedencia `nlp_voice`.

El límite es de 60 s y 5 MiB. Se admite WAV PCM de 16 bits, uno o dos canales y 8–48 kHz. El modelo se abre desde disco y la conversión se ejecuta en este equipo. [Modelo, entorno y pruebas de voz](../docs/DEPLOYMENT.md#10-voz-local-verificada-en-t05)

## Territorio y brigadas (T07)

Guarde o finalice una ficha ficticia antes de registrar su geografía desde **Geografía de la versión**. En **Territorio y brigadas**, elija fichas persistidas o escenario ficticio y un alcance. Pulse **Calcular agrupaciones** y después **Optimizar brigadas**. Revise los nodos sin asignar y los que carecen de coordenadas. La descarga CSV o JSON aplica supresión de grupos pequeños. [Políticas espaciales, formulación y exportación](../docs/TERRITORIAL_SPEC.md)
