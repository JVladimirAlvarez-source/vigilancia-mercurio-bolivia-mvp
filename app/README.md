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
